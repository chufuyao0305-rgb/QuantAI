"""Local personal evaluation of a pinned CN WorkflowEngine and LangGraph.

Run in the dedicated environment with ``python -I -B``. The workflow is fixed
and only exercises orchestration. In-memory leaf fixtures supply report,
failure and stalled-node scenarios without activating the analysis services.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
from unittest.mock import patch
from uuid import uuid4

CN_COMMIT = '7f7afac61695d599edb7b579af004c236d940aa2'
PLATFORM = Path(__file__).resolve().parents[2]
ROOT = PLATFORM / '.tmp' / 'm0-cn-workflow'
SOURCE = ROOT / 'source-core-7f7afac6'
INPUTS = {'ticker': 'M0_FIXTURE', 'trade_date': '2024-01-02'}
REPORT = 'Synthetic content for orchestration verification.'
WORKFLOW = {
    'id': 'm0-cn-personal-evaluation', 'name': 'M0 control flow fixture',
    'nodes': [{'id': name, 'type': node_type} for name, node_type in (
        ('start', 'start'), ('parallel_analysts', 'parallel'), ('merge_analysts', 'merge'), ('end', 'end'))],
    'edges': [{'id': f'e{i}', 'source': src, 'target': dst} for i, (src, dst) in enumerate(
        [('start', 'parallel_analysts'), ('parallel_analysts', 'merge_analysts'), ('merge_analysts', 'end')])],
}


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def engine_state(engine):
    state = engine.last_execution.state
    return getattr(state, 'value', state)


def make_progress(events):
    def progress(progress, step_name, task_id, **_):
        events.append({'progress': progress, 'step': step_name, 'task_id': task_id})
    return progress


def inject_leaf(engine, implementation):
    original = engine._builder._create_node_function
    return patch.object(engine._builder, '_create_node_function',
                        side_effect=lambda node: implementation if node.id == 'merge_analysts' else original(node))


class FixtureCancel(Exception):
    pass


async def evaluate():
    blocked = []

    def offline(event, _args):
        if event in {'socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.sendto', 'subprocess.Popen'}:
            blocked.append(event)
            raise RuntimeError('EXTERNAL_IO_BLOCKED')

    # Install after the Windows event loop has made its private wakeup socket.
    sys.addaudithook(offline)
    sys.path.insert(0, str(SOURCE))
    from core.workflow import WorkflowEngine
    import core.workflow.engine as upstream

    if not Path(upstream.__file__).resolve().is_relative_to(SOURCE):
        raise AssertionError('ENGINE_SOURCE_MISMATCH')

    def create(task_id, definition=WORKFLOW):
        return WorkflowEngine(task_id=task_id).load_from_dict(definition)

    invalid = create('invalid', {**WORKFLOW, 'edges': [*WORKFLOW['edges'][:-1],
                      {'id': 'invalid-target', 'source': 'merge_analysts', 'target': 'missing'}]})
    errors = [error.code for error in invalid.validate().errors]
    assert errors
    try:
        invalid.compile()
    except ValueError:
        pass
    else:
        raise AssertionError('INVALID_GRAPH_COMPILED')

    native = create('builtin-control')
    assert native.validate().is_valid
    native_progress = []
    result = await native.execute_async(INPUTS, progress_callback=make_progress(native_progress))
    assert engine_state(native) == 'completed'
    assert result['ticker'] == INPUTS['ticker']
    assert [entry['progress'] for entry in native_progress] == sorted(entry['progress'] for entry in native_progress)
    assert len(native_progress) >= 4 and native_progress[-1]['step'] == 'completed'

    report_engine = create('report-fixture')

    async def fixture_report(_state):
        return {'market_report': REPORT}

    with inject_leaf(report_engine, fixture_report):
        formatted = await report_engine.execute_async(INPUTS)
    assert engine_state(report_engine) == 'completed'
    assert formatted['structured_reports']['market_report']['content'] == REPORT
    assert any(item['field'] == 'market_report' and item['has_content'] for item in formatted['report_manifest'])

    stream_engine = create('stream')
    events = [event async for event in stream_engine.execute_stream(INPUTS)]
    assert [event['type'] for event in events] == ['node_output', 'node_output', 'completed']
    assert len({event['execution_id'] for event in events}) == 1
    assert engine_state(stream_engine) == 'completed'

    failed_engine = create('failure')

    async def fail(_state):
        raise RuntimeError('FIXTURE_NODE_FAILED')

    with inject_leaf(failed_engine, fail):
        try:
            await failed_engine.execute_async(INPUTS)
        except RuntimeError as error:
            assert str(error) == 'FIXTURE_NODE_FAILED'
        else:
            raise AssertionError('NODE_FAILURE_WAS_NOT_PROPAGATED')
    assert engine_state(failed_engine) == 'failed'
    assert not failed_engine.last_execution.outputs

    callback_engine = create('callback-cancel')
    callback_steps = []

    def try_callback_cancel(step_name, **_):
        callback_steps.append(step_name)
        if step_name not in {'compile', 'start', 'completed', 'error'}:
            raise FixtureCancel('FIXTURE_CANCEL_REQUEST')

    await callback_engine.execute_async(INPUTS, progress_callback=try_callback_cancel)
    # The pinned build logs and swallows Exception from the callback.
    assert len(callback_steps) >= 4 and callback_steps[-1] == 'completed'
    assert engine_state(callback_engine) == 'completed'

    cancelled_engine = create('task-cancel')
    waiting = asyncio.Event()
    cleaned = asyncio.Event()
    cancelled_progress = []

    async def stall(_state):
        waiting.set()
        try:
            await asyncio.Future()
        finally:
            cleaned.set()

    with inject_leaf(cancelled_engine, stall):
        task = asyncio.create_task(cancelled_engine.execute_async(INPUTS, progress_callback=make_progress(cancelled_progress)))
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
        finally:
            task.cancel()
            [outcome] = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert isinstance(outcome, asyncio.CancelledError) and task.cancelled()
    assert cleaned.is_set() and not cancelled_engine.last_execution.outputs
    assert not any(entry['step'] == 'completed' for entry in cancelled_progress)
    # Cancellation is observed externally; this upstream record is left running.
    assert engine_state(cancelled_engine) == 'running'
    assert not blocked, f'Unexpected external IO attempts: {blocked}'

    return {
        'invalid_definition': {'rejected': True, 'errors': errors},
        'builtin_control': {'state': engine_state(native), 'progress': native_progress},
        'fixture_report': {'state': engine_state(report_engine), 'manifest_count': len(formatted['report_manifest'])},
        'stream': {'state': engine_state(stream_engine), 'events': [e['type'] for e in events]},
        'fixture_failure': {'state': engine_state(failed_engine), 'output': False},
        'callback_cancellation': {'state': engine_state(callback_engine), 'steps': callback_steps,
                                  'cancel_enforced': False},
        'async_task_cancellation': {'observed': 'cancelled', 'engine_state': engine_state(cancelled_engine),
                                    'leaf_cleaned': True, 'output': False},
    }


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or not (SOURCE / 'LICENSE').is_file():
        raise SystemExit('Use the prepared personal evaluation environment with python -I -B')
    # Cache Windows platform detection before blocking the stdlib's OS query subprocess.
    platform.uname()
    run = ROOT / 'runs' / uuid4().hex
    run.mkdir(parents=True, exist_ok=False)
    os.chdir(run)
    # The engine snapshot has no user .env. Do not inherit service credentials.
    keep = {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'SYSTEMDRIVE', 'PATH'}
    for name in list(os.environ):
        if name.upper() not in keep:
            del os.environ[name]
    os.environ['DOTENV_FILE'] = str(run / 'no-secrets.env')
    os.environ['USE_MONGODB_STORAGE'] = 'false'
    os.environ['LANGSMITH_TRACING'] = 'false'
    cases = asyncio.run(asyncio.wait_for(evaluate(), timeout=20))
    report = {
        'status': 'observations_verified', 'scope': 'local personal evaluation', 'commit': CN_COMMIT,
        'python': platform.python_version(), 'actual_engine_and_graph': True, 'network_attempts': 0,
        'fixture_leaf_cases': ['fixture_report', 'fixture_failure', 'async_task_cancellation'],
        'packages': {key: importlib.metadata.version(key) for key in (
            'langgraph', 'langgraph-checkpoint', 'langgraph-prebuilt', 'langgraph-sdk', 'langchain-core',
            'pydantic', 'pandas', 'toml')},
        'source_archive_sha256': file_sha(ROOT / 'source.tar'),
        'engine_sha256': file_sha(SOURCE / 'core' / 'workflow' / 'engine.py'),
        'license_sha256': file_sha(SOURCE / 'LICENSE'), 'probe_sha256': file_sha(Path(__file__)),
        'package_lock_sha256': file_sha(Path(__file__).with_name('requirements-cn-workflow-win-py312.lock.txt')),
        'cases': cases, 'native_cancel_contract_ready': False,
    }
    (run / 'verification.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({**report, 'artifact_directory': str(run.relative_to(PLATFORM))}, indent=2, ensure_ascii=True))


if __name__ == '__main__':
    main()
