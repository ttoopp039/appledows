"""Device-independent decoders. All addresses and wire bytes stay inside this package."""
from __future__ import annotations

import uuid

from .._backend import AapSession, Broadcasts, HEADER, MODE, PRODUCT

HANDSHAKE = bytes.fromhex("00 00 04 00 01 00 02 00") + bytes(8)
FEATURES = HEADER + bytes.fromhex("4d 00 ff") + bytes(7)
SUBSCRIBE = HEADER + bytes.fromhex("0f 00 ff ff ff ff")


def token() -> str:
    return uuid.uuid4().hex


def label(value, fallback="AirPods"):
    if not isinstance(value, str):
        return fallback
    return "".join(c for c in value[:80] if c.isprintable() and c not in "<>").strip() or fallback


def cell(part, pct, charging):
    if type(pct) is not int or not 0 <= pct <= 100:
        pct = None
    return dict(part=part, pct=pct, charging=charging if pct is not None and type(charging) is bool else None,
                stale=False)


def snapshot(**fields):
    view = dict(source="none", link="disconnected", epoch="", name="", model="", cells=[],
                in_ear=[None, None], reported=None, shown=None, allowed=[], pending=None,
                case_event="", issue="", devices=[])
    view.update(fields)
    return view


def external(data):
    """External v1 has no trusted session ID, capability list or device acknowledgment."""
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("WAirPods 状态版本不兼容")
    if data.get("connected") is False:
        return snapshot(source="external", issue="WAirPods 未连接耳机")
    if data.get("connected") is not True:
        raise ValueError("WAirPods 状态不完整")
    battery, charging, ears = [data.get(key, {}) for key in ("battery", "charging", "inEar")]
    if not all(isinstance(field, dict) for field in (battery, charging, ears)):
        raise ValueError("WAirPods 状态格式错误")
    name = label(data.get("name"))
    model = label(data.get("model"))
    parts = ["headphone"] if battery.get("headphone") is not None or "Max" in model else ["left", "right", "case"]
    mode = data.get("listeningMode")
    if mode == "noiseCancellation":
        mode = "anc"
    return snapshot(source="external", name=name, model=model, link="linked",
                    shown=mode if mode in MODE.values() else None,
                    cells=[cell(part, battery.get(part), charging.get(part)) for part in parts],
                    in_ear=[ears.get(p) if type(ears.get(p)) is bool else None for p in ("left", "right")],
                    issue="来自 WAirPods，只读显示，模式未经设备独立确认")


class Nearby(Broadcasts):
    """Untrusted observations remain separate from paired AAP devices."""

    def view(self, now, selected=None):
        return snapshot(**self.state(now, selected))


class Session(AapSession):
    """Keep label sanitization and snapshot defaults shared with external sources."""

    def __new__(cls, pid, name, now):
        return super().__new__(cls, pid, label(name), token(), now)

    def view(self, now):
        return snapshot(**self.state(now))
