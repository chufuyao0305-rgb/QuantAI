"""Read-only, credential-free local release checks."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

import release_bundle


def dependencies(python, lock):
    expected={}
    for line in Path(lock).read_text(encoding='utf-8-sig').splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        match=re.fullmatch(r'([A-Za-z0-9_.-]+)==([^\s;]+)',line)
        if not match: raise ValueError('DEPENDENCY_LOCK_INVALID')
        expected[match[1]]=match[2]
    script='import importlib.metadata as m,json,sys; d=json.loads(sys.stdin.read()); print(json.dumps({k:m.version(k) for k in d}))'
    process=subprocess.run([str(python),'-I','-c',script],input=json.dumps(expected),text=True,capture_output=True,timeout=60)
    return process.returncode==0 and json.loads(process.stdout)==expected


def local_configuration():
    from operations import validate_config
    from sqlalchemy.engine import make_url
    validate_config()
    database=make_url(os.environ['QUANTAI_DATABASE_URL'])
    for host in (database.host,urlsplit(os.environ['QUANTAI_BROKER_URL']).hostname,urlsplit(os.environ['QUANTAI_ORIGIN']).hostname):
        if host not in ('127.0.0.1','localhost','::1'): raise ValueError('LOCAL_ENDPOINT_REQUIRED')


def check(root=None, services=True):
    app=Path(__file__).resolve().parents[1]
    result={}
    manifest=None
    if root:
        try: manifest=release_bundle.verify(root);result['release_integrity']=True
        except Exception: result['release_integrity']=False
    result['platform']=platform.system()=='Windows' and platform.machine()=='AMD64' and sys.version.split()[0]=='3.12.10'
    try:
        node=subprocess.run(['node','--version'],capture_output=True,text=True,timeout=10)
        result['node']=node.returncode==0 and node.stdout.strip()=='v22.20.0'
    except Exception: result['node']=False
    for name,python,lock in (
        ('api_dependencies',Path(sys.executable),app/'backend/requirements.lock'),
        ('qlib_dependencies',app/'.venv-m0-qlib/Scripts/python.exe',app/'experiments/m0/requirements-qlib-win-py312.lock.txt')):
        try: result[name]=dependencies(python,lock)
        except Exception: result[name]=False
    result['frontend']=(app/'frontend/dist/index.html').is_file()
    from engines.tradingagents_paths import resolve_engine_dir
    result['engine']=(resolve_engine_dir(app)/'dist/cli/main.js').is_file()
    # A path is never printed: even paths may include private account names.
    try: result['disk_available']=shutil.disk_usage(app).free>=1024**3
    except Exception: result['disk_available']=False
    if services:
        try:
            local_configuration();result['local_configuration']=True
            from sqlalchemy import create_engine
            from operations import readiness
            engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
            try:
                with engine.connect() as db: result.update(readiness(db,os.environ['QUANTAI_ARTIFACT_ROOT'],include_processes=False))
            finally: engine.dispose()
        except Exception: result['services']=False
    return dict(ready=all(result.values()),checks=result,release_id=manifest['release_id'] if manifest else None)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--release');parser.add_argument('--without-services',action='store_true');args=parser.parse_args()
    report=check(args.release,not args.without_services)
    print(json.dumps(report,sort_keys=True));return 0 if report['ready'] else 1


if __name__=='__main__': raise SystemExit(main())
