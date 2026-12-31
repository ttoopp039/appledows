"""Windows render endpoints. Keep COM handles and device identifiers in the worker."""
import ctypes as c
import queue
import threading
import time
from uuid import uuid4

from .ear.windows import _activate, _call, _com, _enumerator, _guid


def empty():
    return dict(outputs=[], current=None, volume=None, muted=None, issue="")


def check(hr):
    if hr < 0:
        raise OSError("Core Audio unavailable")


def endpoint_id(ole, device):
    value = c.c_void_p()
    check(_call(device, 5, c.pointer(value)))
    try:
        return c.wstring_at(value)
    finally:
        ole.CoTaskMemFree(value)


def friendly_name(ole, device):
    key = bytes(_guid("a45c254e-df1c-4efd-8020-67d146a850e0")) + b"\x0e\0\0\0"
    with _com() as store:
        check(_call(device, 4, c.c_uint32(0), c.pointer(store)))
        value = (c.c_uint64 * 3)()
        try:
            check(_call(store, 5, c.c_char_p(key), c.cast(value, c.c_void_p)))
            ptr = c.c_void_p.from_buffer(value, 8).value
            if value[0] & 0xffff == 31 and ptr:
                return c.wstring_at(ptr)[:160]
            return "未命名输出"
        finally:
            ole.PropVariantClear(c.byref(value))


def set_default(ole, identifier):
    # IPolicyConfig is optional. If unavailable, expose Windows Sound settings.
    cls = _guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")
    iid = _guid("f8679f50-850a-41cf-9c72-430f290290c8")
    with _com() as policy:
        check(ole.CoCreateInstance(cls, None, 1, iid, c.byref(policy)))
        for role in (0, 1):  # console and multimedia, preserve communications
            check(_call(policy, 13, c.c_wchar_p(identifier), c.c_int(role)))


def read_audio(action, key, value, keys):
    with _enumerator() as (ole, enum), _com() as collection, _com() as default:
        check(_call(enum, 3, c.c_int(0), c.c_uint(1), c.pointer(collection)))
        count = c.c_uint()
        check(_call(collection, 3, c.pointer(count)))
        active = {}
        for i in range(count.value):
            with _com() as device:
                check(_call(collection, 4, c.c_uint(i), c.pointer(device)))
                active[endpoint_id(ole, device)] = friendly_name(ole, device)
        for old in keys.keys() - active.keys():
            del keys[old]
        outputs = [dict(key=keys.setdefault(identifier, uuid4().hex), name=name)
                   for identifier, name in active.items()]
        if action == "output":
            identifier = next((i for i in active if keys[i] == key), None)
            if not identifier:
                raise OSError
            set_default(ole, identifier)
        check(_call(enum, 4, c.c_int(0), c.c_int(0), c.pointer(default)))
        current = keys.get(endpoint_id(ole, default))
        if not current or action != "read" and current != key:
            raise OSError
        with _com() as volume:
            if not _activate(default, "5cdf2c82-841e-4546-9722-0cf74078229a", volume):
                raise OSError
            if action == "volume":
                check(_call(volume, 7, c.c_float(value / 100), c.c_void_p()))
            level, muted = c.c_float(), c.c_int()
            check(_call(volume, 9, c.pointer(level)))
            check(_call(volume, 15, c.pointer(muted)))
            return dict(outputs=outputs, current=current, volume=round(level.value * 100),
                        muted=bool(muted.value), issue="")


class Session:
    def __init__(self, demo, emit):
        self.emit = emit
        self.demo = demo
        self.pending = queue.SimpleQueue()
        self.stopped = threading.Event()
        if demo:
            self.sample = dict(outputs=[dict(key="a", name="演示耳机"), dict(key="b", name="扬声器")],
                               current="a", volume=44, muted=False, issue="")
        else:
            threading.Thread(target=self.run, daemon=True, name="appledows audio").start()

    def submit(self, cmd):
        action, key, value = cmd["action"], cmd.get("key"), cmd.get("value")
        if action not in ("read", "volume", "output"):
            raise ValueError("不支持的音频操作")
        if action == "volume" and (type(value) is not int or not 0 <= value <= 100):
            raise ValueError("音量超出范围")
        if self.demo:
            if action == "output":
                self.sample["current"] = key
            elif action == "volume":
                self.sample["volume"] = value
            self.emit(dict(self.sample))
        else:
            self.pending.put((action, key, value))

    def run(self):
        keys = {}
        while (request := self.pending.get()) is not None and not self.stopped.is_set():
            try:
                result = read_audio(*request, keys)
            except Exception:
                result = empty()
                result["issue"] = "Windows 未确认音频操作，请检查系统声音设置"
            self.emit(result)

    def close(self):
        self.stopped.set()
        self.pending.put(None)


def _endpoints(enum, flow):
    with _com() as group:
        check(_call(enum, 3, c.c_int(flow), c.c_uint(1), c.pointer(group)))
        size = c.c_uint()
        check(_call(group, 3, c.pointer(size)))
        for index in range(size.value):
            with _com() as device:
                check(_call(group, 4, c.c_uint(index), c.pointer(device)))
                yield device


def _sessions(device, capture=False):
    """Active non-system clients. None means explicitly muted, False a quiet sample."""
    with _com() as manager, _com() as sessions:
        if not _activate(device, "77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f", manager):
            raise OSError
        check(_call(manager, 5, c.pointer(sessions)))
        count = c.c_int()
        check(_call(sessions, 3, c.pointer(count)))
        for index in range(count.value):
            with _com() as session, _com() as control, _com() as meter, _com() as volume:
                check(_call(sessions, 4, c.c_int(index), c.pointer(session)))
                state = c.c_int()
                check(_call(session, 3, c.pointer(state)))
                if state.value != 1:
                    continue
                if capture:
                    yield True
                    continue
                def query(iid, out):
                    check(_call(session, 0, c.pointer(_guid(iid)), c.pointer(out)))
                query("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d", control)
                system = _call(control, 15)
                check(system)
                if system == 0:
                    continue
                query("87ce5498-68d6-44e5-9215-6da47ef883d8", volume)
                muted = c.c_int()
                check(_call(volume, 6, c.pointer(muted)))
                level = c.c_float()
                check(_call(volume, 4, c.pointer(level)))
                if muted.value or level.value == 0:
                    yield None
                    continue
                query("c02216f6-8c67-4b5b-9d00-d008e73e0064", meter)
                peak = c.c_float()
                check(_call(meter, 3, c.pointer(peak)))
                yield peak.value >= .002


def _endpoint_muted(device):
    """IAudioEndpointVolume can be muted while the app meter still moves."""
    with _com() as volume:
        if not _activate(device, "5cdf2c82-841e-4546-9722-0cf74078229a", volume):
            return False
        level, muted = c.c_float(), c.c_int()
        if _call(volume, 9, c.pointer(level)) < 0 or _call(volume, 15, c.pointer(muted)) < 0:
            return False
        return bool(muted.value) or level.value == 0


def _stereo(ole, device):
    # IAudioClient::GetMixFormat. Never choose a mono hands-free fallback.
    with _com() as client:
        if not _activate(device, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", client):
            return False
        fmt = c.c_void_p()
        check(_call(client, 8, c.pointer(fmt)))
        try:
            return c.c_uint16.from_address(fmt.value + 2).value == 2
        finally:
            ole.CoTaskMemFree(fmt)


def _defaults(ole, enum):
    ids = []
    for role in (0, 1):
        with _com() as current:
            check(_call(enum, 4, c.c_int(0), c.c_int(role), c.pointer(current)))
            ids.append(endpoint_id(ole, current))
    return tuple(ids)


def route_audio(container, select_from=None):
    """Return only worker-local identifiers. An explicit claim may change unchanged defaults."""
    from .ear.windows import _endpoint_container
    if not container or container in (bytes(16), bytes(8) + b"\xff" * 8):
        raise OSError
    with _enumerator() as (ole, enum):
        before = _defaults(ole, enum)
        capture = any(on for device in _endpoints(enum, 1) for on in _sessions(device, True))
        stereo = []
        active = busy = unmuted = endpoint_muted = False
        for device in _endpoints(enum, 0):
            target = _endpoint_container(ole, device) == container
            identifier = endpoint_id(ole, device)
            if target and _stereo(ole, device):
                stereo.append(identifier)
                if before == (identifier, identifier):
                    endpoint_muted = _endpoint_muted(device)
            if target or identifier in before:
                for audible in _sessions(device):
                    busy = True
                    unmuted |= audible is not None
                    active |= audible is True
        output = stereo[0] if len(stereo) == 1 else None
        if select_from is not None and before != (output, output):
            if not output or capture or before != select_from or _defaults(ole, enum) != before:
                raise OSError
            try:
                set_default(ole, output)
                if _defaults(ole, enum) != (output, output):
                    raise OSError
            except OSError:
                # Undo partial policy writes only for roles that still point at our selection.
                with _com() as policy:
                    check(ole.CoCreateInstance(_guid("870af99c-171d-4f9e-af0d-e63df40c2bc9"),
                                               None, 1, _guid("f8679f50-850a-41cf-9c72-430f290290c8"),
                                               c.byref(policy)))
                    for role, current in enumerate(_defaults(ole, enum)):
                        if current == output:
                            _call(policy, 13, c.c_wchar_p(before[role]), c.c_int(role))
                raise
        defaults = _defaults(ole, enum)
        matched = defaults == (output, output)
        muted = matched and (endpoint_muted or (busy and not unmuted))
        return active and not muted, busy, capture, matched, defaults, muted


def reset_a2dp_stream(container, hold_seconds=0.0):
    """Briefly hold a silent WASAPI exclusive client on the AirPods stereo endpoint.

    Forces audiodg.exe to tear down stuck shared render pins so BthA2dp.sys sends
    AVDTP SUSPEND immediately after pause or AVDTP START immediately after claim,
    without changing the Windows default output or leaking audio to speakers.
    """
    from .ear.windows import _endpoint_container
    if not container or container in (bytes(16), bytes(8) + b"\xff" * 8):
        return False

    class WaveFormatEx(c.Structure):
        _fields_ = [
            ("wFormatTag", c.c_uint16),
            ("nChannels", c.c_uint16),
            ("nSamplesPerSec", c.c_uint32),
            ("nAvgBytesPerSec", c.c_uint32),
            ("nBlockAlign", c.c_uint16),
            ("wBitsPerSample", c.c_uint16),
            ("cbSize", c.c_uint16),
        ]

    wfx = WaveFormatEx(1, 2, 48000, 192000, 4, 16, 0)
    try:
        with _enumerator() as (ole, enum):
            for device in _endpoints(enum, 0):
                if _endpoint_container(ole, device) != container or not _stereo(ole, device):
                    continue
                with _com() as client:
                    if not _activate(device, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", client):
                        return False
                    default_period, min_period = c.c_int64(), c.c_int64()
                    hr_p = _call(client, 9, c.pointer(default_period), c.pointer(min_period))
                    dur = default_period.value if hr_p >= 0 and default_period.value > 0 else 100000
                    hr = _call(
                        client,
                        3,
                        c.c_int(1),  # AUDCLNT_SHAREMODE_EXCLUSIVE
                        c.c_uint32(0),
                        c.c_int64(dur),
                        c.c_int64(0),
                        c.cast(c.byref(wfx), c.c_void_p),
                        c.c_void_p(0),
                    )
                    if (hr & 0xFFFFFFFF) == 0x88890019:  # AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED
                        frames = c.c_uint32()
                        if _call(client, 4, c.pointer(frames)) < 0 or frames.value == 0:
                            return False
                        aligned = int(10_000_000 * frames.value / 48000 + 0.5)
                        with _com() as retry_client:
                            if not _activate(device, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", retry_client):
                                return False
                            hr2 = _call(
                                retry_client,
                                3,
                                c.c_int(1),
                                c.c_uint32(0),
                                c.c_int64(aligned),
                                c.c_int64(0),
                                c.cast(c.byref(wfx), c.c_void_p),
                                c.c_void_p(0),
                            )
                            if hr2 < 0:
                                return False
                            if hold_seconds > 0:
                                time.sleep(hold_seconds)
                            return True
                    if hr < 0:
                        return False
                    if hold_seconds > 0:
                        time.sleep(hold_seconds)
                    return True
    except OSError:
        return False
    return False
