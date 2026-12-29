"""Windows render endpoints. Keep COM handles and device identifiers in the worker."""
import ctypes as c
import queue
import threading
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
