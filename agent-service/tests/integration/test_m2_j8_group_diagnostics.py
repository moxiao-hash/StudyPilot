"""Independent Codex acceptance tests for saved J8 draft after exact abort."""
import sys
import signal
import pytest
from . import m2_owned_group as m

UNKNOWN=dict(status="unknown",member_count=None,live_count=None,zombie_count=None)


def test_default_never_calls_observer(monkeypatch):
    def fail(*a,**kw):raise AssertionError("must not observe")
    monkeypatch.setattr(m,"observe_owned_group",fail)
    r=m.run_owned_group([sys.executable,"-c","pass"])
    assert "group_observation" not in r


def test_diagnostic_after_wait_no_new_destructive_signals(monkeypatch):
    events=[]
    real_spawn=m.subprocess.Popen
    real_signal=m.os.killpg
    def spawn(*a,**kw):
        p=real_spawn(*a,**kw);real_wait=p.wait
        def wait(*args,**kwargs):events.append("wait");return real_wait(*args,**kwargs)
        p.wait=wait;return p
    def killpg(pgid,sig):
        if sig:events.append("signal")
        return real_signal(pgid,sig)
    def observe(pgid):
        events.append("observe")
        return dict(status="observed",member_count=1,live_count=0,zombie_count=1)
    monkeypatch.setattr(m.subprocess,"Popen",spawn)
    monkeypatch.setattr(m.os,"killpg",killpg)
    monkeypatch.setattr(m,"observe_owned_group",observe)
    monkeypatch.setattr(m,"_probe_group_absent",lambda *args:None)
    r=m.run_owned_group([sys.executable,"-c","pass"],observe_after_cleanup=True)
    assert events.index("signal")<events.index("wait")<events.index("observe")
    assert "signal" not in events[events.index("wait")+1:]
    assert r["leader_reaped"] and r["group_absent"] is None and r["unknown"] is True
    assert r["group_observation"]["live_count"]==0


def test_insufficient_budget_skips_ps(monkeypatch):
    monkeypatch.setattr(m,"_OBSERVE_RESERVE",100.0)
    def fail(*a,**kw):raise AssertionError("no budget")
    monkeypatch.setattr(m,"observe_owned_group",fail)
    r=m.run_owned_group([sys.executable,"-c","pass"],observe_after_cleanup=True)
    assert r["group_observation"]==UNKNOWN


@pytest.mark.parametrize("bad",[None,{"status":"observed"},{"status":"unknown","member_count":0,"live_count":0,"zombie_count":0},{"status":"observed","member_count":1,"live_count":True,"zombie_count":0},{"status":"observed","member_count":1,"live_count":0,"zombie_count":0},dict(UNKNOWN,raw="SYNTHETIC-MARKER")])
def test_invalid_observation_is_unknown(monkeypatch,bad):
    monkeypatch.setattr(m,"observe_owned_group",lambda pgid:bad)
    r=m.run_owned_group([sys.executable,"-c","pass"],observe_after_cleanup=True)
    assert r["group_observation"]==UNKNOWN


def test_observer_failure_does_not_lose_reap(monkeypatch):
    def fail(pgid):raise RuntimeError("SYNTHETIC-MARKER")
    monkeypatch.setattr(m,"observe_owned_group",fail)
    r=m.run_owned_group([sys.executable,"-c","pass"],observe_after_cleanup=True)
    assert r["leader_reaped"] and r["group_observation"]==UNKNOWN


@pytest.mark.parametrize("bad",[None,1,"true"])
def test_flag_must_be_exact_bool_before_spawn(monkeypatch,bad):
    def fail(*a,**kw):raise AssertionError("must reject before spawn")
    monkeypatch.setattr(m,"_spawn",fail)
    with pytest.raises(TypeError):m.run_owned_group([sys.executable,"-c","pass"],observe_after_cleanup=bad)
