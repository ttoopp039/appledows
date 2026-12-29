"""Optional app-local engine checks. Run with PODDESK_TEST_ENGINE=1.

Each AirDrop worker gets private, temporary credentials and folders. Both use
the engine's --loopback mode (only ::1 accepted, no BLE or mDNS discovery).
No real device, Apple account, UI registration or service call is involved.
"""
from pathlib import Path
import os
import queue
import socket
import subprocess
import time

import pytest

from poddesk.core import Desk
from poddesk.drop import Drop, ENGINE, verified
from poddesk.ear.protocol import Session, HEADER

pytestmark = pytest.mark.skipif(
    os.environ.get("PODDESK_TEST_ENGINE") != "1" or not ENGINE.is_file(),
    reason="explicit opt-in and bundled nekodrop-engine.exe required",
)


def test_localsend_engine_selftest(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("NEKODROP_")}
    env.update(LOCALAPPDATA=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    with verified(ENGINE):
        result = subprocess.run(
            [str(ENGINE), "localsend", "--selftest"], cwd=tmp_path, env=env,
            timeout=30, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    assert result.returncode == 0 and b"PASS" in result.stdout


def test_airdrop_explicit_accept_decline_cancel_and_delivery(tmp_path):
    addresses = []
    for _ in range(2):
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as host:
            host.bind(("::1", 0))
            addresses.append(host.getsockname()[1])
    assert len(set(addresses)) == 2

    class Loopback(Drop):
        def _preflight(self):
            assert self.protocol == "airdrop" and ENGINE.is_file()

        def _profile(self):
            return self.folder.parent / "isolated"

        def _args(self, profile):
            index = int(self.folder.parent.name)
            args = super()._args(profile) + ["--loopback", "--port", str(addresses[index])]
            if index == 1:
                args += ["--peer", f"[::1]:{addresses[0]}"]
            return args

    class IsolatedEar:
        """Exercise the actual packet decoder and mode path while a transfer is pending."""
        def __init__(self, emit):
            self.emit = emit
            self.session = Session(0x2024, "回环耳机", 0)
            self.writes = []

        def start(self):
            for data in ("08 00 02", "06 00 00 00", "09 00 0D 03 00 00 00"):
                self.session.receive(HEADER + bytes.fromhex(data), 0)
            self.publish(1)

        def publish(self, now):
            self.emit(dict(event="pods", pods=self.session.view(now)))

        def set_mode(self, epoch, mode):
            self.session.request(epoch, mode, self.writes.append, 2)
            self.publish(2)

        def close(self):
            pass

    def factory(m, folder, emit):
        return IsolatedEar(emit) if m == "ear" else Loopback(m, folder, emit)

    events = queue.Queue()
    desks = [
        Desk(tmp_path / str(i) / "收件", lambda *e, i=i: events.put((i, e)), factory=factory)
        for i in range(2)
    ]
    receiver, sender = desks

    def pump_until(condition):
        deadline = time.monotonic() + 20
        while not condition():
            if time.monotonic() >= deadline:
                pytest.fail(str([(d.status, d.notice, [j["phase"] for j in d.jobs.values()]) for d in desks]))
            try:
                i, event = events.get(timeout=0.2)
            except queue.Empty:
                continue
            desks[i].receive(*event)

    def stage_and_send(paths):
        sender.dispatch(dict(op="stage", paths=list(map(str, paths))))
        assert len(sender.files) == len(paths), sender.notice
        sender.dispatch(dict(op="send", target=next(iter(sender.targets)), batch_rev=sender.batch))
        assert not sender.files, sender.notice
        pump_until(lambda: receiver.offers)
        assert not list(receiver.folder.iterdir())

    try:
        for desk in desks:
            desk.dispatch(dict(op="toggle", module="airdrop", enabled=True))
            assert desk.players, desk.notice
        pump_until(lambda: sender.targets)
        document = tmp_path / "中 文.txt"
        document.write_text("收到再确认", encoding="utf-8")
        stage_and_send([document])
        receiver.dispatch(dict(op="answer", offer=next(iter(receiver.offers)), accept=False))
        pump_until(lambda: not sender.active())
        assert sender.view()["jobs"][0]["phase"] == "declined"
        assert not list(receiver.folder.iterdir())

        stage_and_send([document])
        pump_until(lambda: sender.view()["jobs"][0]["can_cancel"])
        sender.dispatch(dict(op="cancel", job=sender.view()["jobs"][0]["key"]))
        pump_until(lambda: not sender.active() and not receiver.offers)
        assert sender.view()["jobs"][0]["phase"] == "cancelled"
        assert not list(receiver.folder.iterdir())

        blob = tmp_path / "payload.bin"
        blob.write_bytes(bytes(range(256)) * 512 + b"!")
        sender.dispatch(dict(op="toggle", module="ear", enabled=True))
        pump_until(lambda: sender.pods["reported"] == "transparency")
        stage_and_send([document, blob])
        audio = sender.players["ear"]
        sender.dispatch(dict(op="mode", epoch=sender.pods["epoch"], mode="anc"))
        assert audio.writes == [HEADER + bytes.fromhex("09 00 0D 02 00 00 00")]
        assert sender.pods["pending"] == "anc" and sender.pods["reported"] == "transparency"
        audio.session.receive(HEADER + bytes.fromhex("09 00 0D 02 00 00 00"), 3)
        audio.publish(3)
        pump_until(lambda: sender.pods["reported"] == "anc")
        assert len(receiver.offers) == 1 and sender.active()
        now = [0.]
        receiver.now = lambda: now[0]
        receiver.dispatch(dict(op="airdrop", mode="15min"))
        receiver.dispatch(dict(op="answer", offer=next(iter(receiver.offers)), accept=True))
        now[0] = 900
        receiver.tick()
        assert receiver.active("airdrop") and receiver.view()["airdrop_mode"] == "off"
        audio.emit(dict(event="stopped", detail="模拟耳机断线"))
        pump_until(lambda: "ear" not in sender.players)
        pump_until(lambda: not sender.active() and not receiver.active())
        assert sender.view()["jobs"][0]["phase"] == "sent"
        assert receiver.view()["jobs"][0]["phase"] == "stored"
        assert {p.name for p in map(Path, receiver.view()["jobs"][0]["paths"])} == {document.name, blob.name}
        assert "airdrop" not in receiver.players
        assert not sender.leases
        for item in (document, blob):
            assert (receiver.folder / item.name).read_bytes() == item.read_bytes()
    finally:
        for desk in desks:
            desk.close()
