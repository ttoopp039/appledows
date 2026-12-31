"""Read-only diagnostic listener for Windows audio, GSMTC and PodDeskBluetooth logs.

Does NOT open the AAP pipe, change volume/output, or touch the Bluetooth service.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes as c
import datetime
import hashlib
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from poddesk import audio
from poddesk.ear.windows import _activate, _call, _com, _guid

DEFAULT_SVC_EXE = Path(r"C:\Program Files\PodDeskBluetooth\poddesk-bluetooth.exe")
DEFAULT_SVC_LOG = Path(r"C:\Program Files\PodDeskBluetooth\logs\service.log")
DEFAULT_OUT = ROOT / "build" / "diag-switch.log"

_TAGS = ("[a2dp]", "[aap]", "[acl]", "[hfp]", "[did]", "[radio]", " WARN ", " ERROR ")
_HCI_KEEP = ("ACL link", "event 0x05", "event 0x11", "event 0x14", "QoS_Setup")
_NOISE = ("LE advertising", "LE adverts", "LE scan")
_SUMMARY_RE = re.compile(r"\bx\d+\s+in the last\b")
_COLON_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}\b")
_HEX_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{12}(?![0-9A-Fa-f])")

_GSMTC_STATUS = {
    0: "closed",
    1: "opened",
    2: "changing",
    3: "stopped",
    4: "playing",
    5: "paused",
}


def redact(line: str) -> str:
    line = _COLON_MAC_RE.sub("[redacted]", line)
    return _HEX_MAC_RE.sub("[redacted]", line)


def keep_service_line(line: str) -> bool:
    if any(n in line for n in _NOISE) or _SUMMARY_RE.search(line):
        return False
    if any(tag in line for tag in _TAGS):
        return True
    if "[hci]" in line and any(k in line for k in _HCI_KEEP):
        return True
    return False


def service_hash_prefix(exe: Path) -> str:
    try:
        return hashlib.sha256(exe.read_bytes()).hexdigest()[:8].upper()
    except OSError:
        return "unknown"


def _inspect_sessions(device):
    active = inactive = muted_clients = 0
    max_peak = 0.0
    with _com() as manager, _com() as sessions:
        if not _activate(device, "77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f", manager):
            return active, inactive, muted_clients, max_peak
        audio.check(_call(manager, 5, c.pointer(sessions)))
        count = c.c_int()
        audio.check(_call(sessions, 3, c.pointer(count)))
        for index in range(count.value):
            with _com() as session, _com() as control, _com() as meter, _com() as volume:
                audio.check(_call(sessions, 4, c.c_int(index), c.pointer(session)))
                state = c.c_int()
                audio.check(_call(session, 3, c.pointer(state)))
                if state.value == 2:  # expired
                    continue
                if _call(session, 0, c.pointer(_guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d")), c.pointer(control)) < 0:
                    continue
                system = _call(control, 15)
                if system == 0:
                    continue
                if state.value == 1:
                    active += 1
                elif state.value == 0:
                    inactive += 1
                else:
                    continue
                if _call(session, 0, c.pointer(_guid("87ce5498-68d6-44e5-9215-6da47ef883d8")), c.pointer(volume)) >= 0:
                    muted = c.c_int()
                    level = c.c_float()
                    if _call(volume, 6, c.pointer(muted)) >= 0 and _call(volume, 4, c.pointer(level)) >= 0:
                        if muted.value or level.value == 0:
                            muted_clients += 1
                            continue
                if _call(session, 0, c.pointer(_guid("c02216f6-8c67-4b5b-9d00-d008e73e0064")), c.pointer(meter)) >= 0:
                    peak = c.c_float()
                    if _call(meter, 3, c.pointer(peak)) >= 0 and peak.value > max_peak:
                        max_peak = float(peak.value)
    return active, inactive, muted_clients, max_peak


def sample_wasapi() -> dict:
    with audio._enumerator() as (ole, enum):
        defaults = audio._defaults(ole, enum)
        airpods_id = None
        airpods_ep = None
        default_ep = None
        for ep in audio._endpoints(enum, 0):
            eid = audio.endpoint_id(ole, ep)
            name = audio.friendly_name(ole, ep)
            if eid == defaults[0]:
                default_ep = ep
            if "AirPods" in name and audio._stereo(ole, ep):
                airpods_id = eid
                airpods_ep = ep
                break
        if airpods_id is None:
            def_label = "no_airpods"
            target_ep = default_ep
        elif defaults[0] == airpods_id and defaults[1] == airpods_id:
            def_label = "airpods"
            target_ep = airpods_ep
        elif airpods_id in defaults:
            def_label = "split"
            target_ep = airpods_ep
        else:
            def_label = "other"
            target_ep = airpods_ep

        vol_pct = -1
        ep_muted = False
        active = inactive = muted_clients = 0
        max_peak = 0.0
        # Re-enumerate to ensure live COM pointer validity inside this context
        for ep in audio._endpoints(enum, 0):
            eid = audio.endpoint_id(ole, ep)
            match = (eid == airpods_id) if airpods_id else (eid == defaults[0])
            if not match:
                continue
            with _com() as vol:
                if _activate(ep, "5cdf2c82-841e-4546-9722-0cf74078229a", vol):
                    lv, mt = c.c_float(), c.c_int()
                    if _call(vol, 9, c.pointer(lv)) >= 0 and _call(vol, 15, c.pointer(mt)) >= 0:
                        vol_pct = round(lv.value * 100)
                        ep_muted = bool(mt.value)
            active, inactive, muted_clients, max_peak = _inspect_sessions(ep)
            break

        mic_active = sum(
            1 for ep in audio._endpoints(enum, 1) for on in audio._sessions(ep, True) if on
        )
        return dict(
            def_label=def_label,
            vol=vol_pct,
            muted=ep_muted,
            active=active,
            inactive=inactive,
            muted_clients=muted_clients,
            peak=round(max_peak, 3),
            peak_on=max_peak >= 0.002,
            mic=mic_active,
        )


def wake_airpods_wasapi(hold_seconds: float = 0.15) -> str:
    """Briefly open a silent WASAPI exclusive client on AirPods to reset BthA2dp."""
    class WaveFormatEx(c.Structure):
        _fields_ = [
            ("wFormatTag", c.c_uint16),
            ("nChannels", c.c_uint16),
            ("nSamplesPerSec", c.c_uint32),
            ("nAvgBytesPerSec", c.c_uint32),
            ("nBlockAlign", c.c_uint16),
            ("wBitsPerSample", c.c_uint16),
            ("cbSize", c.c_uint16),
        ]

    wfx = WaveFormatEx(1, 2, 48000, 192000, 4, 16, 0)
    with audio._enumerator() as (ole, enum):
        for ep in audio._endpoints(enum, 0):
            name = audio.friendly_name(ole, ep)
            if "AirPods" not in name or not audio._stereo(ole, ep):
                continue
            with _com() as client:
                if not _activate(ep, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", client):
                    return "fail activate_client"
                default_period, min_period = c.c_int64(), c.c_int64()
                hr_p = _call(client, 9, c.pointer(default_period), c.pointer(min_period))
                dur = default_period.value if hr_p >= 0 and default_period.value > 0 else 100000
                hr = _call(
                    client,
                    3,
                    c.c_int(1),  # AUDCLNT_SHAREMODE_EXCLUSIVE
                    c.c_uint32(0),
                    c.c_int64(dur),
                    c.c_int64(0),
                    c.cast(c.byref(wfx), c.c_void_p),
                    c.c_void_p(0),
                )
                if (hr & 0xFFFFFFFF) == 0x88890019:  # AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED
                    frames = c.c_uint32()
                    if _call(client, 4, c.pointer(frames)) < 0 or frames.value == 0:
                        return "fail get_aligned_buffer_size"
                    aligned = int(10_000_000 * frames.value / 48000 + 0.5)
                    with _com() as retry_client:
                        if not _activate(ep, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", retry_client):
                            return "fail reactivate_client"
                        hr2 = _call(
                            retry_client,
                            3,
                            c.c_int(1),
                            c.c_uint32(0),
                            c.c_int64(aligned),
                            c.c_int64(0),
                            c.cast(c.byref(wfx), c.c_void_p),
                            c.c_void_p(0),
                        )
                        if hr2 < 0:
                            return f"fail init_aligned hr=0x{hr2 & 0xFFFFFFFF:x}"
                        time.sleep(hold_seconds)
                        return f"ok aligned_dur={aligned} held={round(hold_seconds * 1000)}ms"
                if hr < 0:
                    return f"fail hr=0x{hr & 0xFFFFFFFF:x}"
                time.sleep(hold_seconds)
                return f"ok hr=0x{hr & 0xFFFFFFFF:x} held={round(hold_seconds * 1000)}ms"
    return "fail no_airpods_endpoint"


def sample_gsmtc(manager) -> tuple[str, str]:
    try:
        current = manager.get_current_session()
        cur_status = _GSMTC_STATUS.get(int(current.get_playback_info().playback_status), "other") if current else "none"
    except Exception:
        cur_status = "err"
    try:
        sessions = list(manager.get_sessions())
        statuses = sorted(_GSMTC_STATUS.get(int(s.get_playback_info().playback_status), "other") for s in sessions)
        summary = f"{len(sessions)}:" + (",".join(statuses) if statuses else "none")
    except Exception:
        summary = "err"
    return cur_status, summary


class LogTailer:
    def __init__(self, path: Path):
        self.path = path
        self.pos = 0
        self.partial = ""
        try:
            self.pos = path.stat().st_size
        except OSError:
            self.pos = 0

    def poll(self) -> list[str]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self.pos:
            self.pos = 0
            self.partial = ""
        if size == self.pos:
            return []
        out = []
        try:
            with self.path.open("r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self.pos)
                chunk = fh.read()
                self.pos = fh.tell()
        except OSError:
            return []
        text = self.partial + chunk
        lines = text.splitlines(keepends=True)
        self.partial = ""
        for item in lines:
            if not item.endswith(("\n", "\r")):
                self.partial = item
                break
            stripped = item.strip()
            if stripped and keep_service_line(stripped):
                out.append(redact(stripped))
        return out


async def run(args: argparse.Namespace) -> int:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    args.out.parent.mkdir(parents=True, exist_ok=True)
    tailer = LogTailer(args.log)
    manager = await asyncio.wait_for(Manager.request_async(), 4)
    seconds = args.seconds if args.seconds > 0 else (6.0 if args.wake_test else 0.0)
    started = time.monotonic()
    deadline = started + seconds if seconds > 0 else None
    wake_done = False
    last_discrete = None
    last_peak_emit = 0.0

    with args.out.open("w", encoding="utf-8", errors="replace") as out_fh:
        def emit(kind: str, msg: str) -> None:
            rel = time.monotonic() - started
            ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            line = f"{ts} +{rel:6.2f}s {kind:<5} {msg}"
            print(line, flush=True)
            out_fh.write(line + "\n")
            out_fh.flush()

        mode = "wake-test" if args.wake_test else "read-only"
        emit(
            "INFO",
            f"diag started ({mode}) svc_sha8={service_hash_prefix(DEFAULT_SVC_EXE)} "
            f"interval={args.interval}s out={args.out.name} (Ctrl+C to stop)",
        )
        while deadline is None or time.monotonic() < deadline:
            for svc_line in tailer.poll():
                emit("SVC", svc_line)
            if args.wake_test and not wake_done and time.monotonic() - started >= 1.0:
                wake_done = True
                try:
                    result = wake_airpods_wasapi()
                except Exception as exc:
                    result = f"fail {type(exc).__name__}"
                emit("WAKE", result)
            try:
                wasapi = sample_wasapi()
            except Exception as exc:
                wasapi = dict(
                    def_label=f"err:{type(exc).__name__}",
                    vol=-1,
                    muted=False,
                    active=0,
                    inactive=0,
                    muted_clients=0,
                    peak=0.0,
                    peak_on=False,
                    mic=0,
                )
            cur_gsmtc, all_gsmtc = sample_gsmtc(manager)
            discrete = (
                wasapi["def_label"],
                wasapi["vol"],
                wasapi["muted"],
                wasapi["active"],
                wasapi["inactive"],
                wasapi["muted_clients"],
                wasapi["peak_on"],
                wasapi["mic"],
                cur_gsmtc,
                all_gsmtc,
            )
            now = time.monotonic()
            should_emit = discrete != last_discrete or (wasapi["peak_on"] and now - last_peak_emit >= 2.0)
            if should_emit:
                emit(
                    "STATE",
                    f"def={wasapi['def_label']} vol={wasapi['vol']}% muted={int(wasapi['muted'])} "
                    f"active={wasapi['active']} inactive={wasapi['inactive']} muted_c={wasapi['muted_clients']} "
                    f"peak={wasapi['peak']:.3f} mic={wasapi['mic']} cur={cur_gsmtc} gsmtc={all_gsmtc}",
                )
                last_discrete = discrete
                last_peak_emit = now
            await asyncio.sleep(args.interval)
        emit("INFO", "diag finished")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only AirPods smart-switch diagnostic listener")
    parser.add_argument("--seconds", type=float, default=0.0, help="Stop after N seconds (0 = until Ctrl+C)")
    parser.add_argument("--interval", type=float, default=0.2, help="WASAPI/GSMTC poll interval in seconds")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output log file path")
    parser.add_argument("--log", type=Path, default=DEFAULT_SVC_LOG, help="PodDeskBluetooth service.log path")
    parser.add_argument(
        "--wake-test",
        action="store_true",
        help="Opt-in: after 1s, hold a silent 150ms WASAPI exclusive client on AirPods to test waking BthA2dp",
    )
    args = parser.parse_args()

    import winrt.runtime as runtime

    runtime.init_apartment(runtime.MTA)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nStopped by user.", flush=True)
        return 0
    finally:
        runtime.uninit_apartment()


if __name__ == "__main__":
    raise SystemExit(main())
