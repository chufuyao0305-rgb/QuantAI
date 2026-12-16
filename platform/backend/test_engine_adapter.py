"""Real subprocess interruption, without a live model transport."""
import time
import pytest
from engines import tradingagents as adapter


def track(monkeypatch):
    processes=[]
    original=adapter.subprocess.Popen
    def start(*args,**kwargs):
        assert not any('KEY' in k or 'DATABASE' in k for k in kwargs['env'])
        process=original(*args,**kwargs)
        processes.append(process)
        return process
    monkeypatch.setattr(adapter.subprocess,'Popen',start)
    return processes


def test_cancel_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    calls=0
    def active():
        nonlocal calls
        calls+=1
        return calls<4
    started=time.monotonic()
    with pytest.raises(ValueError,match='ANALYSIS_STOPPED'):
        adapter.run(active,transport_mode='stall')
    assert time.monotonic()-started<10
    assert len(processes)==1 and processes[0].poll() is not None


def test_timeout_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    with pytest.raises(ValueError,match='ENGINE_TIMEOUT'):
        adapter.run(lambda:True,timeout_seconds=1,transport_mode='stall')
    assert len(processes)==1 and processes[0].poll() is not None


def test_inactive_lease_does_not_start_child(monkeypatch):
    processes=track(monkeypatch)
    with pytest.raises(ValueError,match='ANALYSIS_STOPPED'):
        adapter.run(lambda:False)
    assert not processes


def test_lease_check_failure_terminates_actual_child(monkeypatch):
    processes=track(monkeypatch)
    calls=0
    def active():
        nonlocal calls
        calls+=1
        if calls>1:
            raise RuntimeError('lease store unavailable')
        return True
    with pytest.raises(RuntimeError,match='lease store unavailable'):
        adapter.run(active,transport_mode='stall')
    assert len(processes)==1 and processes[0].poll() is not None
