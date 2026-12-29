from pathlib import Path

import pytest

from poddesk.drop import Drop, _result


@pytest.fixture
def rig(tmp_path):
    events, sent = [], []
    worker = Drop("airdrop", str(tmp_path), events.append)
    worker._write = sent.append
    file = tmp_path / "文 件.txt"
    file.write_text("poddesk", encoding="utf-8")
    return worker, events, sent, [str(file)]


def test_target_change_cannot_redirect_and_job_does_not_replay(rig):
    worker, events, sent, files = rig
    peer = dict(event="peer", id="original", name="iPhone")
    worker._frame(peer)
    assert not worker._targets
    worker._frame(peer | {"targetId": "airdrop:first"})
    first = events[-1]["key"]
    worker._frame(peer | {"targetId": "airdrop:second"})
    second = events[-1]["key"]
    assert events[-2] == {"event": "gone", "key": first}
    with pytest.raises(ValueError):
        worker.send("s", first, files)
    assert sent == []
    worker.send("s", second, files)
    with pytest.raises(ValueError):
        worker.send("s", second, files)
    assert len(sent) == 1
    assert sent[0]["peer"] == "airdrop:second" and sent[0]["files"] == files
    worker._frame(dict(event="link", up=False))
    with pytest.raises(ValueError):
        worker.send("next", second, files)
    reply = dict(event="send", state="failed", reason="unconfirmed", done=7, total=7, id=sent[0]["id"])
    worker._frame(reply)
    worker._frame(reply | dict(state="sent", reason=""))
    assert events[-1]["phase"] == "unconfirmed"
    assert events[-1]["key"] == "s"
    with pytest.raises(ValueError):
        worker.cancel("s")


def test_no_inbound_auto_accept_and_late_cancel_after_commit(rig):
    worker, events, sent, files = rig
    ask = dict(event="asked", waits=True, id="r1", sender="A\u202eB", files=[{"name": "info.pdf"}])
    worker._frame(ask)
    worker._frame(ask)
    assert len(events) == 1 and events[0]["name"] == "AB" and sent == []
    key = events[0]["key"]
    worker.answer(key, True)
    with pytest.raises(ValueError):
        worker.answer(key, True)
    worker._frame(dict(event="incoming", id="r1", done=17, total=17))
    assert events[-1]["phase"] == "receiving"
    worker.cancel(key)
    assert sent == [dict(do="answer", id="r1", accept=True), dict(do="cancel", id="r1")]
    worker._frame(dict(event="stored", id="r1", names=["info.pdf"]))
    worker._frame(dict(event="lost", id="r1", reason="cancelled"))
    assert events[-1]["phase"] == "stored" and events[-1]["key"] == key
    worker._frame(ask | {"id": "r2"})
    expired_key = events[-1]["key"]
    worker._frame(dict(event="answered", id="r2", how="expired"))
    assert events[-1] == dict(event="expired", key=expired_key)
    with pytest.raises(ValueError):
        worker.answer(expired_key, True)


@pytest.mark.parametrize("state,extra,phase", [
    ("sent", {"confirmed": False}, "unconfirmed"),
    ("sent", {"allFilesSent": False}, "partial"),
    ("sent", {"confirmed": True}, "sent"),
    ("finishing", {}, "finishing"),
    ("failed", {"reason": "cancelled"}, "cancelled"),
    ("failed", {"reason": "receiver_changed"}, "failed"),
    ("failed", {"reason": "C:/private/file"}, "failed"),
    ("refused", {}, "declined"),
])
def test_receipt_mapping(state, extra, phase):
    value, reason = _result({"state": state, "done": 10, "total": 10, **extra})
    assert value == phase and "private" not in reason


def test_localsend_inbound_and_pinned_outbound(rig):
    worker, events, sent, files = rig
    worker.protocol = "localsend"
    worker._frame(dict(event="peer", id="ls:first", name="Pad", pinnedTls=False))
    assert not worker._targets
    worker._frame(dict(event="peer", id="ls:second", name="Pad", pinnedTls=True))
    worker.send("job", events[-1]["key"], files)
    assert sent[0]["peer"] == "pinned:ls:second"
    worker._frame(dict(event="asked", id="lsr:1", waits=True, sender="Pad", files=[{"name": "1"}]))
    worker.answer(events[-1]["key"], False)
    worker._frame(dict(event="lost", id="lsr:1", reason="declined"))
    assert events[-1]["phase"] == "declined"
    assert "--take-all" not in worker._args(Path(files[0]).parent)
    assert "--data" in worker._args(Path(files[0]).parent)


def test_legacy_localsend_revoke_and_same_name_rediscovery(rig):
    worker, events, sent, files = rig
    worker.protocol = "localsend"
    event = dict(event="peer", id="ls:abc", name="同名手机")
    worker._frame(event)
    a = events[-1]["key"]
    worker._frame(dict(event="peer_gone", id="ls:abc"))
    worker._frame(event)
    b = events[-1]["key"]
    assert a != b
    with pytest.raises(ValueError):
        worker.send("job", a, files)
    worker.send("job", b, files)
    assert len(sent) == 1 and sent[0]["peer"] == "ls:abc"


def test_incompatible_auto_accept_and_unknown_frames(rig):
    worker, events, sent, _ = rig
    with pytest.raises(ValueError):
        worker._frame(dict(event="ready", ask=False))
    with pytest.raises(ValueError):
        worker._frame(dict(event="asked", waits=False, id="r3"))
    worker._frame(dict(event="stored", id="other"))
    worker._frame(dict(event="send", state="sent", id="other"))
    assert events == sent == []


def test_original_client_conflict_or_missing_engine_do_not_launch(monkeypatch, rig):
    worker, *_ = rig
    from poddesk import drop

    monkeypatch.setattr(drop, "ENGINE", worker.folder / "missing.exe")
    with pytest.raises(ValueError, match="安装"):
        worker.start()
    monkeypatch.setattr(drop, "ENGINE", worker.folder / "placeholder.exe")
    drop.ENGINE.touch()
    proc = type("Fake", (), {"info": {"name": "NekoDrop.exe"}})
    monkeypatch.setattr(drop.psutil, "process_iter", lambda _: [proc])
    with pytest.raises(ValueError, match="退出"):
        worker.start()
    assert worker._proc is None


def test_engine_is_pinned_to_app_and_tampering_blocks_launch(monkeypatch, rig, tmp_path):
    from poddesk import drop, engine
    assert engine.ENGINE == Path(__file__).resolve().parents[1] / "transfer" / "nekodrop-engine.exe"
    bad = tmp_path / "nekodrop-engine.exe"
    bad.write_bytes(b"changed")
    worker = rig[0]
    monkeypatch.setattr(drop, "ENGINE", bad)
    monkeypatch.setattr(worker, "_profile", lambda: tmp_path / "profile")
    monkeypatch.setattr(drop.psutil, "process_iter", lambda _: [])
    monkeypatch.setattr(drop.subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected launch"))
    with pytest.raises(ValueError, match="校验失败"):
        worker.start()


def test_awdl_events_are_independent_of_display_text(rig):
    worker, events, *_ = rig
    for frame in [dict(event="ready", ask=True), dict(event="link", up="false"),
                  dict(event="link", up=True), dict(event="link", up=False)]:
        worker._frame(frame)
    assert [e["state"] for e in events if e["event"] == "awdl"] == ["ready", "up", "down"]
