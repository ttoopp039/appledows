"""Device-independent decoders. All addresses and wire bytes stay inside this package."""
from __future__ import annotations

import uuid

MODE = {1: "off", 2: "anc", 3: "transparency", 4: "adaptive"}
PRODUCT = {
    0x2002: "AirPods 1", 0x200F: "AirPods 2", 0x2013: "AirPods 3",
    0x2019: "AirPods 4", 0x201B: "AirPods 4 ANC", 0x2030: "AirPods 5",
    0x2036: "AirPods 5", 0x200E: "AirPods Pro", 0x2014: "AirPods Pro 2",
    0x2024: "AirPods Pro 2", 0x2027: "AirPods Pro 3",
    0x200A: "AirPods Max", 0x201F: "AirPods Max",
}
ADAPTIVE = {0x201B, 0x2030, 0x2036, 0x2014, 0x2024, 0x2027}
PART = {1: "headphone", 2: "right", 4: "left", 8: "case"}
HEADER = bytes.fromhex("04 00 04 00")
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


class Nearby:
    """Address-scoped short-lived observations, never matched by model, RSSI or name."""

    def __init__(self):
        self._seen = {}
        self._keys = {}

    def _expire(self, now):
        self._seen = {k: v for k, v in self._seen.items() if now - v[0] < 45}
        self._keys = {k: v for k, v in self._keys.items() if k in self._seen}

    def observe(self, address, random_address, payload, now):
        if (not random_address or address >> 46 != 1 or len(payload) != 27
                or payload[:3] != bytes.fromhex("07 19 01")):
            return
        pid = int.from_bytes(payload[3:5], "little")
        if pid not in PRODUCT:
            return
        self._expire(now)
        key = address, pid
        if key not in self._seen and len(self._seen) >= 32:
            return
        if key not in self._keys:
            self._keys[key] = token()
        _, opened, event, until, _ = self._seen.get(key, (0, False, "", 0, None))
        status, buds, case, lid = payload[5:9]
        slots = [(buds & 15, 0x10), (buds >> 4, 0x20), (case & 15, 0x40)]
        parts = ["left", "right", "case"]
        if "Max" in PRODUCT[pid]:
            parts = ["headphone"]
        else:
            if not status & 0x20:
                parts[0], parts[1] = parts[1], parts[0]
            if status & 0x54:  # Lid is unreliable with both buds removed.
                if not lid & 8 and not opened:
                    event, until = token(), now + 12
                opened = not bool(lid & 8)
                if not opened:
                    event = ""
        cells = {p: cell(p, n * 10, bool(case & flag)) for p, (n, flag) in zip(parts, slots)}
        self._seen[key] = (now, opened, event, until, [cells[p] for p in ("left", "right", "case", "headphone") if p in cells])

    def devices(self, now):
        self._expire(now)
        return [dict(key=key, name=PRODUCT[k[1]], stale=now - self._seen[k][0] >= 15,
                     kind="broadcast") for k, key in self._keys.items()]

    def view(self, now, selected=None):
        self._expire(now)
        seen_items = self._seen if not selected else {
            k: v for k, v in self._seen.items() if self._keys[k] == selected}
        if not seen_items:
            return snapshot()
        if len(seen_items) > 1:
            return snapshot(source="ble", link="nearby", name="附近有多副耳机",
                            issue="无法确定归属，已隐藏广播电量。请连接指定耳机。")
        (_, pid), (seen, _, event, until, cells) = next(iter(seen_items.items()))
        stale = now - seen >= 15
        return snapshot(source="ble", name=PRODUCT[pid], model=PRODUCT[pid],
                        link="stale" if stale else "nearby",
                        cells=[dict(c, stale=stale) for c in cells],
                        case_event=event if now < until else "",
                        issue="广播暂未更新，连接状态未知" if stale else "附近广播，归属未验证，电量约为 10% 一档")


class Session:
    """Single-threaded AAP protocol state. Writes never directly change reported mode."""

    def __init__(self, pid, name, now):
        self.epoch = token()
        self.name = label(name)
        self.pid = pid
        self.model = PRODUCT.get(pid, "AirPods")
        self.cells = {}
        self.primary = None
        self.role_seen = False
        self.ears = [None, None]
        self.settings = {}
        self.reported = self.pending = None
        self.deadline = self.first_report = None
        self.serial = self.sent_at_serial = 0
        self.start = now
        self.issue = ""

    def tick(self, now):
        if self.pending and now >= self.deadline:
            self.pending = None
            self.issue = "未收到耳机回报，请核对当前模式"
        if self.first_report is None and now - self.start >= 60:
            raise ValueError("等待初始设置超时，请重新连接")

    def receive(self, packet, now):
        self.tick(now)
        if len(packet) < 7 or packet[:4] != HEADER:
            return
        op = int.from_bytes(packet[4:6], "little")
        body = packet[6:]
        self.serial += 1
        if op == 4 and 1 <= body[0] <= 4 and len(body) >= 1 + 5 * body[0]:
            first = None
            for i in range(1, 1 + body[0] * 5, 5):
                part_id, _, level, state, _ = body[i:i + 5]
                if part_id not in PART:
                    continue
                if first is None and part_id in (2, 4):
                    first = part_id
                part = PART[part_id]
                charging = {1: True, 5: True, 2: False}.get(state)
                self.cells[part] = cell(part, None if state == 4 else level, charging)
            if first is not None and not self.role_seen:
                self.primary = first
        elif op == 8 and body[0] in (1, 2):
            self.primary, self.role_seen = (4 if body[0] == 1 else 2), True
        elif op == 6 and len(body) >= 2:
            for i in (0, 1):
                if body[i] != 4:
                    self.ears[i] = {0: True, 1: False, 2: False, 3: False}.get(body[i])
        elif op == 9 and len(body) >= 2:
            key, value = body[:2]
            if key == 13 and value not in MODE:
                return
            if self.first_report is None:
                self.first_report = now
            if key in (0x0A, 0x1B, 0x34) and value in (1, 2):
                self.settings[key] = value
            if key == 13:
                self.reported = MODE[value]
                if self.pending == self.reported and self.serial > self.sent_at_serial:
                    self.pending, self.issue = None, ""

    def allowed(self, now):
        if self.first_report is None or now - self.first_report < 1 or self.reported is None:
            return []
        head = "headphone" in self.cells or "Max" in self.model
        if not head and (self.primary is None or not any(self.ears)):
            return []
        choices = ["transparency"]
        if head or all(self.ears) or self.settings.get(0x1B) == 1:
            choices.append("anc")
            if self.pid in ADAPTIVE or self.reported == "adaptive":
                choices.append("adaptive")
        if self.settings.get(0x34) == 1 or (
            self.pid in {0x200E, 0x200A, 0x201F, 0x201B, 0x2030, 0x2036} and self.settings.get(0x34) != 2
        ):
            choices.append("off")
        return choices

    def request(self, epoch, mode, write, now):
        self.tick(now)
        if epoch != self.epoch:
            raise ValueError("耳机会话已变化，请重新选择")
        if self.pending:
            raise ValueError("请等待上一次模式切换的回报")
        if mode not in self.allowed(now):
            raise ValueError("当前佩戴状态或设备能力不支持该模式")
        code = next(k for k, v in MODE.items() if v == mode)
        write(HEADER + bytes([9, 0, 13, code, 0, 0, 0]))
        self.sent_at_serial = self.serial
        self.pending, self.deadline, self.issue = mode, now + 5, ""

    def view(self, now):
        self.tick(now)
        ready = self.first_report is not None and now - self.first_report >= 1
        allowed = self.allowed(now)
        issue = self.issue
        if ready and not allowed and not issue:
            issue = "尚无听音模式报告" if self.reported is None else "请佩戴耳机后切换听音模式"
        ears = list(self.ears) if self.primary == 4 else self.ears[::-1] if self.primary == 2 else [None, None]
        parts = ["headphone"] if "headphone" in self.cells or "Max" in self.model else ["left", "right", "case"]
        return snapshot(source="aap", link="ready" if ready else "syncing", epoch=self.epoch,
                        name=self.name, model=self.model, in_ear=ears,
                        ear_detection={1: True, 2: False}.get(self.settings.get(0x0A)),
                        cells=[dict(self.cells.get(p, cell(p, None, None))) for p in parts],
                        reported=self.reported, shown=self.reported, pending=self.pending,
                        allowed=allowed if not self.pending else [], issue=issue)
