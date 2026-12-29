"""Adapter callbacks and GUI commands share one ordered mailbox."""
import queue
import threading
import time
from pathlib import Path

from .core import Desk, native


class Runtime:
    def __init__(self, folder: Path, factory=native, *, history=None):
        self.mailbox = queue.SimpleQueue()
        self.model = Desk(folder, self.post, factory)
        if history:
            self.model.restore_history(history)
        self.thread = threading.Thread(target=self.run, name="appledows", daemon=True)
        self.lock = threading.Lock()
        self.latest = None

    def post(self, module, gen, event):
        self.mailbox.put((module, gen, event))

    def dispatch(self, cmd):
        self.mailbox.put((None, None, dict(cmd)))

    def read(self):
        with self.lock:
            snapshot, self.latest = self.latest, None
        return snapshot

    def run(self):
        shown = -1
        next_tick = 0
        try:
            while True:
                now = time.monotonic()
                if now >= next_tick:
                    self.model.tick()
                    if shown != self.model.revision:
                        with self.lock:
                            self.latest = self.model.view()
                        shown = self.model.revision
                    next_tick = now + 0.04
                try:
                    item = self.mailbox.get(timeout=max(0, next_tick - time.monotonic()))
                except queue.Empty:
                    continue
                if item is None:
                    break
                module, gen, event = item
                try:
                    if module:
                        self.model.receive(module, gen, event)
                    else:
                        self.model.dispatch(event)
                except Exception as err:
                    # No raw packet, file name, or endpoint should reach diagnostics.
                    self.model.tell(f"操作异常（{type(err).__name__}），请检查模块状态")
                finally:
                    # Do not retain a submitted Wi-Fi password while the mailbox is idle.
                    item = event = None
        finally:
            self.model.close()

    def stop(self):
        self.mailbox.put(None)
        self.thread.join(timeout=15)
