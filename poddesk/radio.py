"""Verified local radio pipe shared by AirDrop and the Wi-Fi page."""
import _winapi as win
from contextlib import contextmanager
import ctypes
import json
import time

import psutil


class ServiceUnavailable(ValueError):
    """A wake request cannot repair the Windows service configuration."""


def _pid():
    try:
        service = psutil.win_service_get("PodDeskWireless")
        status = service.status()
        if status == "running":
            return service.pid()
        if service.start_type() == "disabled":
            raise ServiceUnavailable("PodDeskWireless 已禁用。若已还原网卡，请先修复无线驱动和服务，再重新开启 AirDrop。")
        if status == "stopped":
            raise ValueError("PodDeskWireless 已停止。请先启动无线服务，再重新连接。")
        raise ValueError("PodDeskWireless 尚未就绪，请稍后重新连接。")
    except psutil.NoSuchProcess as exc:
        raise ServiceUnavailable("未找到 PodDeskWireless。请先安装兼容的无线服务和驱动，再重新开启 AirDrop。") from exc
    except (OSError, psutil.Error) as exc:
        raise ValueError("无法读取 PodDeskWireless 状态，请检查系统服务访问权限。") from exc


def _finish(ov, status):
    if status == win.ERROR_IO_PENDING and win.WaitForSingleObject(ov.event, 500) != win.WAIT_OBJECT_0:
        ov.cancel()
        ov.GetOverlappedResult(True)
        raise TimeoutError
    count, error = ov.GetOverlappedResult(True)
    if error or not count:
        raise OSError
    return count


def read_state(handle):
    # Drain the initial status before writing. No SSID, card id or profile is retained.
    buf = bytearray()
    deadline = time.monotonic() + 1
    while len(buf) < 256 * 1024 and time.monotonic() < deadline:
        ov, status = win.ReadFile(handle, 8192, overlapped=True)
        _finish(ov, status)
        buf.extend(ov.getbuffer())
        if b"\n" in buf:
            try:
                state = json.loads(buf.partition(b"\n")[0])
            except (ValueError, RecursionError):
                break
            if not isinstance(state, dict) or state.get("event") != "state":
                break
            return state
    raise ValueError("无线服务状态格式不兼容")


@contextmanager
def service_pipe(expected=None):
    pid = _pid()
    if not pid or (expected is not None and pid != expected):
        raise ValueError("无线服务进程已变化，请重新连接。")
    try:
        handle = win.CreateFile(r"\\.\pipe\PodDeskWireless", win.GENERIC_READ | win.GENERIC_WRITE,
                                0, 0, win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | 0x110000, 0)
        try:
            owner = ctypes.c_uint32()
            ok = ctypes.windll.kernel32.GetNamedPipeServerProcessId(ctypes.c_void_p(handle), ctypes.byref(owner))
            if not ok or owner.value != pid or _pid() != pid:
                raise ValueError("无法验证无线服务身份")
            yield handle, pid, read_state(handle)
        finally:
            win.CloseHandle(handle)
    except OSError as exc:
        raise ValueError("无法联系无线服务，请检查 PodDeskWireless 状态") from exc

def write_frame(handle, message):
    if _finish(*win.WriteFile(handle, message, overlapped=True)) != len(message):
        raise OSError


def _send(wake: bool, expected=None):
    message = (b'{"do":"client-open"}\n{"do":"wake","retry":false,"fromBle":false}\n'
               if wake else b'{"do":"touch"}\n')
    with service_pipe(expected) as (handle, pid, state):
        if state.get("mode") == "off" or state.get("modeChanging", False) is not False:
            raise ValueError("无线服务处于关闭或切换状态，请先核对无线模式")
        if (state.get("mode") not in ("ondemand", "concurrent", "dedicated")
                or state.get("radio") not in ("off", "starting", "on", "error")):
            raise ValueError("无线服务状态格式不兼容")
        if state["radio"] == "error":
            raise ValueError("无线服务报告网卡异常，请先检查驱动和设备状态")
        if wake and state["radio"] in ("starting", "on"):
            return None
        write_frame(handle, message)
        return pid


class Radio:
    """Wake once. Only active transfers or undecided incoming offers defer idle hand-back."""
    def __init__(self, send=_send, clock=time.monotonic):
        self.send = send
        self.now = clock
        self.pid = None
        self.due = 0

    def wake(self):
        if self.now() < self.due:
            raise ValueError("已请求唤醒，请等待接口就绪")
        self.pid = self.send(True)
        self.due = self.now() + 5
        return self.pid is not None

    def touch(self):
        if self.pid is not None and self.now() >= self.due:
            self.due = self.now() + 5
            try:
                self.send(False, self.pid)
            except ValueError:
                self.pid = None
                raise
