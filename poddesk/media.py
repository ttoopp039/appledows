"""Opt-in, per-AAP-session playback policy. No synthetic media keys."""
from __future__ import annotations

import asyncio
import threading
import time


class Policy:
    def __init__(self):
        self.last = None
        self.owned = None
        self.until = 0

    async def observe(self, ears, current, now, valid):
        # Lost focus, a different endpoint, or unreliable ear telemetry disarms resume.
        prior = self.last
        self.last = ears
        if not valid() or current is None or ears is None:
            self.owned = self.last = None
            return
        if self.owned is not None:
            if current != self.owned or now > self.until:
                self.owned = None
                return
            if not ears and now < self.until - 14:
                return  # allow asynchronous player state publication
            if int(current.get_playback_info().playback_status) != 5:  # PAUSED
                self.owned = None
                return
            if ears:
                self.owned = None
                if valid() and current.get_playback_info().controls.is_play_enabled:
                    await current.try_play_async()
            return
        if prior is True and not ears:
            info = current.get_playback_info()
            if int(info.playback_status) == 4 and info.controls.is_pause_enabled and valid():
                if await current.try_pause_async():
                    self.owned, self.until = current, now + 15


class Media:
    """Never block the transfer worker on COM. Only the latest ear state is actionable."""
    def __init__(self, epoch, failed):
        self.epoch = epoch
        self.failed = failed
        self.closed = threading.Event()
        self.sample = (0, None)
        self.thread = threading.Thread(target=self._work, daemon=True, name="appledows-media")
        self.thread.start()

    def update(self, p):
        ears = p["in_ear"]
        match = p.get("default_output") is True and p["epoch"] == self.epoch
        both = all(ears) if match and None not in ears and len(ears) == 2 else None
        self.sample = (time.monotonic(), both)

    def close(self):
        self.closed.set()

    async def _run(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
        manager = await asyncio.wait_for(GlobalSystemMediaTransportControlsSessionManager.request_async(), 4)
        policy = Policy()
        while not self.closed.is_set():
            sample = self.sample
            def valid():
                return (not self.closed.is_set() and self.sample == sample
                        and time.monotonic() - sample[0] < 1)
            await asyncio.wait_for(policy.observe(
                sample[1], manager.get_current_session(), time.monotonic(), valid), 2)
            await asyncio.sleep(0.2)

    def _work(self):
        try:
            import winrt.runtime as runtime
            runtime.init_apartment(runtime.MTA)
            try:
                asyncio.run(self._run())
            finally:
                runtime.uninit_apartment()
        except Exception:
            if not self.closed.is_set():
                self.failed()
