"""Fault only processes started by this test; validate identity before child kill."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from uuid import uuid4
from urllib.parse import urlsplit

import runtime


def wait(predicate,seconds=30):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate(): return
        time.sleep(.1)
    raise AssertionError('fault recovery timed out')


def terminate(component, exit_code):
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.OpenProcess.restype=wintypes.HANDLE;api.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    api.TerminateProcess.argtypes=[wintypes.HANDLE,wintypes.UINT];api.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=api.OpenProcess(1,False,component['pid'])
    if not handle:
        return False
    try:
        identity=runtime.process_identity(component['pid'])
        return identity is not None and identity==component['identity'] and bool(api.TerminateProcess(handle,exit_code))
    finally:
        api.CloseHandle(handle)


def main():
    api_port=int(sys.argv[-1]) if len(sys.argv)>1 else 8191
    web_port=urlsplit(os.environ['QUANTAI_ORIGIN']).port or 443
    if runtime.status()['status'] in ('running','starting','stopping'): raise ValueError('STOP_MANAGED_RUNTIME_FIRST')
    runtime.HOME.mkdir(parents=True,exist_ok=True)
    for fault in ('component','supervisor'):
        run=runtime.HOME/uuid4().hex;run.mkdir();(run/'control.key').write_text(secrets.token_hex(32))
        runtime.save(runtime.HOME/'active.json',dict(run=run.name))
        runtime.save(run/'state.json',dict(status='starting',heartbeat=time.time()))
        process=subprocess.Popen([sys.executable,str(Path(runtime.__file__)),'supervise','--run',run.name,'--api-port',str(api_port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait(lambda:runtime.status()['status']=='running',75)
            state=runtime.status();children=state['components']
            duplicate=subprocess.run([sys.executable,str(Path(runtime.__file__)),'start'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            assert duplicate.returncode!=0
            if fault=='component':
                assert terminate(children['web'],91)
            else:
                assert terminate(state['supervisor'],92)
            process.wait(timeout=30)
            wait(lambda:all(runtime.process_identity(c['pid'])!=c['identity'] for c in children.values()))
            assert runtime.status()['status']==('failed' if fault=='component' else 'interrupted')
            for port in (api_port,web_port):
                with socket.socket() as probe: assert probe.connect_ex(('127.0.0.1',port))!=0
        finally:
            if process.poll() is None:
                active,state=runtime.read_state()
                if active==run and state.get('supervisor'):
                    terminate(state['supervisor'],93)
                else:
                    process.terminate()
                process.wait(timeout=30)
            for name in ('cert.pem','key.pem','control.key'): (run/name).unlink(missing_ok=True)
    print(json.dumps(dict(status='passed',duplicate_start_rejected=True,component_failure_cleans_tree=True,supervisor_kill_cleans_tree=True,ports_released=True)))


if __name__=='__main__': main()
