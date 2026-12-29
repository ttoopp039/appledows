import asyncio
from types import SimpleNamespace

import pytest

from poddesk.core import Desk, empty_pods
from poddesk.media import Policy


class Fake:
    def __init__(self, m, folder, emit):
        self.emit = emit
        self.sent = []
        self.answers = []
        self.modes = []

    def start(self):
        pass

    def close(self):
        pass

    def send(self, *args):
        self.sent.append(args)

    def set_mode(self, *args):
        self.modes.append(args)

    def answer(self, *args):
        self.answers.append(args)


@pytest.fixture
def model(tmp_path):
    events = []
    desk = Desk(tmp_path, lambda *args: events.append(args), factory=Fake)
    for m in ("airdrop", "ear", "localsend"):
        desk.dispatch(dict(op="toggle", module=m, enabled=True))
    def event(m="airdrop", **e):
        desk.receive(m, desk.generations[m], e)
    desk.ev = event
    event(event="peer", key="p", name="客厅")
    path = tmp_path / "测试.txt"
    path.write_bytes(b"test")
    desk.dispatch(dict(op="stage", paths=[str(path)]))
    desk.path = path
    desk.cmd = dict(op="send", batch_rev=desk.batch, target=next(iter(desk.targets)))
    yield desk
    desk.close()


def test_stage_only_changed_files_and_target(model):
    m = model
    sender = m.players["airdrop"]
    m.path.write_bytes(b"changed")
    m.dispatch(m.cmd)
    assert not sender.sent and m.files
    assert "更改" in m.notice
    m.dispatch(dict(op="clear"))
    m.dispatch(dict(op="stage", paths=[str(m.path)]))
    m.dispatch(m.cmd)
    assert not sender.sent and "批次" in m.notice
    m.ev(event="gone", key="p")
    m.ev(event="peer", key="p", name="客厅")
    m.dispatch(m.cmd | {"batch_rev": m.batch})
    assert not sender.sent and m.files
    assert "目标" in m.notice


def test_confirm_once_lease_cancelled_late_and_receipt(model):
    m = model
    sender = m.players["airdrop"]
    m.dispatch(m.cmd | {"id": "one"})
    m.dispatch(m.cmd | {"id": "one"})
    m.dispatch(m.cmd)
    assert len(sender.sent) == 1
    raw = sender.sent[0][0]
    with pytest.raises(PermissionError):
        m.path.write_bytes(b"overwritten")
    m.ev(event="job", key=raw, phase="finishing", done=4, total=4)
    m.ev(event="job", key=raw, phase="sending", done=1)
    assert m.view()["jobs"][0]["phase"] == "finishing"
    m.ev(event="job", key=raw, phase="failed", reason="unconfirmed")
    m.ev(event="job", key=raw, phase="sent")
    assert m.view()["jobs"][0]["phase"] == "unconfirmed"
    assert not m.leases
    m.path.write_bytes(b"done")


def test_ear_worker_restart_during_send_is_independent(model):
    m = model
    m.dispatch(m.cmd)
    job = m.players["airdrop"].sent[0][0]
    old = m.generations["ear"]
    m.ev("ear", event="stopped", detail="耳机断开")
    m.dispatch(dict(op="toggle", module="ear", enabled=True))
    p = empty_pods() | dict(source="aap", link="ready", epoch="new", allowed=["anc"])
    m.ev("ear", event="pods", pods=p)
    m.receive("ear", old, dict(event="pods", pods=p | {"epoch": "old"}))
    m.dispatch(dict(op="mode", epoch="old", mode="anc"))
    assert not m.players["ear"].modes
    m.dispatch(dict(op="mode", epoch="new", mode="anc"))
    assert m.players["ear"].modes == [("new", "anc")]
    assert m.pods["pending"] == "anc" and not m.pods["reported"]
    m.ev(event="job", key=job, phase="sent")
    assert m.view()["jobs"][0]["phase"] == "sent"


def test_receipt_is_authoritative_and_offer_keys_expire(model):
    m = model
    for protocol in ("airdrop", "localsend"):
        m.ev(protocol, event="offer", name="same", key="rx", summary="one file")
    first, second = m.offers
    answer = dict(op="answer", offer=first, accept=True)
    m.dispatch(answer)
    m.dispatch(answer)
    assert m.players["airdrop"].answers == [("rx", True)]
    assert second in m.offers and not m.players["localsend"].answers
    m.ev(event="job", key="rx", phase="sent")
    assert m.active()
    m.ev(event="job", key="rx", phase="stored")
    m.ev(event="job", key="rx", phase="cancelled")
    assert m.view()["jobs"][0]["phase"] == "stored"
    m.ev("localsend", event="expired", key="rx")
    assert not m.offers


def test_exiting_demo_never_reuses_simulated_targets(model):
    m = model
    m.dispatch(dict(op="demo", enabled=True))
    demo_gen = m.generations["airdrop"]
    m.dispatch(dict(op="demo", enabled=False))
    m.receive("airdrop", demo_gen, dict(event="peer", name="fake", key="p"))
    assert not m.targets and not m.files and not m.jobs and not m.players


def test_lost_worker_no_auto_replay(model):
    m = model
    m.dispatch(m.cmd)
    m.dispatch(dict(op="demo", enabled=True))
    assert not m.demo
    m.ev(event="stopped", detail="unexpected exit")
    assert m.view()["jobs"][0]["phase"] == "interrupted" and not m.leases
    m.dispatch(dict(op="toggle", module="airdrop", enabled=True))
    assert not m.players["airdrop"].sent


def test_radio_wake_is_never_implicit_and_demo_isolated(model, monkeypatch):
    from poddesk import radio
    calls = []
    monkeypatch.setattr(radio.Radio, "wake", lambda self: calls.append("wake"))
    model.ev(event="awdl", state="ready")
    model.tick()
    assert not calls
    model.dispatch(dict(op="wake"))
    assert calls == ["wake"]
    model.dispatch(dict(op="demo", enabled=True))
    model.dispatch(dict(op="wake"))
    assert calls == ["wake"] and model.radio is None


@pytest.mark.parametrize("condition", [
    "waiting", "linked", "disabled", "stale", "suspended", "offer", "active", "error", "late_ready",
])
def test_authorized_airdrop_only_wakes_once(model, monkeypatch, condition):
    from poddesk import radio
    now = [0.0]
    calls = []
    model.now = lambda: now[0]

    def wake(self):
        calls.append(now[0])
        if condition == "error":
            raise ValueError("模拟服务缺失")
        return True

    monkeypatch.setattr(radio.Radio, "wake", wake)
    model.dispatch(dict(op="toggle", module="airdrop", enabled=False))
    model.dispatch(dict(op="toggle", module="airdrop", enabled=True, allow_wake=True))
    gen = model.generations["airdrop"]
    if condition == "late_ready":
        now[0] = 12
    model.ev(event="awdl", state="ready")
    model.tick()
    assert not calls
    if condition == "linked":
        model.ev(event="awdl", state="up")
    elif condition in ("disabled", "stale"):
        model.dispatch(dict(op="toggle", module="airdrop", enabled=False))
        if condition == "stale":
            model.dispatch(dict(op="toggle", module="airdrop", enabled=True))
            model.receive("airdrop", gen, dict(event="awdl", state="ready"))
    elif condition == "offer":
        model.ev("localsend", event="offer", key="busy", name="test", summary="test")
    elif condition == "active":
        model.ev("localsend", event="peer", key="busy", name="test")
        model.dispatch(model.cmd | dict(target=next(iter(model.targets))))
        assert model.active("localsend")
    now[0] += 20 if condition == "suspended" else 2
    model.tick()
    if condition == "waiting":
        assert model.awdl == "waiting" and not model.view()["can_wake"]
        model.dispatch(dict(op="wake"))
    if condition == "error":
        assert model.status["airdrop"] == "模拟服务缺失"
    now[0] += 20
    model.tick()
    model.tick()
    assert calls == ([2] if condition in ("waiting", "error") else [])
    assert "localsend" in model.players and "ear" in model.players
    if condition in ("waiting", "error", "linked"):
        model.ev(event="awdl", state="up")
        assert model.awdl == "linked" and not model.view()["can_wake"]
        model.ev(event="awdl", state="down")
        assert model.view()["can_wake"]
        model.tick()
        assert len(calls) <= 1


def test_disabled_service_blocks_retries_but_accepts_real_link(model, monkeypatch):
    from poddesk import radio
    calls = []

    def unavailable():
        calls.append(1)
        raise radio.ServiceUnavailable("无线服务已禁用")

    monkeypatch.setattr(radio, "_pid", unavailable)
    model.ev(event="awdl", state="ready")
    model.dispatch(dict(op="wake"))
    assert model.awdl == "blocked" and not model.view()["can_wake"]
    assert "已禁用" in model.status["airdrop"]
    model.dispatch(dict(op="wake"))
    model.tick()
    assert calls == [1] and "localsend" in model.players and "ear" in model.players
    model.ev(event="awdl", state="up")
    assert model.awdl == "linked"


def test_wifi_change_cannot_interrupt_transfers(model):
    model.dispatch(model.cmd)
    model.dispatch(dict(op="wifi", action="disconnect", key="old"))
    assert model.wifi_session is None and "投送" in model.notice


def test_airdrop_renewal_and_always_reuse_worker(model):
    now = [1.]
    model.now = lambda: now[0]
    worker = model.players["airdrop"]
    model.dispatch(dict(op="airdrop", mode="15min"))
    now[0] += 899.5
    model.tick()
    assert model.view()["airdrop_seconds"] == 1
    model.dispatch(dict(op="airdrop", mode="15min"))
    assert model.view()["airdrop_seconds"] == 900
    now[0] += 5
    model.dispatch(dict(op="airdrop", mode="always"))
    now[0] += 1800
    model.tick()
    assert model.players["airdrop"] is worker
    assert model.view()["airdrop_mode"] == "always" and model.view()["airdrop_seconds"] is None
    model.dispatch(dict(op="airdrop", mode="off"))
    assert "airdrop" not in model.players and not model.targets


@pytest.mark.parametrize("timed", [True, False])
def test_airdrop_close_keeps_inflight_only(model, timed):
    now = [2.]
    model.now = lambda: now[0]
    model.dispatch(dict(op="airdrop", mode="15min"))
    worker = model.players["airdrop"]
    model.dispatch(model.cmd)
    raw = worker.sent[0][0]
    model.ev(event="offer", key="old", name="test", summary="pending")
    model.ev("localsend", event="offer", key="other", name="local", summary="pending")
    if timed:
        now[0] += 900
        model.tick()
    else:
        model.dispatch(dict(op="airdrop", mode="off"))
    assert model.active("airdrop") and model.leases and not model.view()["targets"]
    model.ev(event="offer", key="new", name="test", summary="late")
    assert worker.answers == [("old", False), ("new", False)]
    assert [o["protocol"] for o in model.view()["offers"]] == ["localsend"]
    model.ev(event="job", key=raw, phase="sent")
    assert model.view()["jobs"][0]["phase"] == "sent" and not model.leases
    assert "airdrop" not in model.players and model.view()["airdrop_mode"] == "off"


def test_airdrop_deadline_precedes_queued_accept_and_resets_on_restart(model):
    now = [3.]
    model.now = lambda: now[0]
    worker = model.players["airdrop"]
    model.dispatch(dict(op="airdrop", mode="15min"))
    model.ev(event="offer", key="old", name="test", summary="pending")
    now[0] += 900
    model.dispatch(dict(op="answer", offer=next(iter(model.offers)), accept=True))
    assert not model.offers and not worker.answers and "airdrop" not in model.players
    model.dispatch(dict(op="airdrop", mode="15min"))
    model.ev(event="stopped", detail="模拟掉线")
    assert model.view()["airdrop_mode"] == "off" and model.view()["airdrop_seconds"] is None


class Player:
    def __init__(self, playing=True):
        self.state = 4 if playing else 5
        self.commands = []

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.state, controls=SimpleNamespace(
            is_play_enabled=True, is_pause_enabled=True))

    async def try_pause_async(self):
        self.commands.append("pause")
        self.state = 5
        return True

    async def try_play_async(self):
        self.commands.append("play")
        self.state = 4
        return True


@pytest.mark.parametrize("case", ["normal", "manual", "different", "expired", "unknown", "intervening"])
def test_resume_only_what_we_paused(case):
    player, other, policy = Player(case != "manual"), Player(False), Policy()
    def step(ears, now, p=player):
        asyncio.run(policy.observe(ears, p, now, lambda: True))
    step(True, 0)
    step(False, 1)
    if case == "different":
        step(False, 3, other)
    if case == "unknown":
        step(None, 4)
    if case == "intervening":
        player.state = 4
        step(False, 4)
        player.state = 5
    step(True, 25 if case == "expired" else 6)
    assert player.commands == (["pause", "play"] if case == "normal" else [] if case == "manual" else ["pause"])
    assert not other.commands
