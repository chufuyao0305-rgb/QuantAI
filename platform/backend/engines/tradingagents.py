"""Bounded subprocess adapter for the pinned M0 engine; with isolated model transport."""
import json
import logging
import os
from pathlib import Path
import subprocess
import time

_log = logging.getLogger(__name__)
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
         {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PATHEXT','SYSTEMDRIVE','QUANTAI_TRADINGAGENTS_DIR'}}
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


def run_multi_agent(
    check_live,
    evidence: dict,
    *,
    output_limit: int = 1536,
    timeout_seconds: int = 30,
    max_calls: int = 6,
    live: bool = False,
) -> dict:
    """Run TradingAgents with activated specialist agents (`equity/macro/quant/risk`)
    and local read-only PIT data tool providers (zero direct third-party data calls)."""
    if not isinstance(evidence, dict):
        raise ValueError('ENGINE_EVIDENCE_REQUIRED')
    if not 0 < timeout_seconds <= 60 or not 2 <= max_calls <= 10:
        raise ValueError('ENGINE_INVALID_LIMIT')
    mode = 'deepseek_multi' if live else 'offline_multi'
    if live:
        from live_model_budget import require_enabled
        require_enabled()
    if not check_live():
        raise ValueError('ANALYSIS_STOPPED')
    script = Path(__file__).with_name('tradingagents_multi.mjs')
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATHEXT', 'SYSTEMDRIVE', 'QUANTAI_TRADINGAGENTS_DIR'}}
    if live:
        env['DEEPSEEK_API_KEY'] = os.environ['DEEPSEEK_API_KEY']
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    directory = tempfile.TemporaryDirectory(prefix='quantai-multi-agent-')
    path = Path(directory.name) / 'evidence.json'
    path.write_text(json.dumps(evidence, sort_keys=True, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    try:
        process = subprocess.Popen(
            ['node', str(script), str(output_limit), mode, str(path), str(max_calls)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, creationflags=flags,
        )
    except BaseException:
        directory.cleanup()
        raise
    deadline = time.monotonic() + timeout_seconds
    try:
        while True:
            try:
                output, err = process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() > deadline:
                    raise ValueError('ENGINE_TIMEOUT')
                if not check_live():
                    raise ValueError('ANALYSIS_STOPPED')
        if process.returncode or len(output) > 262144 or not check_live():
            stderr_tail = (err or b'').decode('utf-8', errors='replace').strip()[-300:]
            _log.warning('multi-agent engine failed rc=%s out_bytes=%s stderr=%s',
                         process.returncode, len(output or b''), stderr_tail)
            raise ValueError('ENGINE_CONTRACT_FAILED')
        result = json.loads(output)
        if (result.get('commit') != COMMIT
                or result.get('engine') != 'TradingAgents'
                or result.get('mode') != mode
                or not result.get('active_agents')
                or not result.get('events')
                or result['events'][-1]['type'] != 'turn.completed'):
            raise ValueError('ENGINE_CONTRACT_FAILED')
        if not live and result.get('external_calls') != 0:
            raise ValueError('ENGINE_CONTRACT_FAILED')
        # Raw tool-call markup in the answer means the model's tool calls were never executed.
        if 'DSML' in str(result.get('answer') or ''):
            raise ValueError('MULTI_AGENT_TOOL_MARKUP_LEAK')
        return result
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        directory.cleanup()
