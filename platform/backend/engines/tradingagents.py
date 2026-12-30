"""Bounded subprocess adapter for the pinned engine; DeepSeek is the only model transport."""
import json
import logging
import os
from pathlib import Path
import subprocess
import time

_log = logging.getLogger(__name__)
import tempfile

COMMIT = '1441337941cfca71085719daa1997cb3a4335694'
ENGINE_SCRIPT = 'tradingagents_engine.mjs'
_ENV_ALLOWED = {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PATHEXT','SYSTEMDRIVE','QUANTAI_TRADINGAGENTS_DIR',
                'QUANTAI_DEEPSEEK_BASE_URL'}


class BeforeDispatchError(ValueError):
    """The child stopped before making any provider request."""


def _engine_env():
    # Only the explicitly enabled provider credential enters the subprocess.
    env={k:v for k,v in os.environ.items() if k.upper() in _ENV_ALLOWED}
    env['DEEPSEEK_API_KEY']=os.environ['DEEPSEEK_API_KEY']
    return env


def engine_timeout(output_limit):
    # Streaming time grows with the output cap; the engine's own watchdog fires 5 seconds earlier.
    return 25+output_limit//32


def run(check_live,output_limit=512,*,evidence,timeout_seconds=None,language=None,blind_eval=False):
    timeout_seconds=timeout_seconds or engine_timeout(output_limit)
    if not 0<timeout_seconds<=engine_timeout(4096):
        raise BeforeDispatchError('ENGINE_INVALID_LIMIT')
    from live_model_budget import require_enabled
    require_enabled()
    if evidence is None:
        raise BeforeDispatchError('ENGINE_EVIDENCE_REQUIRED')
    if not check_live():
        raise BeforeDispatchError('ANALYSIS_STOPPED')
    script=Path(__file__).with_name(ENGINE_SCRIPT)
    env=_engine_env()
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    directory=tempfile.TemporaryDirectory(prefix='quantai-engine-evidence-')
    path=Path(directory.name)/'evidence.json'
    path.write_text(json.dumps(evidence,sort_keys=True,separators=(',',':'),allow_nan=False),encoding='utf-8')
    cmd=['node',str(script),str(output_limit),str(path)]
    # NOTE: 通过独立命令行参数传递语言偏好与双盲开关，避免修改 evidence.json 导致 evidence_sha256 与回放键漂移
    if language in ('zh','en') or blind_eval:
        cmd.append(language if language in ('zh','en') else '')
        if blind_eval:
            cmd.append('blind')
    marker = path.with_suffix('.sent')
    env['QUANTAI_DISPATCH_MARKER'] = str(marker)
    try:
        process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 env=env,creationflags=flags)
    except Exception as error:
        directory.cleanup()
        raise BeforeDispatchError('ENGINE_CONTRACT_FAILED') from error
    deadline=time.monotonic()+timeout_seconds
    try:
        while True:
            try:
                output,err=process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic()>deadline:
                    raise ValueError('ENGINE_TIMEOUT')
                if not check_live():
                    raise ValueError('ANALYSIS_STOPPED')
        if process.returncode or len(output)>65536 or not check_live():
            _log.warning('engine failed rc=%s out_bytes=%s stderr=%s',process.returncode,len(output or b''),
                         (err or b'').decode('utf-8',errors='replace').strip()[-300:])
            raise ValueError('ENGINE_CONTRACT_FAILED')
        result=json.loads(output)
        if (result.get('commit')!=COMMIT or result.get('external_calls')!=1
            or result.get('engine')!='TradingAgents' or result.get('mode')!='deepseek_live'
            or not result.get('events') or result['events'][-1]['type']!='turn.completed'):
            raise ValueError('ENGINE_CONTRACT_FAILED')
        return result
    except Exception as error:
        # Wait for exit first so a cancellation cannot race the dispatch marker.
        if process.poll() is None:
            process.kill()
            process.communicate()
        if not marker.exists():
            raise BeforeDispatchError(str(error)) from error
        raise
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        directory.cleanup()


def run_multi_agent(
    check_live,
    evidence: dict,
    *,
    output_limit: int = 1536,
    timeout_seconds: int = 30,
    max_calls: int = 6,
) -> dict:
    """Run TradingAgents with activated specialist agents (`equity/macro/quant/risk`)
    and local read-only PIT data tool providers (zero direct third-party data calls)."""
    if not isinstance(evidence, dict):
        raise BeforeDispatchError('ENGINE_EVIDENCE_REQUIRED')
    if not 0 < timeout_seconds <= 60 or not 2 <= max_calls <= 10:
        raise BeforeDispatchError('ENGINE_INVALID_LIMIT')
    mode = 'deepseek_multi'
    from live_model_budget import require_enabled
    require_enabled()
    if not check_live():
        raise BeforeDispatchError('ANALYSIS_STOPPED')
    script = Path(__file__).with_name('tradingagents_multi.mjs')
    env = _engine_env()
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    directory = tempfile.TemporaryDirectory(prefix='quantai-multi-agent-')
    path = Path(directory.name) / 'evidence.json'
    path.write_text(json.dumps(evidence, sort_keys=True, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    marker = path.with_suffix('.sent')
    env['QUANTAI_DISPATCH_MARKER'] = str(marker)
    try:
        process = subprocess.Popen(
            ['node', str(script), str(output_limit), mode, str(path), str(max_calls)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, creationflags=flags,
        )
    except Exception as error:
        directory.cleanup()
        raise BeforeDispatchError('ENGINE_CONTRACT_FAILED') from error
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
        # Raw tool-call markup in the answer means the model's tool calls were never executed.
        if 'DSML' in str(result.get('answer') or ''):
            raise ValueError('MULTI_AGENT_TOOL_MARKUP_LEAK')
        return result
    except Exception as error:
        # Wait for exit first so a cancellation cannot race the dispatch marker.
        if process.poll() is None:
            process.kill()
            process.communicate()
        if not marker.exists():
            raise BeforeDispatchError(str(error)) from error
        raise
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        directory.cleanup()
