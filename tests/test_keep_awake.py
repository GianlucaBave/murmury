import ctypes
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from copilot.app import allow_sleep, keep_awake


class FakeSetThreadExecutionState:
    """Stands in for the Windows function: notes the flags, and returns what Windows would."""

    def __init__(self, returns=0x80000000):
        self.flags, self.returns = [], returns

    def __call__(self, flags):
        self.flags.append(flags)
        return self.returns


def on_windows(monkeypatch, returns=0x80000000):
    call = FakeSetThreadExecutionState(returns)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(SetThreadExecutionState=call)),
                        raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda args: pytest.fail(f"started {args}"))
    return call


def test_keep_awake_starts_caffeinate_on_darwin(monkeypatch):
    started = []

    def fake_popen(args):
        started.append(args)

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(os, "getpid", lambda: 1234)
    keep_awake()
    assert started == [["caffeinate", "-di", "-w", "1234"]]


def test_keep_awake_asks_windows_for_the_display_and_the_system(monkeypatch, capsys):
    call = on_windows(monkeypatch)
    keep_awake()
    assert call.flags == [0x80000003]
    assert capsys.readouterr().err == ""


def test_a_refusal_from_windows_is_one_line_and_no_error(monkeypatch, capsys):
    call = on_windows(monkeypatch, returns=0)
    keep_awake()
    assert call.flags == [0x80000003]
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "could not keep the screen awake" in err


def test_without_windll_it_is_the_same_line(monkeypatch, capsys):
    on_windows(monkeypatch)
    monkeypatch.delattr(ctypes, "windll")
    keep_awake()
    allow_sleep()
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "could not keep the screen awake" in err


def test_allow_sleep_takes_the_request_back_on_windows(monkeypatch):
    call = on_windows(monkeypatch)
    allow_sleep()
    assert call.flags == [0x80000000]


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_allow_sleep_does_nothing_elsewhere(monkeypatch, platform):
    call = on_windows(monkeypatch)
    monkeypatch.setattr(sys, "platform", platform)
    allow_sleep()
    assert call.flags == []


def test_keep_awake_does_nothing_on_linux(monkeypatch):
    started = []

    def fake_popen(args):
        started.append(args)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    keep_awake()
    assert started == []
