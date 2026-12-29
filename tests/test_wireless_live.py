"""Opt-in on a migrated machine. Briefly advertise AirDrop and scan, never join a network."""
import os
from pathlib import Path
import subprocess
import threading
import time

import psutil
import pytest

from poddesk import radio, wifi
from poddesk.drop import Drop


@pytest.mark.skipif(os.environ.get("PODDESK_TEST_WIRELESS") != "1",
                    reason="requires deployed PodDesk Wireless and permission to advertise AirDrop")
def test_live_concurrent_scan_and_receiver(tmp_path):
    previous = psutil.win_service_get("NekoDropService")
    assert previous.status() == "stopped" and previous.start_type() == "disabled"
    service = Path(os.environ["ProgramFiles"]) / "PodDeskWireless" / "poddesk-wireless.exe"
    status = subprocess.check_output([service, "--status"], timeout=15)
    if not status.startswith(b"station TAP: poddesk "):
        pytest.fail("The wireless service could not find the poddesk TAP adapter")
    provider = wifi.select_provider()
    assert isinstance(provider, wifi.Concurrent)
    with radio.service_pipe(provider.pid) as (_, _, state):
        count = len(state["known"])
        assert not state.get("ssid"), "run on Ethernet with Wi-Fi idle"
    states = []
    def receive(event):
        if event["event"] == "awdl":
            states.append(event["state"])

    drop = Drop("airdrop", str(tmp_path), receive)
    try:
        drop.start()
        def listening():
            return any(c.status == psutil.CONN_LISTEN
                       for c in psutil.Process(drop._proc.pid).net_connections("tcp6"))

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if "ready" in states and states[-1] == "up" and listening():
                break
            time.sleep(0.15)
        else:
            pytest.fail("AWDL listener was not ready")
        current, rows = provider.run("scan", None, "", None, threading.Event())
        assert current is None and rows
        assert states[-1] == "up" and listening()
        with radio.service_pipe(provider.pid) as (_, _, after):
            assert wifi.Concurrent.available(after)
            assert len(after["known"]) >= count
    finally:
        drop.close()
