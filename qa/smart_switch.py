"""Local, redacted AirPods probe. --cycle temporarily opts in and cycles audio ONCE."""
import argparse
from pathlib import Path
from queue import Queue, Empty
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from poddesk.core import Desk
from poddesk.ear import windows
from poddesk.ear.protocol import PRODUCT


def probe(cycle=False, interactive=False):
    targets = [a for a, d in windows.devices().items() if d.connected and d.product in PRODUCT]
    if len(targets) != 1:
        raise RuntimeError("Connect exactly one previously paired AirPods and release any other AAP client.")
    events = Queue()
    desk = Desk(Path.cwd(), lambda *e: events.put(e))
    start = time.monotonic()
    last = None
    key = None

    def wait(seconds, condition):
        nonlocal last, key
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            try:
                desk.receive(*events.get(timeout=.25))
            except Empty:
                pass
            pods = desk.view()["pods"]
            r = pods["smart_switch"]
            current = (pods["link"], r["service_version"], r["enabled"], r["state"],
                       r["connected_devices"], r["current_audio_source"], r["ownership"],
                       r["call_active"], r["did_applied"], r["endpoint_verified"], r["last_error"])
            if current != last:
                print(round(time.monotonic() - start, 1), *current, flush=True)
                last = current
            if r["last_error"] and not interactive:
                raise RuntimeError(r["last_error"])
            if pods["link"] == "ready":
                rows = [d for d in pods["devices"] if d.get("active") and d.get("selected")]
                if len(rows) != 1 or (key and key != rows[0]["key"]):
                    raise RuntimeError("Selection changed")
                key = rows[0]["key"]
            if condition(pods, r):
                return True
        return False

    def smart(action, **settings):
        cmd = dict(op="smart_switch", action=action, device=key, epoch=desk.view()["pods"]["epoch"])
        if settings:
            cmd["settings"] = settings
        desk.dispatch(cmd)

    def ready(p, r):
        return p["link"] == "ready" and "smart_routing_v1" in r["service_capabilities"]

    try:
        desk.dispatch(dict(op="follow_ear"))
        if not wait(20, ready):
            raise RuntimeError("No compatible AAP session")
        if interactive:
            # A new snapshot is read after each prompt. A changed epoch cannot
            # turn a command typed for a previous pair into a live action.
            print("on = manual mode, auto = automatic claim/yield and idle release")
            print("claim | release | disconnect | attach | off | watch | quit")
            while True:
                before = desk.view()["pods"]["epoch"]
                action = input("smart> ").strip()
                if action == "quit":
                    return
                wait(.25, lambda p, r: False)
                if before != desk.view()["pods"]["epoch"]:
                    print("Session changed. Check the latest status first.")
                    continue
                if action in ("on", "auto"):
                    automatic = action == "auto"
                    smart("configure", smart_switch_enabled=True, auto_claim=automatic,
                          auto_release=automatic, release_when_idle=automatic, auto_reconnect=False)
                elif action == "off":
                    smart("configure", smart_switch_enabled=False)
                elif action in ("claim", "release", "disconnect"):
                    smart(action)
                elif action == "attach":
                    desk.dispatch(dict(op="attach", device=key))
                elif action != "watch":
                    print("Unknown action")
                    continue
                wait(12 if action in ("attach", "watch") else 3, lambda p, r: False)
                print("notice", desk.view()["notice"], desk.view()["pods"].get("issue", ""))
        if cycle:
            if [a for a, d in windows.devices().items() if d.connected and d.product in PRODUCT] != targets:
                raise RuntimeError("Device changed")
            smart("configure", smart_switch_enabled=True, auto_claim=False, auto_release=False,
                  release_when_idle=False, auto_reconnect=False)
            if not wait(7, lambda p, r: r["enabled"] and r["endpoint_verified"]):
                raise RuntimeError("Audio monitor not ready")
            route = desk.view()["pods"]["smart_switch"]
            if route["local_playing"] or route["call_active"] or route["current_audio_source"] != "idle":
                raise RuntimeError("Not idle")
            smart("disconnect")
            if not wait(16, lambda p, r: any(d["key"] == key and not d["connected"]
                                              for d in p["devices"] if d["kind"] == "paired")):
                raise RuntimeError("Windows disconnect not confirmed")
            time.sleep(1)
            desk.dispatch(dict(op="attach", device=key))
            if not wait(30, ready):
                raise RuntimeError("Reconnect not confirmed")
        wait(15 if cycle else 4, lambda p, r: False)
        if cycle:
            smart("configure", smart_switch_enabled=False)
            if not wait(3, lambda p, r: not r["enabled"]):
                raise RuntimeError("Disable timeout")
    finally:
        desk.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--interactive", action="store_true", help="Local manual testing via Desk.dispatch")
    modes.add_argument("--cycle", action="store_true",
                        help="Allow one idle Windows disconnect and reconnect with scoped SDP enabled")
    try:
        args = parser.parse_args()
        probe(args.cycle, args.interactive)
    except (OSError, RuntimeError, ValueError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "Windows device or service unavailable")
        raise SystemExit(1) from None
