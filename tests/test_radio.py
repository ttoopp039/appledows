"""Fake service only. No request goes to a Windows service."""
import json
import os
from uuid import uuid4

import _winapi as win
import pytest

from poddesk import radio


@pytest.mark.parametrize("case,message", [
    ("disabled", "已禁用"), ("manual", "已停止"), ("missing", "未找到"),
    ("denied", "访问权限"), ("starting", "尚未就绪"),
])
def test_unavailable_service_does_not_open_pipe(monkeypatch, case, message):
    from types import SimpleNamespace

    def lookup(name):
        assert name == "PodDeskWireless"
        if case == "missing":
            raise radio.psutil.NoSuchProcess(-1)
        if case == "denied":
            raise radio.psutil.AccessDenied()
        return SimpleNamespace(status=lambda: "start_pending" if case == "starting" else "stopped",
                               start_type=lambda: case)

    monkeypatch.setattr(radio.psutil, "win_service_get", lookup)
    monkeypatch.setattr(win, "CreateFile", lambda *a: pytest.fail("unexpected pipe connection"))
    with pytest.raises(ValueError, match=message) as error:
        radio.Radio().wake()
    assert isinstance(error.value, radio.ServiceUnavailable) == (case in ("missing", "disabled"))


def test_keepalive_needs_explicit_wake_and_same_service():
    seen = []
    now = [1]
    def send(wake, expected=None):
        seen.append((wake, expected))
        return 34
    r = radio.Radio(send, lambda: now[0])
    r.touch()
    assert not seen
    r.wake()
    now[0] = 4
    r.touch()
    assert seen == [(True, None)]
    now[0] = 7
    r.touch()
    assert seen[-1] == (False, 34)


@pytest.mark.parametrize("mode,wake,state", [
    ("off", True, "off"), ("ondemand", True, "off"), ("ondemand", False, "on"),
    ("dedicated", True, "on"), ("concurrent", True, "starting"), ("unknown", True, "off"),
    ("ondemand", True, "error"), ("ondemand", True, None),
])
def test_allowlisted_wire(monkeypatch, mode, wake, state):
    path = r"\\.\pipe\PodDesk-test-" + uuid4().hex
    server = win.CreateNamedPipe(path, win.PIPE_ACCESS_DUPLEX | win.FILE_FLAG_OVERLAPPED, 0,
                                 1, 8192, 8192, 0, 0)
    original = win.CreateFile
    def redirect(name, *args):
        assert name == r"\\.\pipe\PodDeskWireless"
        handle = original(path, *args)
        line = json.dumps(dict(event="state", mode=mode, radio=state)).encode() + b"\n"
        radio._finish(*win.WriteFile(server, line, overlapped=True))
        return handle
    monkeypatch.setattr(win, "CreateFile", redirect)
    monkeypatch.setattr(radio, "_pid", os.getpid)
    write = win.WriteFile
    def guarded(handle, *args, **kwargs):
        if handle != server:
            assert not wake or (mode == "ondemand" and state == "off")
        return write(handle, *args, **kwargs)
    monkeypatch.setattr(win, "WriteFile", guarded)
    try:
        if mode in ("off", "unknown") or state in ("error", None):
            with pytest.raises(ValueError):
                radio._send(wake)
            return
        if wake and state in ("on", "starting"):
            assert radio._send(True) is None
            return
        assert radio._send(wake) == os.getpid()
        ov, status = win.ReadFile(server, 4096, overlapped=True)
        radio._finish(ov, status)
        cmds = [json.loads(v) for v in bytes(ov.getbuffer()).splitlines()]
        assert cmds == ([dict(do="client-open"), dict(do="wake", retry=False, fromBle=False)]
                        if wake else [dict(do="touch")])
    finally:
        win.CloseHandle(server)
