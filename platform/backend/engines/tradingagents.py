"""Bounded subprocess adapter for the pinned M0 engine; with isolated model transport."""
import json
import os
from pathlib import Path
import subprocess
import time
import tempfile

COMMIT = '1441337941cfca71085719daa1997cb3a4335694'


def run(check_live,output_limit=512,*,timeout_seconds=25,transport_mode='success',evidence=None,live=False):
    if transport_mode not in ('success','stall') or not 0<timeout_seconds<=25:
        raise ValueError('ENGINE_INVALID_LIMIT')
    if live:
        from live_model_budget import require_enabled
        require_enabled()
        if evidence is None:
            raise ValueError('ENGINE_EVIDENCE_REQUIRED')
        transport_mode='deepseek'
    if not check_live():
        raise ValueError('ANALYSIS_STOPPED')
    script=Path(__file__).with_name('tradingagents_offline.mjs')
    # Only the explicitly enabled provider credential enters the live subprocess.
    env={k:v for k,v in os.environ.items() if k.upper() in
         {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PATHEXT','SYSTEMDRIVE'}}
    if live:
        env['DEEPSEEK_API_KEY']=os.environ['DEEPSEEK_API_KEY']
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    directory=tempfile.TemporaryDirectory(prefix='quantai-joint-evidence-') if evidence is not None else None
    arguments=[]
    if directory:
        path=Path(directory.name)/'evidence.json'
        path.write_text(json.dumps(evidence,sort_keys=True,separators=(',',':'),allow_nan=False),encoding='utf-8')
        arguments=[str(path)]
    try:
        process=subprocess.Popen(['node',str(script),str(output_limit),transport_mode,*arguments],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 env=env,creationflags=flags)
    except BaseException:
        if directory: directory.cleanup()
        raise
    deadline=time.monotonic()+timeout_seconds
    try:
        while True:
            try:
                output,_=process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic()>deadline:
                    raise ValueError('ENGINE_TIMEOUT')
                if not check_live():
                    raise ValueError('ANALYSIS_STOPPED')
        if process.returncode or len(output)>65536 or not check_live():
            raise ValueError('ENGINE_CONTRACT_FAILED')
        result=json.loads(output)
        if (result.get('commit')!=COMMIT or result.get('external_calls')!=int(live)
            or result.get('engine')!='TradingAgents' or result.get('mode')!=('deepseek_live' if live else 'offline_contract')
            or not result.get('events') or result['events'][-1]['type']!='turn.completed'):
            raise ValueError('ENGINE_CONTRACT_FAILED')
        return result
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        if directory: directory.cleanup()
