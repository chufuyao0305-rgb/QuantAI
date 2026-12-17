"""Own one local process tree; stop requests never act on saved process IDs."""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime,timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from release_doctor import check,local_configuration

APP=Path(__file__).resolve().parents[1]
HOME=APP/'.tmp/runtime'
MAINTENANCE_LOCK=5141572205


def process_identity(pid):
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];api.OpenProcess.restype=wintypes.HANDLE
    api.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
    api.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=api.OpenProcess(0x1000,False,pid)
    if not handle: return None
    try:
        created,exited,kernel,user=(wintypes.FILETIME() for _ in range(4))
        if not api.GetProcessTimes(handle,ctypes.byref(created),ctypes.byref(exited),ctypes.byref(kernel),ctypes.byref(user)): return None
        if exited.dwHighDateTime or exited.dwLowDateTime: return None
        return (created.dwHighDateTime<<32)|created.dwLowDateTime
    finally: api.CloseHandle(handle)


class Job:
    def __init__(self):
        class BASIC(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',wintypes.DWORD),('minimum',ctypes.c_size_t),('maximum',ctypes.c_size_t),('active',wintypes.DWORD),('affinity',ctypes.c_size_t),('priority',wintypes.DWORD),('scheduling',wintypes.DWORD)]
        class IO(ctypes.Structure): _fields_=[(v,ctypes.c_uint64) for v in ('reads','writes','other','read_bytes','write_bytes','other_bytes')]
        class EXTENDED(ctypes.Structure): _fields_=[('basic',BASIC),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        self.api=ctypes.WinDLL('kernel32',use_last_error=True)
        self.api.CreateJobObjectW.restype=wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
        self.api.CloseHandle.argtypes=[wintypes.HANDLE]
        self.api.GetCurrentProcess.restype=wintypes.HANDLE
        self.handle=self.api.CreateJobObjectW(None,None)
        info=EXTENDED();info.basic.flags=0x2000 # KILL_ON_JOB_CLOSE
        if not self.handle or not self.api.SetInformationJobObject(self.handle,9,ctypes.byref(info),ctypes.sizeof(info)): raise RuntimeError('JOB_OBJECT_FAILED')

    def own_supervisor(self):
        # Children inherit this job at creation, closing the Popen/assignment
        # race if the supervisor is killed at exactly that boundary.
        if not self.api.AssignProcessToJobObject(self.handle,self.api.GetCurrentProcess()): raise RuntimeError('JOB_ASSIGN_FAILED')

    def assign(self,process):
        if not self.api.AssignProcessToJobObject(self.handle,wintypes.HANDLE(int(process._handle))):
            process.terminate();process.wait(timeout=10);raise RuntimeError('JOB_ASSIGN_FAILED')

    def close(self):
        if self.handle: self.api.CloseHandle(self.handle);self.handle=None


def save(path,data):
    temporary=path.with_suffix('.new')
    payload=json.dumps(data,sort_keys=True)
    # Windows readers can briefly prevent replacement of the destination.
    for attempt in range(10):
        try:
            temporary.write_text(payload,encoding='utf-8')
            temporary.replace(path)
            return
        except PermissionError:
            if attempt==9:
                raise
            time.sleep(.05)


def read_state():
    try:
        pointer=json.loads((HOME/'active.json').read_text())['run']
        if not re.fullmatch(r'[0-9a-f]{32}',pointer): return None,None
        run=HOME/pointer
        return run,json.loads((run/'state.json').read_text())
    except (OSError,ValueError,KeyError): return None,None


def status():
    run,state=read_state()
    if not state: return dict(status='stopped')
    if state['status'] in ('starting','running','stopping'):
        if time.time()-state.get('heartbeat',0)>10 or ('supervisor' in state and process_identity(state['supervisor']['pid'])!=state['supervisor']['identity']): state['status']='interrupted'
    return state


def redactor(environment):
    values=sorted({v for k,v in environment.items() if len(v)>=4 and any(word in k.upper() for word in ('PASSWORD','SECRET','TOKEN','DATABASE_URL','BROKER_URL','API_KEY','DEV_KEY'))},key=len,reverse=True)
    def clean(line):
        for value in values: line=line.replace(value,'[REDACTED]')
        return re.sub(r'(\w+://)[^\s/@]+:[^\s/@]+@',r'\1[REDACTED]@',line)[:16384]
    return clean


def supervise(run,api_port):
    processes=[];job=None;connection=None;engine=None
    state=dict(status='starting',run=run.name,started_at=datetime.now(timezone.utc).isoformat(),heartbeat=time.time(),components={},supervisor=dict(pid=os.getpid(),identity=process_identity(os.getpid())))
    logger=logging.getLogger('runtime');logger.setLevel(logging.INFO)
    log=RotatingFileHandler(run/'runtime.log',maxBytes=2*1024*1024,backupCount=3,encoding='utf-8');logger.addHandler(log)
    clean=redactor(dict(os.environ))
    def write_state(): state['heartbeat']=time.time();save(run/'state.json',state)
    def consume(stream,name):
        # readline(size) bounds even a child that never emits a newline.
        while line:=stream.readline(16384): logger.info(json.dumps(dict(component=name,message=clean(line.decode('utf-8',errors='replace').rstrip()))))
        stream.close()
    try:
        local_configuration()
        from sqlalchemy import create_engine,text
        engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
        connection=engine.connect()
        if not connection.scalar(text('SELECT pg_try_advisory_lock_shared(:key)'),dict(key=MAINTENANCE_LOCK)): raise RuntimeError('MAINTENANCE_ACTIVE')
        origin=urlsplit(os.environ['QUANTAI_ORIGIN']);web_port=origin.port or 443
        for port in (api_port,web_port):
            with socket.socket() as probe: probe.bind(('127.0.0.1',port))
        if api_port==web_port: raise RuntimeError('PORT_CONFLICT')
        job=Job();job.own_supervisor()
        environment=dict(os.environ)
        for key,name in (('QA_DEV_CERT','cert.pem'),('QA_DEV_KEY','key.pem')):
            value=environment.pop(key,None)
            if not value: raise RuntimeError('TLS_CONFIGURATION_MISSING')
            (run/name).write_text(value,encoding='ascii');os.chmod(run/name,0o600)
        commands=[('api',[sys.executable,'-m','uvicorn','app:app','--host','127.0.0.1','--port',str(api_port),'--no-access-log','--no-proxy-headers']),
                  *[('worker-'+cls,[sys.executable,'-m','celery','-A','worker:queue','worker','-Q','quantai-'+cls,'--pool=solo','--concurrency=1','--without-gossip','--without-mingle','--hostname','qa-'+cls+'-'+run.name+'@localhost']) for cls in ('io','ai','compute')],
                  ('coordinator',[sys.executable,'worker.py']),('web',[sys.executable,'runtime_web.py'])]
        for name,command in commands:
            child_env=dict(environment)
            if name=='web': child_env.update(QA_API_PORT=str(api_port),QA_WEB_PORT=str(web_port),QA_CERT_PATH=str(run/'cert.pem'),QA_KEY_PATH=str(run/'key.pem'))
            process=subprocess.Popen(command,cwd=APP/'backend',env=child_env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            processes.append((name,process));state['components'][name]=dict(pid=process.pid,identity=process_identity(process.pid))
            threading.Thread(target=consume,args=(process.stdout,name),daemon=True).start()
        write_state()
        import httpx
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if any(p.poll() is not None for _,p in processes): raise RuntimeError('COMPONENT_EXITED')
            try:
                response=httpx.get(os.environ['QUANTAI_ORIGIN']+'/api/v1/health/live',verify=False,timeout=2,trust_env=False)
                from operations import readiness
                checks=readiness(connection,os.environ['QUANTAI_ARTIFACT_ROOT'])
                if response.status_code==200 and all(checks.values()): break
            except httpx.HTTPError: pass
            write_state();time.sleep(.5)
        else: raise RuntimeError('START_TIMEOUT')
        state['status']='running';state['url']=os.environ['QUANTAI_ORIGIN'];write_state()
        while True:
            if any(p.poll() is not None for _,p in processes): raise RuntimeError('COMPONENT_EXITED')
            request=run/'stop.request'
            if request.exists():
                try:
                    if secrets.compare_digest(request.read_text(),(run/'control.key').read_text()): break
                except OSError: pass
                request.unlink(missing_ok=True)
            write_state();time.sleep(.5)
        state['status']='stopping';write_state()
    except Exception as exc:
        logger.error(json.dumps(dict(component='supervisor',error_type=type(exc).__name__)))
        state['status']='failed';state['error']='RUNTIME_FAILED'
    finally:
        # Only handles returned by our own Popen calls are used. Job closure
        # also catches descendants, including a running engine subprocess.
        for _,process in reversed(processes):
            if process.poll() is None:
                try: process.terminate()
                except OSError: pass
        for _,process in processes:
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: pass
        if connection: connection.close()
        if engine: engine.dispose()
        for name in ('key.pem','cert.pem','control.key'): (run/name).unlink(missing_ok=True)
        if state['status']=='stopping': state['status']='stopped'
        try:
            write_state()
        finally:
            log.close()
            # Closing the job is last: the supervisor belongs to it as well.
            if job: job.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['start','stop','status','supervise']);parser.add_argument('--api-port',type=int,default=8191);parser.add_argument('--run');args=parser.parse_args()
    if args.command=='supervise':
        if not args.run or not re.fullmatch(r'[0-9a-f]{32}',args.run): raise SystemExit(1)
        supervise(HOME/args.run,args.api_port);return
    if args.command=='status': print(json.dumps(status()));return
    if args.command=='stop':
        run,state=read_state()
        if run and status()['status'] in ('running','starting'):
            (run/'stop.request').write_text((run/'control.key').read_text())
            for _ in range(80):
                if status()['status'] not in ('running','starting','stopping'): break
                time.sleep(.5)
        print(json.dumps(status()));return
    if status()['status'] in ('starting','running','stopping'): raise RuntimeError('RUNTIME_ALREADY_ACTIVE')
    old_run,old_state=read_state()
    if old_run and status()['status']=='interrupted' and old_state.get('supervisor') and process_identity(old_state['supervisor']['pid'])!=old_state['supervisor']['identity']:
        for name in ('key.pem','cert.pem','control.key'): (old_run/name).unlink(missing_ok=True)
    release=APP.parent if (APP.parent/'release.json').is_file() else None
    report=check(release)
    if not report['ready']: print(json.dumps(report));raise SystemExit(1)
    HOME.mkdir(parents=True,exist_ok=True)
    run=HOME/uuid4().hex;run.mkdir();(run/'control.key').write_text(secrets.token_hex(32));os.chmod(run/'control.key',0o600)
    save(run/'state.json',dict(status='starting',heartbeat=time.time()))
    save(HOME/'active.json',dict(run=run.name))
    process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'supervise','--run',run.name,'--api-port',str(args.api_port)],cwd=APP/'backend',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(140):
        current=status()
        if current['status']!='starting': print(json.dumps(current));raise SystemExit(0 if current['status']=='running' else 1)
        if process.poll() is not None: print('{"status":"failed"}');raise SystemExit(1)
        time.sleep(.5)
    print('{"status":"start_timeout"}');raise SystemExit(1)


if __name__=='__main__':
    guard=None
    try:
        if len(sys.argv)>1 and sys.argv[1]=='start':
            import msvcrt
            HOME.mkdir(parents=True,exist_ok=True)
            guard=(HOME/'start.lock').open('a+b')
            guard.seek(0);guard.write(b'0');guard.flush();guard.seek(0)
            msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        main()
    except Exception: print('{"error":"RUNTIME_OPERATION_FAILED"}');raise SystemExit(1) from None
    finally:
        if guard: guard.close()
