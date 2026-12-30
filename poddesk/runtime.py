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
        self.on_ready = None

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
        publish_at = 0
        due = self.model.next_deadline()
        try:
            while True:
                now = time.monotonic()
                if due is not None and now >= due:
                    self.model.tick()
                    due = self.model.next_deadline()
                if shown != self.model.revision and now >= publish_at:
                    view = self.model.view()
                    with self.lock:
                        notify = self.latest is None
                        self.latest = view
                    shown = self.model.revision
                    publish_at = now + 0.04
                    callback = self.on_ready
                    if notify and callback:
                        callback()
                wake = due
                if shown != self.model.revision:
                    wake = publish_at if due is None else min(publish_at, due)
                try:
                    timeout = None if wake is None else max(0, wake - time.monotonic())
                    item = self.mailbox.get(timeout=timeout)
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
                # A burst must not postpone a scheduled media sample or timeout.
                deadline = self.model.next_deadline()
                due = deadline if due is None or deadline is None else min(due, deadline)
        finally:
            self.model.close()

    def stop(self):
        self.mailbox.put(None)
        self.thread.join(timeout=15)
