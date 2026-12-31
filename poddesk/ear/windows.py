"""Windows Bluetooth inventory, explicit discovery, audio and AAP adapters."""
from __future__ import annotations

import _winapi as win
from contextlib import contextmanager
from dataclasses import dataclass
import datetime
import asyncio
import ctypes as c
import json
import os
from pathlib import Path
import re
from uuid import UUID

import psutil

from .protocol import external, label, snapshot


class Search(c.Structure):
    _fields_ = [("size", c.c_uint32), ("authenticated", c.c_int), ("remembered", c.c_int),
                ("unknown", c.c_int), ("connected", c.c_int), ("inquiry", c.c_int),
                ("timeout", c.c_ubyte), ("radio", c.c_void_p)]


class DeviceInfo(c.Structure):
    _fields_ = [
        ("size", c.c_uint32), ("address", c.c_ulonglong), ("class_of_device", c.c_uint32),
        ("connected", c.c_int), ("remembered", c.c_int), ("authenticated", c.c_int),
        ("timestamps", c.c_ushort * 16), ("name", c.c_wchar * 248),
    ]


def service_ids(ids):
    """AAP service nodes only. A human-readable Bluetooth name is not an identifier."""
    prefix = r"BTHENUM\{74EC2172-0BAD-4D01-8F77-997B2BE0722A}"
    found = {}
    for item in ids:
        text = item.upper()
        if not text.startswith(prefix):
            continue
        addr = re.search(r"&([A-F0-9]{12})_C", text)
        if not addr:
            continue
        address = int(addr[1], 16)
        product = re.search(r"_VID&0001004C_PID&([A-F0-9]{4})", text)
        found[address] = int(product[1], 16) if product else found.get(address, 0)
    return found


def _present_nodes():
    config = c.WinDLL("cfgmgr32", winmode=0x800)
    count = c.c_uint32()
    present_enumerator = 0x101
    if config.CM_Get_Device_ID_List_SizeW(c.byref(count), "BTHENUM", present_enumerator):
        raise OSError("device list unavailable")
    if not 1 < count.value <= 2_000_000:
        return []
    buf = c.create_unicode_buffer(count.value)
    if config.CM_Get_Device_ID_ListW("BTHENUM", buf, count, present_enumerator):
        raise OSError("device list changed")
    return buf[:].split("\0")


@dataclass(frozen=True)
class Device:
    name: str
    connected: bool
    audio: bool
    product: int | None  # None means no AAP service node


def devices(inquiry=False):
    """Read classic Bluetooth pairs, or explicitly inquire for fresh unpaired devices."""
    api = c.WinDLL("BluetoothApis", winmode=0x800, use_last_error=True)
    api.BluetoothFindFirstDevice.restype = c.c_void_p
    search = Search(c.sizeof(Search), True, True, inquiry, True, inquiry, 4 if inquiry else 0, None)
    item = DeviceInfo(size=c.sizeof(DeviceInfo))
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=2)
    query = c.c_void_p(api.BluetoothFindFirstDevice(c.byref(search), c.byref(item)))
    result = {}
    if not query:
        if c.get_last_error() == 259:  # ERROR_NO_MORE_ITEMS
            return result
        raise c.WinError(c.get_last_error())
    try:
        nodes = _present_nodes()
        aap = service_ids(nodes)
        sinks = {int(m[1], 16) for node in nodes if node.upper().startswith("BTHENUM\\{0000110B-")
                 if (m := re.search(r"&([A-F0-9]{12})_C", node.upper()))}
        while True:
            addr = item.address
            paired = item.authenticated and item.remembered
            if (not inquiry and paired) or (inquiry and not paired and _recent(item, since)):
                audio = addr in aap or addr in sinks or (item.class_of_device & 0x1F00) == 0x0400
                result[addr] = Device(label(item.name, "蓝牙音频设备" if audio else "蓝牙设备"),
                                      bool(item.connected), audio, aap.get(addr))
            item = DeviceInfo(size=c.sizeof(DeviceInfo))
            if not api.BluetoothFindNextDevice(query, c.byref(item)):
                if c.get_last_error() != 259:
                    raise c.WinError(c.get_last_error())
                break
    finally:
        api.BluetoothFindDeviceClose(query)
    return result


def _recent(item, since):
    y, m, _, d, h, minute, s, ms = item.timestamps[:8]
    try:
        return datetime.datetime(y, m, d, h, minute, s, ms * 1000, datetime.UTC) >= since
    except ValueError:
        return False


def _guid(text):
    return (c.c_ubyte * 16).from_buffer_copy(UUID(text).bytes_le)


# PKEY_Device_ContainerId and DEVPKEY_Device_ContainerId share one PROPERTYKEY.
_container = c.create_string_buffer(UUID("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c").bytes_le + b"\x02\0\0\0")


def _paired_container(address):
    prefix = f"BTHENUM\\DEV_{address:012X}\\"
    cfg = c.WinDLL("cfgmgr32", winmode=0x800)
    for item in _present_nodes():
        if not item.upper().startswith(prefix):
            continue
        node, kind, size = c.c_uint32(), c.c_uint32(), c.c_uint32(16)
        data = c.create_string_buffer(16)
        if cfg.CM_Locate_DevNodeW(c.byref(node), item, 0):
            continue
        if not cfg.CM_Get_DevNode_PropertyW(node, _container, c.byref(kind), data, c.byref(size), 0):
            if kind.value == 13 and size.value == 16:
                return data.raw
    return None


def _call(obj, index, *args):
    # COM interface pointer → vtable slot. Every argument is an explicit ctypes value.
    ptr = c.c_void_p
    slot = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents[index]
    signature = c.WINFUNCTYPE(c.c_long, ptr, *(type(a) for a in args))
    return signature(slot)(obj, *args)


@contextmanager
def _com():
    obj = c.c_void_p()
    try:
        yield obj
    finally:
        if obj:
            _call(obj, 2)  # IUnknown::Release


@contextmanager
def _enumerator():
    ole = c.WinDLL("ole32", winmode=0x800)
    if ole.CoInitializeEx(None, 0) < 0:
        raise OSError("COM unavailable")
    try:
        with _com() as enum:
            cls = _guid("bcde0395-e52f-467c-8e3d-c4579291692e")
            iid = _guid("a95664d2-9614-4f35-a746-de8db63617e6")
            if ole.CoCreateInstance(cls, None, 1, iid, c.byref(enum)) < 0:
                raise OSError("MMDevice unavailable")
            yield ole, enum
    finally:
        ole.CoUninitialize()


def _endpoint_container(ole, endpoint):
    with _com() as store:
        if _call(endpoint, 4, c.c_uint32(0), c.pointer(store)) < 0:
            return None
        value = (c.c_uint64 * 3)()
        try:
            if _call(store, 5, c.cast(_container, c.c_void_p), c.cast(value, c.c_void_p)) < 0:
                return None
            address = c.c_void_p.from_buffer(value, 8).value
            if value[0] & 0xFFFF == 72 and address:  # VT_CLSID
                return c.string_at(address, 16)
        finally:
            ole.PropVariantClear(c.byref(value))


def _render_container():
    with _enumerator() as (ole, enum), _com() as endpoint:
        if _call(enum, 4, c.c_int(0), c.c_int(0), c.pointer(endpoint)) >= 0:
            return _endpoint_container(ole, endpoint)


def _activate(device, iid, out):
    return _call(device, 3, c.pointer(_guid(iid)), c.c_uint32(23), c.c_void_p(), c.pointer(out)) >= 0


def _filters(ole, enum, container):
    """Match audio endpoints only by their non-generic Windows device container."""
    if not container or container in (bytes(16), bytes(8) + b"\xff" * 8):
        return set()
    filters = set()
    with _com() as collection:
        # IMMDeviceEnumerator::EnumAudioEndpoints(eAll, ACTIVE | UNPLUGGED)
        if _call(enum, 3, c.c_int(2), c.c_uint32(9), c.pointer(collection)) < 0:
            return filters
        count = c.c_uint32()
        if _call(collection, 3, c.pointer(count)) < 0:
            return filters
        for i in range(count.value):
            with _com() as endpoint, _com() as topology, _com() as connector:
                if (_call(collection, 4, c.c_uint32(i), c.pointer(endpoint)) < 0
                        or _endpoint_container(ole, endpoint) != container
                        or not _activate(endpoint, "2a07407e-6497-4a18-9787-32f79bd0d98f", topology)
                        or _call(topology, 4, c.c_uint32(0), c.pointer(connector)) < 0):
                    continue
                path = c.c_wchar_p()
                if _call(connector, 10, c.pointer(path)) >= 0 and path:
                    try:
                        if any(k in path.value.lower() for k in (r"\\?\bthenum", r"\\?\bthhfenum")):
                            filters.add(path.value)
                    finally:
                        ole.CoTaskMemFree(path)
    return filters


def reconnect(address):
    """One-shot Windows Bluetooth audio reconnect. A successful request still needs ACL verification."""
    device = devices().get(address)
    if not device or not device.audio:
        raise OSError("not a paired audio device")
    if device.connected:
        return
    _audio_link(address, True)


def release_audio(address):
    device = devices().get(address)
    if not device or not device.audio or device.product is None:
        raise OSError("paired AirPods unavailable")
    if device.connected:
        _audio_link(address, False)


def _audio_link(address, connect):
    with _enumerator() as (ole, enum):
        issued = False
        # KSPROPSETID_BtAudio, KSPROPERTY_ONESHOT_RECONNECT, KSPROPERTY_TYPE_GET
        prop = (c.c_ubyte * 24).from_buffer_copy(
            UUID("7fa06c40-b8f6-4c7e-8556-e8c33a12e54d").bytes_le + int(not connect).to_bytes(4, "little") + b"\1\0\0\0")
        for path in _filters(ole, enum, _paired_container(address)):
            with _com() as device, _com() as control:
                if (_call(enum, 5, c.c_wchar_p(path), c.pointer(device)) >= 0
                        and _activate(device, "28f54685-06fd-11d2-b27a-00a0c9223196", control)
                        and _call(control, 3, c.pointer(prop), c.c_uint32(24), c.c_void_p(),
                                  c.c_uint32(0), c.pointer(c.c_uint32())) >= 0):
                    issued = True
        if not issued:
            raise OSError("no Bluetooth audio endpoint")


def default_output(address):
    try:
        paired = _paired_container(address)
        return bool(paired and paired not in (bytes(16), bytes(8) + b"\xff" * 8) and paired == _render_container())
    except (OSError, ValueError, AttributeError, c.ArgumentError):
        return False


def service_pid():
    for name, pipe in (("PodDeskBluetooth", "PodDeskBluetooth.Aap"), ("WPodsService", "WPods.Aap")):
        try:
            svc = psutil.win_service_get(name)
            if svc.status() == "running" and (pid := svc.pid()):
                return pid, pipe
        except (psutil.Error, OSError):
            continue
    return None


class LinkLost(ValueError):
    """The service confirmed physical loss, distinct from an AAP close."""


class Pipe:
    """One local verified message pipe. No child process or driver elevation."""

    def __init__(self, address, *, lease_pid=None):
        endpoint = service_pid()
        if not endpoint:
            raise ValueError("appledows 蓝牙服务未运行，当前仅支持查看")
        # SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION
        pid, pipe = endpoint
        self.endpoint = endpoint
        if lease_pid is not None and endpoint != (lease_pid, "PodDeskBluetooth.Aap"):
            raise OSError("service changed")
        self.handle = win.CreateFile(r"\\.\pipe" + "\\" + pipe, win.GENERIC_READ | win.GENERIC_WRITE,
                                     0, 0, win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | 0x110000, 0)
        try:
            server = c.c_uint32()
            if (not c.windll.kernel32.GetNamedPipeServerProcessId(c.c_void_p(self.handle), c.byref(server))
                    or server.value != pid or service_pid() != endpoint):
                raise ValueError("无法验证耳机服务身份")
            win.SetNamedPipeHandleState(self.handle, win.PIPE_READMODE_MESSAGE, None, None)
            self.write((b"SR" if lease_pid is not None else b"AP") + address.to_bytes(8, "little"))
        except Exception:
            self.close()
            raise

    @staticmethod
    def _finish(ov, status):
        if status == win.ERROR_IO_PENDING and win.WaitForSingleObject(ov.event, 800) != win.WAIT_OBJECT_0:
            ov.cancel()
            ov.GetOverlappedResult(True)
            raise TimeoutError
        count, err = ov.GetOverlappedResult(True)
        if err or not count:
            raise OSError("pipe disconnected")
        return count

    def read(self):
        if win.PeekNamedPipe(self.handle)[0] == 0:
            return None
        ov, status = win.ReadFile(self.handle, 4096, overlapped=True)
        self._finish(ov, status)
        return ov.getbuffer()

    def write(self, message):
        if self._finish(*win.WriteFile(self.handle, message, overlapped=True)) != len(message):
            raise OSError("short write")

    def close(self):
        if self.handle is not None:
            win.CloseHandle(self.handle)
            self.handle = None


def read_snapshot(path, started):
    """Only read the same bounded file handle whose generation we checked."""
    with path.open("rb") as f:
        stat = os.fstat(f.fileno())
        if stat.st_mtime < started or stat.st_size > 16_384:
            raise ValueError("过期或异常的 WAirPods 状态")
        data = json.loads(f.read(16_385).decode("utf-8"))
    return external(data)


def external_state():
    """A running client is an exclusive owner even if its state is unreadable."""
    official = Path(os.environ["ProgramFiles"]) / "wair-pods" / "wair-pods.exe"
    state = Path(os.environ["LOCALAPPDATA"]) / "WPods" / "state.json"
    current = psutil.Process().username().casefold()
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").casefold() not in {"wair-pods.exe", "wpods.exe"}:
            continue
        try:
            if proc.username().casefold() != current:
                continue
            if Path(proc.exe()).resolve() != official.resolve() or state.is_symlink() or state.parent.is_junction():
                return snapshot(source="external", link="unavailable", issue="检测到其他耳机客户端，未读取其数据")
            result = read_snapshot(state, proc.create_time())
            if proc.is_running():
                return result
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError, ValueError, RecursionError):
            return snapshot(source="external", link="stale", issue="WAirPods 正在运行，等待该进程的新快照")
    return None


async def _power_on(radios, stop, opening):
    """Request only the Bluetooth radio. An accepted write can precede the state change."""
    from winrt.windows.devices.radios import RadioAccessStatus, RadioKind, RadioState

    devices = [r for r in await radios.get_radios_async() if r.kind == RadioKind.BLUETOOTH]
    if stop.is_set() or any(r.state == RadioState.ON for r in devices):
        return ""
    if not devices:
        return "蓝牙不可用，未检测到蓝牙适配器"
    device = next((r for r in devices if r.state == RadioState.OFF), None)
    if device is None:
        return "蓝牙不可用，请检查飞行模式、设备开关或系统策略"
    if not opening:
        return "蓝牙不可用，请手动打开蓝牙或重新开启耳机功能"
    opening()
    access = await radios.request_access_async()
    if stop.is_set() or device.state == RadioState.ON:
        return ""
    if access != RadioAccessStatus.ALLOWED:
        return "蓝牙不可用，Windows 未允许控制蓝牙，请在系统设置中手动开启"
    if device.state != RadioState.OFF:
        return "蓝牙不可用，请检查飞行模式和蓝牙适配器"
    result = await device.set_state_async(RadioState.ON)
    if result != RadioAccessStatus.ALLOWED and device.state != RadioState.ON:
        return "蓝牙不可用，Windows 拒绝打开蓝牙，请检查权限或飞行模式"
    while not stop.is_set() and device.state != RadioState.ON:
        if device.state == RadioState.DISABLED:
            return "蓝牙不可用，请检查飞行模式和蓝牙适配器"
        await asyncio.sleep(0.1)
    return ""


def ensure_bluetooth(stop, opening):
    """Runs on the ear worker, never on the Qt or controller thread."""
    import winrt.runtime as runtime
    from winrt.windows.devices.radios import Radio

    runtime.init_apartment(runtime.MTA)
    try:
        return asyncio.run(asyncio.wait_for(_power_on(Radio, stop, opening), timeout=8))
    except TimeoutError:
        return "蓝牙不可用，等待系统打开蓝牙超时，请手动开启"
    finally:
        runtime.uninit_apartment()


class Watcher:
    """Direct passive Windows watcher, independent of NekoDrop plugin radio_yield."""

    def __init__(self, submit):
        import winrt.runtime as runtime
        from winrt.windows.devices.bluetooth.advertisement import (
            BluetoothLEAdvertisementWatcher, BluetoothLEScanningMode,
        )
        self._runtime = runtime
        runtime.init_apartment(runtime.MTA)
        self.watcher = None
        self._registration = None

        def receive(_sender, event):
            try:
                for md in event.advertisement.manufacturer_data:
                    if md.company_id == 76 and md.data.length == 27:
                        submit(event.bluetooth_address, int(event.bluetooth_address_type) == 1, bytes(md.data))
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
                return

        try:
            self.watcher = BluetoothLEAdvertisementWatcher()
            self.watcher.scanning_mode = BluetoothLEScanningMode.PASSIVE
            self._registration = self.watcher.add_received(receive)
            self.watcher.start()
        except Exception:
            self.close()
            raise

    def active(self):
        return int(self.watcher.status) == 1

    def close(self):
        try:
            if self.watcher is not None:
                if self._registration is not None:
                    self.watcher.remove_received(self._registration)
                self.watcher.stop()
        except (RuntimeError, OSError):
            pass
        finally:
            self.watcher = None
            self._runtime.uninit_apartment()
