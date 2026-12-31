"""Non-blocking appledows ear interface. A single worker owns every session transition."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import Future
from queue import Empty, Full, Queue
import threading
import time

from . import windows
from .routing import Routing
from .protocol import HANDSHAKE, FEATURES, SUBSCRIBE, MODE, PRODUCT, Nearby, Session, snapshot, token


def _background(fn, *args):
    # Classic discovery and KS reconnect can block for seconds. Keep pumping AAP.
    result = Future()
    def run():
        try:
            result.set_result(fn(*args))
        except Exception as exc:
            result.set_exception(exc)
    threading.Thread(target=run, daemon=True, name="appledows-Bluetooth").start()
    return result


class Channel:
    def __init__(self, pipe, product, name, now):
        self.pipe = pipe
        self.session = Session(product, name, now)
        self.sequence = 0
        self.phase = "open"
        self.deadline = now + 15

    def pump(self, now):
        """Drain before every command, so queued mode reports cannot acknowledge a new write."""
        if self.phase == "settling" and now >= self.deadline:
            self.pipe.write(FEATURES)
            self.pipe.write(SUBSCRIBE)
            self.phase = "active"
            self.session.start = now
        if self.phase != "active" and now >= self.deadline:
            raise ValueError("打开耳机通道超时，请检查蓝牙连接")
        for _ in range(64):
            msg = self.pipe.read()
            if msg is None:
                return True
            self.sequence += 1
            if bytes(msg) == bytes([1, 0x8f, 4, 0, 0]):  # ENDED / ERROR_DEVICE_NOT_CONNECTED
                raise windows.LinkLost("Windows 蓝牙连接已断开")
            if not msg or msg[0] == 1:
                raise ValueError("耳机通道已关闭，请重新连接")
            if self.phase == "open":
                if msg[0] != 2 or len(msg) != 5:
                    raise ValueError("耳机服务协议不兼容")
                error = int.from_bytes(msg[1:], "little")
                if error:
                    raise ValueError({170: "耳机通道被占用，请先退出其他控制端",
                                      1167: "Windows 蓝牙连接已断开",
                                      1225: "耳机拒绝建立控制通道",
                                      121: "耳机控制连接超时"}.get(error, "无法打开耳机控制通道"))
                self.pipe.write(HANDSHAKE)
                self.phase, self.deadline = "handshake", now + 10
            elif msg[0] in (3, 0xf4, 0xf6, 0xf7):
                self.session.service_event(bytes(msg))
            elif msg[0] == 0 and len(msg) > 1:
                if self.phase == "handshake":
                    self.phase, self.deadline = "settling", now + 0.1
                # Some firmware reports settings immediately after the handshake.
                # Keep these frames even during the 100 ms subscription delay.
                self.session.receive(msg[1:], now)
        return False

    def request(self, epoch, mode, now):
        if not self.pump(now) or self.phase != "active":
            raise ValueError("耳机正在同步，请稍后再试")
        # Inserting the second bud can change the mode while a click is queued.
        # A redundant write often has no reply. Publish the observed state instead.
        if epoch == self.session.epoch and mode == self.session.reported and not self.session.pending:
            return
        self.session.request(epoch, mode, self.pipe.write, now)


class Ear:
    def __init__(self, emit):
        self.emit = emit
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._work, name="appledows-ear", daemon=True)
        self._routing = Routing()
        self._commands = Queue(maxsize=16)
        self._observations = Queue(maxsize=128)
        self._nearby = Nearby()
        self._pairs = {}
        self._selected = None
        self._pinned = False
        self._auto_target = None
        self._auto_attempts = 0
        self._retry_at = 0
        self._standby = False
        self._preview = None
        self._inquiry = self._connecting = None
        self._found = {}
        self._found_until = 0
        self._inventory_issue = self._search_issue = ""
        self._external = None
        self._service = None
        self._channel = self._address = None
        self._warning = ""
        self._previous = self._status = None
        self._ble = None
        self._ble_ready = False
        self._ble_deadline = 0
        self._next_scan = 0
        self._attempts = 0
        self._power_attempted = False
        self._scan_issue = ""
        self._output_at = 0
        self._output_matches = False
        self._output_input = None

    def start(self, *, standby=False):
        self._standby = standby
        # An automatic start must never power Bluetooth back on.
        self._power_attempted = standby
        self._thread.start()

    def _wait_for_airpods(self):
        # Only enumerate already paired devices. No inquiry, BLE or reconnect.
        while not self._stop.is_set():
            try:
                if any(self._eligible(d) for d in windows.devices().values()):
                    return
            except OSError:
                pass
            self._stop.wait(1.5)

    @staticmethod
    def _eligible(device):
        return device.audio and device.connected and device.product in PRODUCT

    def _enqueue(self, *args):
        if self._stop.is_set() or not self._thread.is_alive():
            raise ValueError("耳机模块已停止")
        try:
            self._commands.put_nowait(args)
        except Full:
            raise ValueError("耳机模块繁忙，请稍后重试") from None

    def search(self):
        self._enqueue("search")

    def select(self, device: str):
        self._enqueue("select", device)

    def attach(self, device: str):
        self._enqueue("attach", device)

    def smart(self, device, epoch, action, settings):
        self._enqueue("smart", device, epoch, action, settings)

    def set_mode(self, epoch: str, mode: str):
        if mode not in MODE.values():
            raise ValueError("未知听音模式")
        self._enqueue("mode", epoch, mode)

    def close(self):
        self._stop.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(1.5)

    def _advert(self, address, random_address, payload):
        try:
            self._observations.put_nowait((address, random_address, payload, time.monotonic()))
        except Full:
            pass  # Packet loss is not a disconnect.

    def _opening(self):
        self._power_attempted = True
        self._status = "正在打开系统蓝牙…"
        self.emit(dict(event="status", detail=self._status))

    def _watch(self, now):
        if now < self._next_scan:
            return
        try:
            if self._ble:
                if self._ble.active():
                    self._ble_ready = True
                    self._scan_issue = ""
                    self._attempts = 0
                    self._next_scan = now + 2
                    return
                if not self._ble_ready and now < self._ble_deadline:
                    return
                self._ble.close()
                self._ble = None
                if not self._ble_ready:
                    self._scan_failed(now)
                    return
                self._ble_ready = False
            # A failed request must not keep prompting or fighting the system.
            # Later probes can still recover when Bluetooth is enabled manually.
            request = None if self._power_attempted else self._opening
            issue = windows.ensure_bluetooth(self._stop, request)
            if self._stop.is_set():
                return
            if issue:
                if request or not self._scan_issue:
                    self._scan_issue = issue
                self._next_scan = time.monotonic() + 5
                return
            if not self._attempts:
                self._scan_issue = ""
            self._ble = windows.Watcher(self._advert)
            # WinRT start() may return while the watcher is still CREATED.
            # Poll this same instance on subsequent ticks until STARTED.
            self._next_scan = 0
            self._ble_deadline = time.monotonic() + 2
        except (OSError, ImportError, RuntimeError, AttributeError, ValueError):
            if self._ble:
                self._ble.close()
            self._ble = None
            self._ble_ready = False
            self._scan_failed(time.monotonic())

    def _scan_failed(self, now):
        self._attempts = min(4, self._attempts + 1)
        if self._attempts == 4:
            self._scan_issue = "蓝牙扫描不可用，请检查 Windows 蓝牙及应用权限"
        self._next_scan = now + (10 if self._attempts == 4 else 0.5 * 2 ** (self._attempts - 1))

    def _disconnect(self, warning=""):
        if self._channel:
            if self._routing.waiting != "disconnect" and not self._routing.verify_at and not self._routing.wake:
                self._routing.reset()
            try:
                self._channel.pipe.close()
            except OSError:
                pass
        self._address = self._channel = None
        self._warning = warning

    def _refresh(self):
        self._service = windows.service_pid()
        self._external = windows.external_state()
        try:
            devices = windows.devices()
        except OSError:
            if self._routing.address is not None:
                self._routing.close("inventory_failed")
            self._inventory_issue = "无法刷新已配对设备，请检查系统蓝牙"
            if self._channel:
                self._disconnect("暂时无法验证耳机连接")
            return
        self._inventory_issue = ""
        self._pairs = {addr: (self._pairs[addr][0] if addr in self._pairs else token(), device)
                       for addr, device in devices.items()}
        for addr in devices:
            self._found.pop(addr, None)
        if self._routing.address is not None:
            if self._service != self._routing.endpoint or self._external is not None:
                self._routing.close("service_changed")
            elif self._routing.address not in devices or devices[self._routing.address].product not in PRODUCT:
                self._routing.close("device_changed")
        if self._selected not in self._pairs:
            self._pinned = False
            self._selected = None
            self._connecting = None
        if self._channel:
            if self._address in devices and not devices[self._address].connected:
                self._routing.link_lost(self._channel, time.monotonic())
            if (not self._service or self._address not in devices or not devices[self._address].connected
                    or devices[self._address].product is None):
                self._disconnect("耳机服务或蓝牙链路已断开")
            elif self._external is not None:
                self._disconnect("检测到其他耳机控制端，已释放当前会话")

    def _select(self, key, connect=False, *, required_lease=None):
        if self._connecting:
            raise ValueError("正在连接，请稍候")
        self._refresh()
        if required_lease is not None and (self._stop.is_set() or self._routing.lease is not required_lease
                or not self._routing.leased or self._routing.address != self._selected
                or self._pairs[self._selected][0] != key):
            raise ValueError("双连接准备已取消，设备或服务已变化")
        if self._inventory_issue:
            raise ValueError(self._inventory_issue)
        if self._external is not None:
            raise ValueError("请先退出其他耳机控制端")
        if not connect and any(d["key"] == key for d in self._nearby.devices(time.monotonic())):
            self._disconnect()
            self._pinned = False
            self._routing.close()
            self._selected, self._preview = None, key
            return
        for address, (handle, device) in self._pairs.items():
            if key != handle or not device.audio:
                continue
            if address != self._routing.address:
                self._routing.close()
            if self._channel and address != self._address:
                self._disconnect()
            self._pinned = True
            self._selected, self._preview = address, None
            if connect and not self._channel:
                if device.connected:
                    self._open_control(address, device)
                else:
                    self._connecting = (_background(windows.reconnect, address), time.monotonic() + 16)
            return
        raise ValueError("耳机选择已过期，请重新选择")

    def _open_control(self, address, device):
        if device.product is None or not self._service or self._external is not None:
            return
        self._channel = Channel(windows.Pipe(address), device.product, device.name, time.monotonic())
        self._address = address

    def _follow(self, now):
        if self._inventory_issue or self._connecting or self._preview or self._stop.is_set():
            return
        if self._channel:
            if self._channel.session.first_report is not None:
                self._auto_attempts = 0
            return
        candidates = {a: d for a, (_, d) in self._pairs.items() if self._eligible(d)}
        address = self._selected if self._pinned else None
        if not self._pinned:
            if len(candidates) == 1:
                address = next(iter(candidates))
            elif candidates:
                outputs = [a for a in candidates if windows.default_output(a)]
                if len(outputs) == 1:
                    address = outputs[0]
            self._selected = address
        target = ((address, self._service) if address in candidates and self._service
                  and self._external is None else None)
        if target != self._auto_target:
            self._auto_target = target
            self._auto_attempts = self._retry_at = 0
        if not target or now < self._retry_at or self._auto_attempts >= 4:
            return
        # Give the Windows link and the AAP endpoint time to settle independently.
        self._retry_at = now + (2, 5, 10, 30)[self._auto_attempts]
        self._auto_attempts += 1
        self._warning = ""
        self._open_control(address, candidates[address])

    def _poll(self, now):
        if self._inquiry and self._inquiry.done():
            try:
                self._found = {addr: (token(), d) for addr, d in self._inquiry.result().items()
                               if addr not in self._pairs}
                self._found_until = now + 45
            except OSError:
                self._search_issue = "搜索失败，请检查系统蓝牙后重试"
            self._inquiry = None
        if now >= self._found_until:
            self._found.clear()
        if self._connecting:
            task, deadline = self._connecting
            _, device = self._pairs[self._selected]
            if now >= deadline:
                self._connecting = None
                self._warning = "连接超时，请检查耳机是否已连接到其他设备，或在系统蓝牙中连接"
            elif not self._inventory_issue and device.connected:
                self._connecting = None
                self._open_control(self._selected, device)
            elif task.done() and task.exception():
                self._connecting = None
                self._warning = "无法连接这副耳机，请在系统蓝牙中连接后重试"

    def _list(self, now):
        rows = [dict(key=key, kind="paired", name=d.name, audio=d.audio, connected=d.connected,
                     model=PRODUCT.get(d.product, ""), selected=addr == self._selected,
                     control=d.product is not None and bool(self._service), active=addr == self._address)
                for addr, (key, d) in self._pairs.items()]
        rows.sort(key=lambda d: (not d["audio"], not d["connected"], not d["model"], d["name"]))
        nearby = self._nearby.devices(now)
        for d in nearby:
            d["selected"] = d["key"] == self._preview
        if not any(d["selected"] for d in nearby):
            self._preview = None
        nearby.extend(dict(key=k, name=d.name, audio=d.audio, kind="found")
                      for k, d in self._found.values())
        for group in (rows, nearby):
            counts = Counter(d["name"] for d in group)
            for d in group:
                if counts[d["name"]] > 1:
                    d["name"] += " · " + d["key"][:4]
        return rows + nearby

    def _paired_view(self, device):
        if self._connecting:
            issue = "正在连接 Windows 蓝牙音频…"
        elif not device.connected:
            issue = "已配对，点击下方「连接」即可使用"
        elif device.product is None:
            issue = "系统蓝牙已连接，未检测到 AirPods 控制服务"
        elif not self._service:
            issue = "系统蓝牙已连接，appledows 蓝牙服务未运行，无法读取精确电量或切换模式"
        else:
            issue = "自动连接未完成，可点击「连接控制」重试"
        return snapshot(name=device.name, model=PRODUCT.get(device.product, ""), source="windows",
                        link="linked" if device.connected else "paired", issue=issue)

    def _publish(self, now):
        rows = self._list(now)
        connected = [d for _, d in self._pairs.values() if d.audio and d.connected]
        if self._channel:
            view = self._channel.session.view(now)
            marker = view["epoch"], tuple(view["in_ear"]), view["link"]
            if marker != self._output_input or now >= self._output_at:
                self._output_matches = view["link"] == "ready" and windows.default_output(self._address)
                self._output_at = now + 1
                self._output_input = marker
            view["default_output"] = self._output_matches
            detail = "AAP 已连接" if view["link"] == "ready" else "正在同步耳机"
        elif self._external is not None:
            view = dict(self._external)
            detail = "WAirPods 只读模式"
        elif self._selected is not None or (len(connected) == 1 and not self._preview):
            device = self._pairs[self._selected][1] if self._selected is not None else connected[0]
            view = self._paired_view(device)
            detail = "正在连接耳机" if self._connecting else ("系统已连接" if device.connected else "耳机已配对")
        else:
            view = self._nearby.view(now, self._preview)
            if connected:
                detail = "请选择已连接的耳机"
                if view["source"] == "none":
                    view["link"] = "linked"
                    view["issue"] = "请选择下方的蓝牙耳机"
            elif self._ble_ready:
                detail = "正在监听附近耳机"
                if not self._service:
                    detail += " · 蓝牙控制服务未运行"
            else:
                detail = self._scan_issue or "正在启动蓝牙扫描…"
                if view["source"] == "none":
                    view["link"] = "unavailable" if self._scan_issue else "starting"
                    view["issue"] = self._scan_issue
            if self._ble_ready and not self._service and not view["issue"]:
                view["issue"] = "appledows 蓝牙服务未运行，控制功能不可用"
        # A nearby broadcast is not evidence about the linked pair. Announce a
        # lid separately and never overwrite the connected pair's AAP battery.
        if view["source"] in ("external", "windows", "aap"):
            nearby = self._nearby.view(now)
            if nearby["case_event"]:
                view["case_event"] = nearby["case_event"]
                view["case_hint"] = f'附近的 {nearby["name"]} 已开盒 · 设备归属未核实'
        view["smart_switch"] = self._routing.view(self._channel, now)
        view.update(devices=rows, searching=self._inquiry is not None,
                    connecting=bool(self._connecting),
                    search_issue=self._inventory_issue or self._search_issue or self._scan_issue)
        if self._warning:
            view["issue"] = self._warning
        if self._status != detail:
            self.emit({"event": "status", "detail": detail})
            self._status = detail
        if self._previous != view:
            self.emit({"event": "pods", "pods": view})
            self._previous = view

    def _act(self, cmd):
        self._warning = ""
        self._previous = None  # rejected commands also clear UI pending state
        if cmd[0] == "search":
            if not self._inquiry:
                self._refresh()
                self._search_issue = ""
                self._found.clear()
                self._inquiry = _background(windows.devices, True)
        elif cmd[0] == "smart":
            _, key, epoch, action, settings = cmd
            pair = self._pairs.get(self._selected)
            if not pair or pair[0] != key or pair[1].product not in PRODUCT:
                raise ValueError("流转设备已失效")
            if (self._channel.session.epoch if self._channel else "") != epoch:
                raise ValueError("流转会话已变更")
            try:
                self._routing.configure(self._selected, self._channel, epoch, action, settings, time.monotonic())
            except OSError:
                self._routing.close("lease_failed")
                return
            if self._routing.address is not None:
                self._pinned = True
        elif cmd[0] in ("attach", "select"):
            self._select(cmd[1], cmd[0] == "attach")
        elif self._channel is None:
            raise ValueError("耳机会话已断开")
        else:
            self._channel.request(cmd[1], cmd[2], time.monotonic())

    def _work(self):
        refresh_at = 0
        last_loop = None
        try:
            if self._standby:
                self._wait_for_airpods()
            while not self._stop.is_set():
                now = time.monotonic()
                if last_loop is not None and now - last_loop > 8 and self._routing.address is not None:
                    self._routing.reset()
                    self._disconnect()
                    self._auto_attempts = self._retry_at = refresh_at = 0
                last_loop = now
                self._watch(now)
                if self._stop.is_set():
                    break
                now = time.monotonic()
                refreshed = now >= refresh_at
                if refreshed:
                    self._refresh()
                    refresh_at = now + (0.5 if self._connecting else 2)
                for _ in range(64):
                    try:
                        self._nearby.observe(*self._observations.get_nowait())
                    except Empty:
                        break
                try:
                    self._poll(now)
                    if refreshed and self._commands.empty():
                        self._follow(now)
                    drained = not self._channel or self._channel.pump(time.monotonic())
                    try:
                        cmd = self._commands.get_nowait()
                    except Empty:
                        cmd = None
                    if cmd and not self._stop.is_set():
                        try:
                            self._act(cmd)
                        except ValueError as exc:
                            self._warning = str(exc)
                    if drained and self._routing.address is not None and not self._stop.is_set():
                        try:
                            pair = self._pairs.get(self._routing.address)
                            reconnect = self._routing.tick(
                                self._channel, bool(pair and pair[1].connected), time.monotonic())
                            if reconnect and pair and self._routing.lease is not None:
                                self._select(pair[0], True, required_lease=self._routing.lease)
                        except (OSError, RuntimeError, ValueError):
                            self._routing.close("service_unavailable")
                    self._publish(time.monotonic())
                except (OSError, ValueError) as exc:
                    if isinstance(exc, windows.LinkLost) and self._channel:
                        self._routing.link_lost(self._channel, time.monotonic())
                    self._disconnect(str(exc) if isinstance(exc, ValueError) else "耳机通道不可用，请检查服务和连接")
                    self._publish(time.monotonic())
                self._stop.wait(0.04 if self._channel else 0.15)
        except Exception:
            self.emit({"event": "pods", "pods": snapshot(link="unavailable", issue="耳机模块异常，请重新启用")})
            self.emit({"event": "stopped", "detail": "耳机模块异常，请重新启用"})
        finally:
            self._routing.close()
            self._disconnect()
            if self._ble:
                self._ble.close()
