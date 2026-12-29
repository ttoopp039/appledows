"""Deterministic isolated peers. Uses the same messages as the production adapters."""
import copy
import heapq
import itertools
from pathlib import Path

from .core import MODES, empty_pods, token
from .files import Item


def samples():
    return [Item(Path("海边旅行.jpg"), 3870456), Item(Path("旅行计划.pdf"), 912650)]


class Replay:
    def __init__(self, module, emit, clock):
        self.module, self.emit, self.now = module, emit, clock
        self.queue = []
        self.cancelled = set()
        self.serial = itertools.count()
        self.uncertain = False
        self.label = {"localsend": "工作室 PC", "airdrop": "我的 iPad"}.get(module)
        self.p = empty_pods()

    def later(self, delay, fn):
        heapq.heappush(self.queue, (self.now() + delay, next(self.serial), fn))

    def tick(self):
        while self.queue and self.queue[0][0] <= self.now():
            heapq.heappop(self.queue)[2]()

    def publish(self):
        self.emit(dict(event="pods", pods=copy.deepcopy(self.p)))

    def start(self):
        self.emit(dict(event="status", detail="演示中"))
        if self.module == "ear":
            cells = [dict(part=part, pct=pct, charging=part == "case", stale=False)
                     for part, pct in zip(("left", "right", "case"), (86, 79, 54))]
            self.p.update(source="demo", name="我的 AirPods Pro", model="AirPods Pro 2",
                          link="ready", epoch=token(), cells=cells, in_ear=[True, True],
                          reported="anc", shown="anc", allowed=list(MODES),
                          devices=[dict(key="one", name="我的 AirPods Pro", kind="paired", selected=True,
                                        active=True, connected=True, audio=True, control=True, model="AirPods Pro 2"),
                                   dict(key="two", name="工作室耳机", kind="paired", selected=False,
                                        active=False, connected=False, audio=True, control=True, model="AirPods Pro 2"),
                                   dict(key="new", name="蓝牙头戴耳机", kind="found", audio=True)])
            self.publish()
        else:
            self.emit(dict(event="peer", key="peer", name=self.label, kind="tablet" if self.module == "airdrop" else "desktop"))

    def scenario(self, name):
        if name == "offline":
            self.emit(dict(event="stopped", detail="模拟设备离线"))
            return
        self.uncertain = name == "unconfirmed"
        if self.module == "localsend" and name == "overlap":
            self.emit(dict(event="offer", key="rx", name="工作室 PC", summary="沿海日落.jpg · 3.2 MB"))
        if self.module != "ear":
            return
        if name == "overlap":
            self.p["case_event"] = token()
            self.publish()
            self.later(0.6, self.publish)
            self.later(12, self._expire)
        elif name == "switch":
            self.p["devices"][1]["name"] = self.p["name"]
            old = self.p["epoch"]
            self.set_mode(old, "off")
            self.later(0.3, lambda: self.attach("two"))
        elif name == "readonly":
            self.p.update(link="linked", allowed=[], reported=None, issue="仅可查看客户端显示值")
            self.p["cells"][0]["pct"] = 0
            self.p["cells"][1]["pct"] = None
        elif name == "headphone":
            self.p["devices"][0].update(model="AirPods Max", name="头戴式耳机")
            self.p.update(model="AirPods Max", name="头戴式耳机",
                          cells=[dict(part="headphone", pct=58, charging=False, stale=False)])
        self.publish()

    def _expire(self):
        self.p["case_event"] = ""
        self.publish()

    def search(self):
        self.p["searching"] = True
        self.publish()
        def finish():
            self.p["searching"] = False
            self.publish()
        self.later(1, finish)

    def select(self, device):
        for d in self.p["devices"]:
            d["selected"] = d["key"] == device
            d["active"] = False
            if d["selected"]:
                self.p.update(name=d["name"], model=d["model"], link="linked" if d["connected"] else "paired",
                              epoch="", allowed=[], cells=[], in_ear=[None, None], pending=None,
                              reported=None, shown=None, issue="")
        self.publish()

    def attach(self, device):
        for d in self.p["devices"]:
            d["selected"] = d["active"] = d["key"] == device
            if d["selected"]:
                d["connected"] = True
                parts = [("headphone", 58)] if "Max" in d["model"] else [("left", 41), ("right", 63), ("case", 87)]
                self.p.update(name=d["name"], model=d["model"], link="ready", in_ear=[True, True],
                              allowed=list(MODES), issue="", cells=[
                                  dict(part=k, pct=v, charging=False, stale=False)
                                  for k, v in parts])
        self.p.update(epoch=token(), reported="transparency", shown="transparency", pending=None)
        self.publish()

    def set_mode(self, epoch, mode):
        self.p["pending"] = mode
        self.publish()
        def report():
            if epoch == self.p["epoch"]:
                self.p.update(reported=mode, shown=mode, pending=None)
                self.publish()
        self.later(1.1, report)

    def send(self, job, target, paths):
        self._transfer(job, False)

    def answer(self, offer, accept):
        if accept:
            self._transfer(offer, True)

    def _transfer(self, key, incoming):
        def report(phase, percent):
            if key not in self.cancelled:
                total = 3200000 if incoming else 4783106
                self.emit(dict(event="job", key=key, phase=phase, done=percent * total // 100,
                               total=total, can_cancel=percent < 100))
        report("queued" if incoming else "asking", 0)
        for pct in range(5, 101, 5):
            self.later(0.7 + pct / 35, lambda p=pct: report("receiving" if incoming else "sending", p))
        self.later(3.65, lambda: report("finishing", 100))
        end = "stored" if incoming else ("unconfirmed" if self.uncertain else "sent")
        self.later(5, lambda: report(end, 100))

    def cancel(self, job):
        self.cancelled.add(job)
        self.emit(dict(event="job", phase="cancelled", key=job))

    def close(self):
        self.queue.clear()
