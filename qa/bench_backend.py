"""Offline controller microbenchmarks. Run with python -m qa.bench_backend."""
from pathlib import Path
from statistics import median
from timeit import repeat

from poddesk.core import Desk
from poddesk.ear.protocol import HEADER, Nearby, Session
from poddesk import wifi


class Worker:
    def __init__(self, *_):
        pass

    def start(self):
        pass

    def answer(self, *_):
        pass

    def close(self):
        pass


def measure(label, action, n):
    samples = repeat(action, repeat=7, number=n)
    print(f"{label:24} {median(samples) * 1e6 / n:9.3f} us/op")


def main():
    aap = Session(0x2024, "Pods", 0)
    packet = HEADER + bytes.fromhex("04 00 03 02 01 34 01 00 04 01 52 02 00 08 01 63 02 00")
    measure("AAP battery frame", lambda: aap.receive(packet, 1), 10000)
    assert len(aap.cells) == 3
    nearby = Nearby()
    sample = bytes.fromhex("07 19 01 24 20 24 90 46 00") + bytes(18)
    measure("BLE repeat advert", lambda: nearby.observe(1 << 46, True, sample, 1), 10000)
    assert nearby.view(1)["cells"][1]["pct"] == 90
    session = wifi.Session(True, None)
    rows = [wifi.Network(f"Test {n}", "wpa2-psk", (n * 17) % 100) for n in range(128)]
    session._snapshot(None, rows, False, "scan")
    measure("Wi-Fi scan update", lambda: session._snapshot(None, rows, True, "scan"), 500)
    session.close()
    desk = Desk(Path.cwd(), None, factory=Worker)
    measure("empty snapshot", desk.view, 2000)
    desk.dispatch(dict(op="airdrop", mode="always"))
    gen = desk.generations["airdrop"]

    def event(**data):
        desk.receive("airdrop", gen, data)

    for i in range(100):
        event(event="offer", key=str(i), name="发送方", summary="sample.txt")
        desk.dispatch(dict(op="answer", offer=next(iter(desk.offers)), accept=False))
    assert len(desk.view()["jobs"]) == 100
    measure("idle active check", desk.active, 10000)
    for i in range(32):
        event(event="peer", key=str(i), name=f"Device {i}", kind="phone")
    assert len(desk.view()["targets"]) == 32
    event(event="offer", key="rx", name="发送方", summary="文件")
    desk.dispatch(dict(op="answer", offer=next(iter(desk.offers)), accept=True))
    counter = 0

    def peer():
        nonlocal counter
        counter += 1
        event(event="peer", key="31", name=f"Device {counter}", kind="phone")

    def progress():
        nonlocal counter
        counter += 1
        event(event="job", key="rx", phase="receiving", done=counter, total=10**7)

    measure("peer update", peer, 10000)
    measure("progress", progress, 10000)
    assert desk.view()["jobs"][0]["done"] == counter
    measure("loaded snapshot", desk.view, 300)
    desk.close()


if __name__ == "__main__":
    main()
