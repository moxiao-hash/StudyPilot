"""Codex independent contract tests after exact D7 disposed; synthetic only."""
import os
import signal
import subprocess
import sys
from copy import deepcopy

import pytest
from . import m2_group_observer as m


def capture(data=b"101 100 S\n102 100 Z\n"):
    def snap(b):
        return dict(data=b,total_bytes=len(b),retained_bytes=len(b),dropped_bytes=0)
    return dict(returncode=0,timed_out=False,waited=True,stdout=snap(data),stderr=snap(b""))


def install(monkeypatch, result):
    calls=[]
    def run(argv, **kwargs):
        calls.append((argv,kwargs))
        return result
    monkeypatch.setattr(m,"run_leaf_fixture",run)
    return calls


def test_valid_mix_and_exact_query(monkeypatch):
    calls=install(monkeypatch,capture())
    assert m.observe_owned_group(100)==dict(status="observed",member_count=2,live_count=1,zombie_count=1)
    assert calls==[(["/bin/ps","-g","100","-o","pid=,pgid=,state="],dict(timeout_seconds=1.0,max_bytes=16384))]


@pytest.mark.parametrize("state",list("IRSTU"))
def test_all_non_zombie_states_are_live(monkeypatch,state):
    install(monkeypatch,capture(f"101 100 {state}\n".encode()))
    assert m.observe_owned_group(100)["live_count"]==1


def test_only_zombie_is_not_group_absence(monkeypatch):
    install(monkeypatch,capture(b"101 100 Z+\n"))
    assert m.observe_owned_group(100)==dict(status="observed",member_count=1,live_count=0,zombie_count=1)


@pytest.mark.parametrize("bad",[None,b"",b"101 999 S\n",b"101 100 S\n101 100 Z\n",b"101 100 Q\n",b"101 100 S extra\n",b"101 100 S\xff", b"0 100 S\n", b"9"*5000+b" 100 S\n"])
def test_bad_rows_are_unknown(monkeypatch,bad):
    result=capture() if bad is None else capture(bad)
    if bad is None:result=None
    install(monkeypatch,result)
    assert m.observe_owned_group(100)==dict(status="unknown",member_count=None,live_count=None,zombie_count=None)


@pytest.mark.parametrize("field,value",[("waited",1),("returncode",False),("returncode",1),("timed_out",None),("timed_out",True)])
def test_capture_flags_must_be_exact(monkeypatch,field,value):
    result=capture();result[field]=value;install(monkeypatch,result)
    assert m.observe_owned_group(100)["status"]=="unknown"


@pytest.mark.parametrize("field,value",[("dropped_bytes",1),("retained_bytes",0),("total_bytes",True),("data",bytearray(b"101 100 S\n"))])
def test_inconsistent_capture_is_unknown(monkeypatch,field,value):
    result=capture(b"101 100 S\n");result["stdout"][field]=value;install(monkeypatch,result)
    assert m.observe_owned_group(100)["status"]=="unknown"


def test_query_failure_unknown_without_raw_data(monkeypatch):
    def fail(*args,**kwargs):raise RuntimeError("SYNTHETIC-SECRET")
    monkeypatch.setattr(m,"run_leaf_fixture",fail)
    assert m.observe_owned_group(100)==dict(status="unknown",member_count=None,live_count=None,zombie_count=None)


@pytest.mark.parametrize("bad",[True,1,0,-1,"100",os.getpgrp()])
def test_invalid_target_never_starts_ps(monkeypatch,bad):
    calls=install(monkeypatch,capture())
    with pytest.raises((TypeError,ValueError)):m.observe_owned_group(bad)
    assert calls==[]


def test_real_owned_sleeping_leader():
    child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(5)"],start_new_session=True)
    pgid=child.pid
    try:
        result=m.observe_owned_group(pgid)
        assert result["status"]=="observed"
        assert result["live_count"]>=1
        assert set(result)=={"status","member_count","live_count","zombie_count"}
    finally:
        try:os.killpg(pgid,signal.SIGKILL)
        except ProcessLookupError:pass
        child.wait(timeout=1)
    assert child.returncode is not None
