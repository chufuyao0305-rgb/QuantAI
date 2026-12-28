"""Real subprocess interruption while the (loopback test double) model endpoint stalls."""
import time
import pytest
import deepseek_test_double
from engines import tradingagents as adapter

EVIDENCE = dict(kind='single_stock', instrument='CN:SH:600000', as_of='2024-01-05',
                bars=[dict(date='2024-01-05', open=1.0, close=1.1)])


def track(monkeypatch):
    processes=[]
    original=adapter.subprocess.Popen
    def start(*args,**kwargs):
        assert [k for k in kwargs['env'] if 'KEY' in k]==['DEEPSEEK_API_KEY']
        assert not any('DATABASE' in k for k in kwargs['env'])
        process=original(*args,**kwargs)
        processes.append(process)
        return process
    monkeypatch.setattr(adapter.subprocess,'Popen',start)
    return processes


def test_cancel_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    deepseek_test_double.behave(stall=True)
    calls=0
    def active():
        nonlocal calls
        calls+=1
        return calls<4
    started=time.monotonic()
    with pytest.raises(ValueError,match='ANALYSIS_STOPPED'):
        adapter.run(active,evidence=EVIDENCE)
    assert time.monotonic()-started<10
    assert len(processes)==1 and processes[0].poll() is not None


def test_timeout_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    deepseek_test_double.behave(stall=True)
    with pytest.raises(ValueError,match='ENGINE_TIMEOUT'):
        adapter.run(lambda:True,evidence=EVIDENCE,timeout_seconds=1)
    assert len(processes)==1 and processes[0].poll() is not None


def test_inactive_lease_does_not_start_child(monkeypatch):
    processes=track(monkeypatch)
    with pytest.raises(ValueError,match='ANALYSIS_STOPPED'):
        adapter.run(lambda:False,evidence=EVIDENCE)
    assert not processes


def test_lease_check_failure_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    deepseek_test_double.behave(stall=True)
    calls=0
    def active():
        nonlocal calls
        calls+=1
        if calls>1:
            raise RuntimeError('lease store unavailable')
        return True
    with pytest.raises(RuntimeError,match='lease store unavailable'):
        adapter.run(active,evidence=EVIDENCE)
    assert len(processes)==1 and processes[0].poll() is not None


def test_engine_rejects_non_loopback_endpoint(monkeypatch):
    processes=track(monkeypatch)
    monkeypatch.setenv('QUANTAI_DEEPSEEK_BASE_URL','http://api.example.com')
    with pytest.raises(ValueError,match='DEEPSEEK_ENDPOINT_INVALID'):
        adapter.run(lambda:True,evidence=EVIDENCE)
    assert not processes
