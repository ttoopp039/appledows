//! One policy per live AAP epoch. Time comes from the ear worker's monotonic clock.
#[cfg(test)]
mod tests {
    use super::*;
    const PC: Address = [1; 6];
    const PHONE: Address = [2; 6];
    fn priority() -> Options {
        Options {
            claim: false,
            release: false,
            disconnect: false,
            pause_other: true,
            ..Options::default()
        }
    }

    #[test]
    fn fresh_pc_media_over_phone_only_once_even_with_no_general_auto_claim() {
        let mut p = Policy::default();
        let r = phone();
        let mut run = |t, on| p.step(t, PC, &r, sample(on), priority(), "");
        assert_eq!(run(0., true), ""); // already playing when enabled
        assert_eq!(run(2., true), "");
        assert_eq!(run(2.1, false), "");
        assert_eq!(run(2.4, true), "");
        assert_eq!(run(2.5, true), "");
        assert_eq!(run(2.7, true), "claim");
        assert_eq!(run(8., true), "");
        assert_eq!(run(12., true), "");
    }

    #[test]
    fn fresh_phone_media_pauses_once_even_without_auto_release() {
        for local_owner in [true, false] {
            let mut p = Policy::default();
            let mut r = phone();
            r.owns = Some(local_owner);
            r.source = Some((PC, 2));
            let mut run = |t, r: &Reports| p.step(t, PC, r, sample(true), priority(), "");
            assert_eq!(run(0., &r), "");
            r.streaming = Some((PHONE, true));
            r.stream_starts += 1;
            assert_eq!(run(1., &r), if local_owner { "release" } else { "pause" });
            r.receive(&[4, 0, 4, 0, 14, 0, 2, 2, 2, 2, 2, 2, 2]);
            assert_eq!(run(1.1, &r), "");
            assert_eq!(run(7., &r), "");
        }
    }

    #[test]
    fn media_priority_needs_two_devices_live_reports_and_application_audio() {
        for case in 0..8 {
            let mut p = Policy::default();
            let mut r = phone();
            let mut a = sample(true);
            p.step(0., PC, &r, sample(false), priority(), "");
            match case {
                0 => a.media = false,
                1 => a.active = false,
                2 => a.call = true,
                3 => a.worn = false,
                4 => r.devices.push([3; 6]),
                5 => r.source = Some((PHONE, 1)),
                6 => a.target = false,
                _ => {
                    r.owns = None;
                    r.source = Some((PC, 0));
                }
            }
            for t in 1..4 {
                assert_eq!(p.step(t as f64, PC, &r, a, priority(), ""), "");
            }
            assert_eq!(p.step(5., PC, &phone(), sample(true), priority(), ""), "");
        }
    }

    fn phone() -> Reports {
        Reports {
            devices: vec![PC, PHONE],
            owns: Some(false),
            source: Some((PHONE, 2)),
            ..Default::default()
        }
    }
    fn sample(on: bool) -> Audio {
        Audio {
            active: on,
            media: on,
            busy: on,
            call: false,
            target: true,
            worn: true,
            muted: false,
        }
    }
    #[test]
    fn phone_takes_over_once_and_old_pc_audio_cannot_claim_back() {
        let mut p = Policy::default();
        let mut r = phone();
        r.source = Some((PC, 2));
        r.owns = Some(true);
        let mut run = |t, r: &Reports| p.step(t, PC, r, sample(true), Options::default(), "");
        assert_eq!(run(0., &r), "");
        r.receive(&[4, 0, 4, 0, 14, 0, 2, 2, 2, 2, 2, 2, 2]);
        assert_eq!(run(1., &r), "release");
        r.receive(&[4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
        assert_eq!(run(1.5, &r), "confirmed");
        for t in 2..20 {
            assert_eq!(run(t as f64, &r), "");
        }
    }

    #[test]
    fn local_pause_or_mute_returns_audio_without_a_second_phone_event() {
        for muted in [false, true] {
            let mut p = Policy::default();
            let mut r = phone();
            r.owns = Some(true);
            r.source = Some((PC, 2));
            let mut run = |t, a| p.step(t, PC, &r, a, priority(), "");
            let mut quiet = sample(muted);
            quiet.muted = muted;
            quiet.active = false;
            quiet.busy = true;
            assert_eq!(run(0., sample(true)), "");
            assert_eq!(run(1., quiet), "");
            assert_eq!(run(2., sample(true)), ""); // cancelled short gap
            assert_eq!(run(3., quiet), "");
            assert_eq!(run(4.3, quiet), "return_audio");
            assert_eq!(run(5., quiet), "");
            assert_eq!(run(6., quiet), "return_audio"); // one retry without an ACK
            for t in 7..20 {
                assert_eq!(run(t as f64, quiet), "");
            }
        }
    }

    #[test]
    fn idle_retry_is_cancelled_permanently_when_context_changes() {
        for case in 0..9 {
            let mut p = Policy::default();
            let mut r = phone();
            r.source = Some((PC, 2));
            r.owns = Some(true);
            let mut run = |t, a, reports: &Reports, opt| p.step(t, PC, reports, a, opt, "");
            run(0., sample(true), &r, priority());
            run(1., sample(false), &r, priority());
            assert_eq!(run(2.3, sample(false), &r, priority()), "return_audio");
            let mut next = r.clone();
            let mut a = sample(false);
            let mut opt = priority();
            match case {
                0 => a.call = true,
                1 => a.worn = false,
                2 => a.target = false,
                3 => a = sample(true),
                4 => next.source = Some((PHONE, 2)),
                5 => next.devices[1] = [3; 6],
                6 => opt.pause_other = false,
                7 => next.source = Some((PHONE, 1)),
                _ => next.ownership_seq += 1,
            }
            assert_eq!(run(3., a, &next, opt), "");
            for t in [4., 5., 6., 7.] {
                assert_eq!(run(t, sample(false), &r, priority()), "");
            }
        }
    }

    #[test]
    fn return_requires_the_same_playback_context_and_real_stop() {
        for case in 0..9 {
            let mut p = Policy::default();
            let mut r = phone();
            r.owns = Some(true);
            r.source = Some((PC, 2));
            let mut start = sample(true);
            if case == 0 {
                start.media = false;
            } // single short sound
            p.step(0., PC, &r, start, priority(), "");
            let mut a = sample(false);
            let mut opt = priority();
            match case {
                1 => {
                    a.media = true;
                    a.busy = true;
                } // silent scene
                2 => a.call = true,
                3 => a.worn = false,
                4 => r.devices.push([3; 6]),
                5 => r.devices[1] = [4; 6],
                6 => a.target = false,
                7 => {
                    r.owns = None;
                    r.source = None;
                }
                8 => opt.pause_other = false,
                _ => {}
            }
            for t in 1..10 {
                assert_eq!(p.step(t as f64, PC, &r, a, opt, ""), "");
            }
        }
    }

    #[test]
    fn notifications_meetings_unworn_and_calls_do_not_arm() {
        for reason in 0..5 {
            let mut p = Policy::default();
            let mut r = phone();
            let mut a = sample(true);
            p.step(0., PC, &r, sample(false), Options::default(), "");
            match reason {
                0 => a.call = true,
                1 => a.worn = false,
                2 => r.source = Some((PHONE, 1)),
                3 => a.target = false,
                _ => r.source = None,
            }
            for t in 2..8 {
                assert_eq!(p.step(t as f64, PC, &r, a, Options::default(), ""), "");
            }
            assert_eq!(
                p.step(8., PC, &phone(), sample(true), Options::default(), ""),
                ""
            );
            assert_eq!(
                p.step(11., PC, &phone(), sample(true), Options::default(), ""),
                ""
            );
        }
        let mut p = Policy::default();
        for i in 0..30 {
            let mut a = sample(i % 3 != 0);
            a.media = false;
            assert_eq!(
                p.step(i as f64 * 0.25, PC, &phone(), a, Options::default(), ""),
                ""
            );
        }
    }

    #[test]
    fn idle_handoff_precedes_single_physical_disconnect() {
        let mut p = Policy::default();
        let mut r = phone();
        r.owns = Some(true);
        r.source = Some((PC, 0));
        let mut run = |t, r: &Reports| p.step(t, PC, r, sample(false), Options::default(), "");
        assert_eq!(run(0., &r), "");
        assert_eq!(run(6., &r), "release");
        r.receive(&[4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
        assert_eq!(run(6.5, &r), "confirmed");
        assert_eq!(run(8., &r), "");
        assert_eq!(run(98., &r), "disconnect");
        assert_eq!(run(100., &r), "");
    }

    #[test]
    fn call_preempts_pending_claim_but_not_windows_conference() {
        for meeting in [true, false] {
            let mut p = Policy::default();
            let mut r = phone();
            assert_eq!(
                p.step(0., PC, &r, sample(true), Options::default(), "claim"),
                "claim"
            );
            r.owns = Some(true);
            r.receive(&[4, 0, 4, 0, 14, 0, 2, 2, 2, 2, 2, 2, 1]);
            let mut a = sample(true);
            a.call = meeting;
            assert_eq!(
                p.step(1., PC, &r, a, Options::default(), ""),
                if meeting { "" } else { "release" }
            );
        }
    }

    #[test]
    fn manual_release_survives_continuous_video_and_timeout() {
        let mut p = Policy::default();
        let mut r = phone();
        r.owns = Some(true);
        r.source = Some((PC, 2));
        assert_eq!(
            p.step(0., PC, &r, sample(true), Options::default(), "release"),
            "release"
        );
        assert_eq!(p.step(5., PC, &r, sample(true), Options::default(), ""), "");
        assert_eq!(p.error, "ownership_timeout");
        r.owns = Some(false);
        for t in 6..30 {
            assert_eq!(
                p.step(t as f64, PC, &r, sample(true), Options::default(), ""),
                ""
            );
        }
    }

    #[test]
    fn non_gsmtc_paused_player_with_open_wasapi_client_returns_audio_after_delay() {
        // Silent scene WITH active GSMTC media must NOT return audio
        let mut p = Policy::default();
        let mut r = phone();
        r.owns = Some(true);
        r.source = Some((PC, 2));
        let mut playing_no_gsmtc = sample(true);
        playing_no_gsmtc.media = false;
        let mut paused_client_open = sample(false);
        paused_client_open.busy = true;
        // First verify silent scene with GSMTC media=true, busy=true stays held
        p.step(0., PC, &r, sample(true), priority(), "");
        let mut silent_scene = sample(false);
        silent_scene.media = true;
        silent_scene.busy = true;
        for t in 1..10 {
            assert_eq!(p.step(t as f64, PC, &r, silent_scene, priority(), ""), "");
        }
        // Now verify sustained non-GSMTC playback paused with WASAPI client still open DOES return after 2.5s
        let mut p2 = Policy::default();
        assert_eq!(p2.step(0., PC, &r, playing_no_gsmtc, priority(), ""), "");
        assert_eq!(p2.step(1.5, PC, &r, playing_no_gsmtc, priority(), ""), "");
        assert_eq!(p2.step(2., PC, &r, paused_client_open, priority(), ""), "");
        assert_eq!(p2.step(4.4, PC, &r, paused_client_open, priority(), ""), "");
        assert_eq!(p2.step(4.6, PC, &r, paused_client_open, priority(), ""), "return_audio");
    }

    #[test]
    fn voluntary_idle_return_confirmation_uses_short_cooldown_for_fast_looping() {
        let mut p = Policy::default();
        let mut r = phone();
        r.owns = Some(true);
        r.source = Some((PC, 2));
        assert_eq!(p.step(0., PC, &r, sample(true), priority(), ""), "");
        assert_eq!(p.step(1., PC, &r, sample(false), priority(), ""), "");
        assert_eq!(p.step(2.3, PC, &r, sample(false), priority(), ""), "return_audio");
        // AirPods acknowledge voluntary release -> confirmed, short cooldown (<= 3.3s)
        r.receive(&[4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
        assert_eq!(p.step(2.4, PC, &r, sample(false), priority(), ""), "confirmed");
        assert!(p.cooldown <= 3.4, "expected short cooldown, got {}", p.cooldown);
        // PC starts a new video quickly (at 3.0s) and sustains 0.55s -> claims at 3.55s (well before old 5s cooldown)
        assert_eq!(p.step(3.0, PC, &r, sample(true), priority(), ""), "");
        assert_eq!(p.step(3.6, PC, &r, sample(true), priority(), ""), "claim");
    }

    #[test]
    fn dual_host_with_unknown_ownership_claims_releases_and_returns_audio() {
        let mut p = Policy::default();
        let mut r = Reports {
            devices: vec![PC, PHONE],
            owns: None,
            streaming: Some((PHONE, false)),
            source: Some((PC, 0)),
            ..Default::default()
        };
        assert_eq!(p.step(0., PC, &r, sample(false), priority(), ""), "");
        // PC starts playing; source becomes local media without 0x09 0x06 ownership report
        r.source = Some((PC, 2));
        r.starts += 1;
        assert_eq!(p.step(1., PC, &r, sample(true), priority(), ""), "");
        // Phone starts streaming; PC releases cleanly even while owns == None
        r.streaming = Some((PHONE, true));
        r.stream_starts += 1;
        assert_eq!(p.step(2., PC, &r, sample(true), priority(), ""), "release");
        // Phone becomes active source without 0x09 0x06; release confirms
        r.source = Some((PHONE, 2));
        r.starts += 1;
        assert_eq!(p.step(2.5, PC, &r, sample(false), priority(), ""), "confirmed");
        // After cooldown, PC plays again -> claims back
        assert_eq!(p.step(7.5, PC, &r, sample(true), priority(), ""), "");
        assert_eq!(p.step(8.1, PC, &r, sample(true), priority(), ""), "claim");
        // Source flips to PC without 0x09 0x06; claim confirms
        r.source = Some((PC, 2));
        r.starts += 1;
        assert_eq!(p.step(8.5, PC, &r, sample(true), priority(), ""), "confirmed");
        // PC pauses -> returns audio to phone
        assert_eq!(p.step(9.0, PC, &r, sample(false), priority(), ""), "");
        assert_eq!(p.step(10.3, PC, &r, sample(false), priority(), ""), "return_audio");
    }

    #[test]
    fn dynamic_island_ownership_loss_pauses_pc_under_pause_other() {
        let mut p = Policy::default();
        let mut r = phone();
        r.owns = Some(true);
        r.source = Some((PC, 2));
        assert_eq!(p.step(0., PC, &r, sample(true), priority(), ""), "");
        // User taps the iPhone Dynamic Island return button: AirPods send 0x09 0x06 0x00 first
        r.receive(&[4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
        assert_eq!(p.step(1., PC, &r, sample(true), priority(), ""), "pause");
    }

    #[test]
    fn remote_stream_bounce_while_pc_idle_does_not_arm_cooldown() {
        let mut p = Policy::default();
        let mut r = phone();
        // Baseline: phone owns and plays, PC is completely idle.
        assert_eq!(p.step(0., PC, &r, sample(false), priority(), ""), "");
        // Repeated iPhone stream/source updates while PC is idle must not arm a 5s cooldown.
        for t in [1.0, 2.0, 3.0, 4.0] {
            r.stream_starts += 1;
            r.starts += 1;
            assert_eq!(p.step(t, PC, &r, sample(false), priority(), ""), "");
            assert!(
                p.cooldown <= t,
                "expected no cooldown while PC idle at t={t}, got {}",
                p.cooldown
            );
        }
        // Starting PC playback 0.2s later claims immediately after the 0.25s media debounce.
        assert_eq!(p.step(4.2, PC, &r, sample(true), priority(), ""), "");
        assert_eq!(p.step(4.5, PC, &r, sample(true), priority(), ""), "claim");

        // By contrast, when PC IS playing and owns the route, a remote start releases and cools down 5s.
        let mut p2 = Policy::default();
        let mut r2 = phone();
        r2.owns = Some(true);
        r2.source = Some((PC, 2));
        assert_eq!(p2.step(0., PC, &r2, sample(true), priority(), ""), "");
        r2.streaming = Some((PHONE, true));
        r2.stream_starts += 1;
        assert_eq!(p2.step(1.0, PC, &r2, sample(true), priority(), ""), "release");
        assert!(
            p2.cooldown >= 5.9,
            "expected 5s cooldown on real PC takeover, got {}",
            p2.cooldown
        );
    }

    #[test]
    fn a_new_video_can_claim_once_and_needs_confirmation() {
        let mut policy = Policy::default();
        let mut r = phone();
        let mut run =
            |t, on, r: &Reports| policy.step(t, PC, r, sample(on), Options::default(), "");
        assert_eq!(run(0., false, &r), "");
        assert_eq!(run(2., true, &r), "");
        assert_eq!(run(2.1, true, &r), "");
        assert_eq!(run(2.7, true, &r), "claim");
        assert_eq!(run(3., true, &r), "");
        r.receive(&[4, 0, 4, 0, 9, 0, 6, 1, 0, 0, 0]);
        r.source = Some((PC, 2));
        assert_eq!(run(3.5, true, &r), "confirmed");
        assert_eq!(run(4., true, &r), "");
    }
}

use super::*;
use wair_ipc::routing::{Address, Reports};

#[derive(Clone, Copy)]
struct Options {
    pause_other: bool,
    claim: bool,
    release: bool,
    filter: bool,
    disconnect: bool,
    timeout: f64,
}
impl Default for Options {
    fn default() -> Self {
        Self {
            pause_other: false,
            claim: true,
            release: true,
            filter: true,
            disconnect: true,
            timeout: 90.,
        }
    }
}
#[derive(Default, Clone, Copy)]
struct Audio {
    active: bool,
    media: bool,
    busy: bool,
    call: bool,
    target: bool,
    worn: bool,
    muted: bool,
}
/// Observe edges only within the same eligible pair. A baseline after enabling,
/// a meeting, or changing outputs is never a new playback request.
#[derive(Default)]
struct MediaRule {
    peer: Option<Address>,
    playing: bool,
    handled: bool,
    started: Option<f64>,
    audible: Option<f64>,
    stream_starts: u64,
}

impl MediaRule {
    fn observe(
        &mut self,
        now: f64,
        peer: Option<Address>,
        r: &Reports,
        a: Audio,
        source_start: bool,
        cooldown: f64,
    ) -> (bool, bool) {
        let same = peer.is_some() && self.peer == peer;
        let stream_start = self.stream_starts != r.stream_starts;
        let new_local = same && a.media && !self.playing;
        self.stream_starts = r.stream_starts;
        self.playing = a.media;
        self.peer = peer;
        if !same || !a.media {
            self.handled = false;
            self.started = None;
            self.audible = None;
            return (false, false);
        }
        let streaming = r
            .streaming
            .is_some_and(|(sender, on)| Some(sender) == peer && on);
        if source_start || (stream_start && streaming) {
            self.started = None;
            self.audible = None;
            // A host streaming announcement and a source change can describe
            // the same playback. Never retry a failed pause on continuous media.
            return (false, !std::mem::replace(&mut self.handled, true));
        }
        let remote_audio = r.source.is_some_and(|(id, b)| Some(id) == peer && b == 2);
        if new_local && (remote_audio || streaming || r.owns == Some(false)) {
            self.started = Some(now);
        }
        let Some(t) = self.started else {
            return (false, false);
        };
        if now - t > 6. || !(remote_audio || streaming || r.owns == Some(false)) {
            self.started = None;
        } else if !a.active {
            self.audible = None;
        } else if now - *self.audible.get_or_insert(now) >= 0.25 && now >= cooldown {
            self.started = None;
            return (true, false);
        }
        (false, false)
    }
}

/// An already-open phone player may never send another start while Windows
/// owns the route. Return ownership after a confirmed local play/stop cycle.
#[derive(Default)]
struct LocalPlayback {
    peer: Option<Address>,
    had_media: bool,
    started: Option<f64>,
    sustained: bool,
    quiet_since: Option<f64>,
    saw_local_source: bool,
}
impl LocalPlayback {
    fn observe(&mut self, now: f64, peer: Option<Address>, a: Audio) -> bool {
        if peer != self.peer || peer.is_none() {
            *self = Self::default();
        }
        if peer.is_none() {
            return false;
        }
        if a.active {
            self.peer = peer;
            self.had_media |= a.media;
            self.sustained |= now - *self.started.get_or_insert(now) >= 1.2;
            self.quiet_since = None;
            return false;
        }
        // Ignore an idle pair that has never played here and silent scenes
        // with a live, unmuted GSMTC player. Non-GSMTC players that retain the audio client
        // can still return audio once sustained playback stops.
        self.started = None;
        let paused = self.had_media && !a.media;
        if !(self.had_media || self.sustained) || (!a.muted && a.media && a.busy) {
            self.quiet_since = None;
            return false;
        }
        let delay = if paused || a.muted { 1.2 } else { 2.5 };
        now - *self.quiet_since.get_or_insert(now) >= delay
    }
}

struct Pending {
    claim: bool,
    seq: u64,
    starts: u64,
    until: f64,
    manual: bool,
    idle_peer: Option<Address>,
    retry_at: Option<f64>,
}
#[derive(Default)]
pub(crate) struct Policy {
    last: Option<f64>,
    quiet: Option<f64>,
    idle: Option<f64>,
    start: Option<f64>,
    armed: bool,
    pending: Option<Pending>,
    cooldown: f64,
    events: (u64, u64, u64),
    media_rule: MediaRule,
    playback: LocalPlayback,
    error: &'static str,
    detached: bool,
    yielded: bool,
    verify_playback: Option<f64>,
}
impl Policy {
    fn disarm(&mut self) {
        self.armed = false;
        self.start = None;
        self.quiet = None;
    }
    fn request(&mut self, now: f64, r: &Reports, claim: bool, manual: bool) -> &'static str {
        self.disarm();
        self.idle = None;
        self.media_rule.started = None;
        self.playback = LocalPlayback::default();
        self.error = "";
        self.pending = Some(Pending {
            claim,
            seq: r.ownership_seq,
            starts: r.starts,
            until: now + 4.,
            manual,
            idle_peer: None,
            retry_at: None,
        });
        self.cooldown = now + 5.;
        self.yielded = !claim;
        self.verify_playback = None;
        if claim { "claim" } else { "release" }
    }
    fn claim_playing(
        &mut self,
        now: f64,
        r: &Reports,
        pair: Option<Address>,
        a: Audio,
    ) -> &'static str {
        let action = self.request(now, r, true, false);
        // The user may pause before the ownership report reaches the next tick.
        self.playback.observe(now, pair, a);
        action
    }
    fn step(
        &mut self,
        now: f64,
        pc: Address,
        r: &Reports,
        a: Audio,
        opt: Options,
        cmd: &str,
    ) -> &'static str {
        let events = (r.requests + r.stream_starts, r.losses, r.starts);
        let first = self.last.is_none();
        let previous = std::mem::replace(&mut self.events, events);
        let remote = r
            .source
            .is_some_and(|(s, b)| s != pc && r.devices.contains(&s) && b & 3 != 0);
        let remote_call = remote && r.source.is_some_and(|(_, b)| b & 1 != 0);
        let local_call = a.call || r.source.is_some_and(|(s, b)| s == pc && b & 0x21 != 0);
        let lost = !first && previous.1 != events.1;
        let takeover = !first && (previous.0 != events.0 || (remote && previous.2 != events.2));
        let confirming_idle_return = self.pending.as_ref().is_some_and(|p| {
            !p.claim && p.idle_peer.is_some() && r.ownership_seq > p.seq && r.owns == Some(false)
        }) && !takeover
            && !remote_call;
        let pair = if (opt.pause_other || opt.release)
            && cmd.is_empty()
            && !self.detached
            && !local_call
            && a.worn
            && a.target
            && r.devices.len() == 2
            && r.can_claim(pc)
        {
            r.peer(pc)
        } else {
            None
        };
        let peer = pair.filter(|_| opt.pause_other);
        let local_source = r.source == Some((pc, 2));
        let claiming = self.pending.as_ref().is_some_and(|p| p.claim && !p.manual);
        let tracking = pair.filter(|_| {
            !self.yielded
                && !lost
                && !takeover
                && (r.owns == Some(true)
                    || local_source
                    || (pair == self.playback.peer && (claiming || self.playback.saw_local_source)))
        });
        let quiet = self.playback.observe(now, tracking, a);
        // Only an observed PC stream or ownership establishes a route to give back.
        // Preserve that evidence through the terminal idle source report.
        self.playback.saw_local_source |=
            tracking.is_some() && local_source && (a.active || self.playback.had_media);
        let return_peer = tracking.filter(|_| {
            quiet && (r.owns == Some(true) || (!remote && self.playback.saw_local_source))
        });
        let (new_pc, new_phone) = self.media_rule.observe(
            now,
            peer,
            r,
            a,
            remote && previous.2 != events.2,
            self.cooldown,
        );
        let confirming_idle_return = confirming_idle_return && !new_phone;
        self.last = Some(now);
        if self.error == "ownership_timeout"
            && (takeover || new_phone || (r.owns != Some(true) && remote))
        {
            self.error = "";
        }
        if (r.owns == Some(true) || (r.owns.is_none() && local_source))
            && !remote
            && self.pending.is_none()
            && now >= self.cooldown
            && self.error.is_empty()
        {
            self.yielded = false;
        }
        if local_call {
            self.disarm();
            self.idle = None;
            self.pending = None;
            self.verify_playback = None;
            if !cmd.is_empty() {
                self.error = "local_call";
            }
            return "";
        }
        if cmd == "prepare_dual"
            && (!a.worn
                || r.devices != [pc]
                || !r
                    .source
                    .is_some_and(|(id, b)| (id == pc || id == [0; 6]) && b == 0)
                || self.pending.is_some()
                || self.detached)
        {
            self.error = "not_ready";
            return "";
        }
        if matches!(cmd, "disconnect" | "prepare_dual") {
            if a.busy
                || a.active
                || a.media
                || remote_call
                || r.source.is_some_and(|(_, b)| b & 0x21 != 0)
            {
                self.error = "audio_busy";
                return "";
            }
            self.detached = true;
            self.disarm();
            self.pending = None;
            return "disconnect";
        }
        if cmd == "release" {
            return self.request(now, r, false, true);
        }
        if cmd == "claim" {
            if !r.can_claim(pc) || remote_call || !a.worn {
                self.error = if remote_call {
                    "remote_call"
                } else {
                    "not_ready"
                };
                return "";
            }
            if r.owns == Some(true) && !remote {
                self.cooldown = now + 5.;
                self.error = "";
                return "output";
            }
            return self.request(now, r, true, true);
        }
        let local_involved = lost
            || new_phone
            || r.owns == Some(true)
            || local_source
            || self.playback.saw_local_source
            || self.pending.is_some()
            || self.verify_playback.is_some()
            || a.active
            || a.media;
        if (lost && !confirming_idle_return)
            || new_phone
            || remote_call
            || (first && remote && r.owns == Some(true))
            || (takeover && local_involved)
        {
            self.disarm();
            self.verify_playback = None;
            if lost || takeover || new_phone {
                self.media_rule.started = None;
                self.cooldown = now + 5.;
            }
            if self.pending.as_ref().is_some_and(|p| p.claim) {
                self.pending = None;
            }
            if (takeover || new_phone || remote_call || first && remote)
                && (r.owns == Some(true)
                    || (r.owns.is_none() && (local_source || self.playback.saw_local_source)))
                && !self.yielded
                && (opt.release
                    || new_phone
                    || remote_call
                    || (peer.is_some() && takeover && !a.media))
            {
                return self.request(now, r, false, false);
            }
            // The source and ownership reports can be drained together. Queue
            // the pause first, then consume the ownership report on the next tick.
            if new_phone
                && let Some(p) = &mut self.pending
                && p.idle_peer.is_some()
                && p.idle_peer == peer
            {
                p.retry_at = None;
                return "pause";
            }
            if (new_phone
                || (opt.release && (lost || takeover) && a.target && a.busy)
                || (peer.is_some() && lost && !confirming_idle_return && a.target && a.media))
                && self.pending.is_none()
            {
                return "pause";
            }
        }
        if let Some(peer) = return_peer {
            self.request(now, r, false, false);
            if let Some(p) = &mut self.pending {
                p.idle_peer = Some(peer);
                p.retry_at = Some(now + 1.5);
            }
            return "return_audio";
        }
        if let Some(p) = &mut self.pending {
            if p.claim && (!a.worn || !r.can_claim(pc)) {
                self.pending = None;
                self.error = "interrupted";
                return "";
            }
            let confirmed = (r.ownership_seq > p.seq && r.owns == Some(p.claim))
                || (r.owns.is_none()
                    && r.starts > p.starts
                    && if p.claim { local_source } else { remote });
            if confirmed {
                let (claim, manual, idle_return) = (p.claim, p.manual, p.idle_peer.is_some());
                self.pending = None;
                if claim {
                    self.verify_playback = Some(now + 5.);
                    if manual {
                        return "output";
                    }
                    if !a.target {
                        let action = self.request(now, r, false, false);
                        self.error = "output_changed";
                        return action;
                    }
                } else if idle_return {
                    self.cooldown = self.cooldown.min(now + 1.0);
                }
                return "confirmed";
            }
            if now >= p.until {
                self.pending = None;
                self.error = "ownership_timeout";
            } else if let Some(due) = p.retry_at {
                if pair != p.idle_peer
                    || remote
                    || takeover
                    || lost
                    || a.active
                    || (a.media && !a.muted)
                    || p.seq != r.ownership_seq
                {
                    p.retry_at = None;
                } else if now >= due {
                    p.retry_at = None;
                    return "return_audio";
                }
            }
            return "";
        }
        if remote_call || self.detached {
            self.idle = None;
            return "";
        }
        if let Some(deadline) = self.verify_playback {
            if r.source.is_some_and(|(s, b)| s == pc && b & 2 != 0) && a.target && a.active {
                self.verify_playback = None;
            } else if now >= deadline {
                self.verify_playback = None;
                if a.active || a.media {
                    self.error = "playback_unconfirmed";
                    if r.owns == Some(true) && remote {
                        let action = self.request(now, r, false, false);
                        self.error = "playback_unconfirmed";
                        return action;
                    }
                }
            }
        }
        if a.busy || a.media || a.active {
            self.idle = None;
        } else {
            let idle = now - *self.idle.get_or_insert(now);
            let single_idle =
                r.devices == [pc] && r.source.is_some_and(|(_, b)| b == 0) && a.target;
            if opt.disconnect
                && idle >= opt.timeout
                && (r.known(pc) || single_idle)
                && !r.source.is_some_and(|(_, b)| b & 0x21 != 0)
            {
                self.detached = true;
                return "disconnect";
            }
            if opt.release
                && idle >= 6.
                && now >= self.cooldown
                && r.owns == Some(true)
                && r.peer(pc).is_some()
                && !self.yielded
                && r.known(pc)
            {
                return self.request(now, r, false, false);
            }
        }
        if new_pc {
            return self.claim_playing(now, r, pair, a);
        }
        if !a.worn || !a.target || !opt.claim || !r.can_claim(pc) {
            self.disarm();
            return "";
        }
        if !a.active {
            self.start = None;
            if !a.media && now - *self.quiet.get_or_insert(now) >= 1.2 {
                self.armed = true;
            }
            if a.media {
                self.quiet = None;
            }
            return "";
        }
        if self.quiet.take().is_some_and(|t| now - t >= 1.2) {
            self.armed = true;
        }
        if !self.armed {
            return "";
        }
        let duration = now - *self.start.get_or_insert(now);
        let delay = if a.media {
            0.25
        } else if opt.filter {
            2.2
        } else {
            1.2
        };
        if duration >= delay {
            self.disarm();
            if now >= self.cooldown && (r.owns == Some(false) || remote) {
                return self.claim_playing(now, r, pair, a);
            }
        }
        ""
    }
}

#[derive(Default)]
pub(crate) struct Route {
    pc: Option<Address>,
    reports: Reports,
    sco: bool,
    did: bool,
    ordered_idle: bool,
    avdtp_hold: bool,
    roster_v2: bool,
    known_without_owns: bool,
    policy: Policy,
    local: Audio,
}
impl Route {
    pub fn reset(&mut self) {
        self.policy = Policy::default();
        self.local = Audio::default();
    }
    pub fn receive(&mut self, p: &[u8]) {
        if let [4, 0, 4, 0, 17, 0, a, b, c, d, e, f, ..] = p
            && self.pc == Some([*f, *e, *d, *c, *b, *a])
        {
            return;
        }
        self.reports.receive(p);
    }
    pub fn service(&mut self, msg: &[u8]) {
        match msg {
            [0xf4, 1, 0, 7, 0, 3, addr @ ..]
                if addr.len() == 6 && addr != [0; 6] && addr != [255; 6] && self.pc.is_none() =>
            {
                self.pc = addr.try_into().ok();
            }
            [0xf7, 1, 1] => self.did = true,
            [0xf7, 1, 2] if self.pc.is_some() => self.ordered_idle = true,
            [0xf7, 1, 3] if self.pc.is_some() => self.avdtp_hold = true,
            [0xf7, 1, 4] if self.pc.is_some() => self.roster_v2 = true,
            [0xf7, 1, 5] if self.pc.is_some() => self.known_without_owns = true,
            [3, on @ 0..=1] => self.sco = *on == 1,
            [0xf6, 1, 1..=2] => {
                self.policy.error = "service_rejected";
                self.policy.pending = None;
            }
            _ => {}
        }
    }
    pub fn step(
        &mut self,
        now: f64,
        cmd: &str,
        worn: bool,
        (active, media, busy, call, target): (bool, bool, bool, bool, bool),
        (claim, release, filter, disconnect, timeout): (bool, bool, bool, bool, u32),
        pause_other: bool,
        muted: bool,
    ) -> &'static str {
        let Some(pc) = self.pc else { return "" };
        self.local = Audio {
            active: active && !muted,
            muted,
            media,
            busy,
            call: call || self.sco,
            target,
            worn,
        };
        self.policy.step(
            now,
            pc,
            &self.reports,
            self.local,
            Options {
                pause_other,
                claim,
                release,
                filter,
                disconnect,
                timeout: f64::from(timeout.clamp(30, 1800)),
            },
            cmd,
        )
    }
    pub fn view<'py>(&self, py: Python<'py>, now: f64) -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        let r = &self.reports;
        let policy = &self.policy;
        let known = self.pc.is_some_and(|pc| r.known(pc));
        let who = |id: Address| {
            if self.pc == Some(id) {
                "local"
            } else {
                "remote"
            }
        };
        let mut devices = Vec::new();
        if self.pc.is_some() {
            devices.extend(r.devices.iter().copied().map(who));
        }
        let source = match r.source {
            // A single-host link can send 0x0e without ever sending ownership.
            Some((_, b)) if b & 3 == 0 => "idle",
            Some((a, _)) if self.pc.is_some() && r.devices.contains(&a) => who(a),
            _ => "unknown",
        };
        let call = self.local.call || self.sco || r.source.is_some_and(|(_, b)| b & 0x21 != 0);
        let cooldown = (policy.cooldown - now).ceil().max(0.) as u32;
        let state = if call {
            "call_protected"
        } else if let Some(p) = &policy.pending {
            if p.claim { "claiming" } else { "releasing" }
        } else if !policy.error.is_empty() {
            "error"
        } else if cooldown != 0 {
            "cooldown"
        } else if source == "local" {
            "playing_local"
        } else if source == "remote" {
            "playing_remote"
        } else {
            "connected_idle"
        };
        let mut caps = if self.pc.is_some() {
            vec!["smart_routing_v1", "scoped_did"]
        } else {
            vec![]
        };
        if self.ordered_idle {
            caps.push("ordered_idle_release");
        }
        if self.avdtp_hold {
            caps.push("avdtp_route_hold");
        }
        if self.roster_v2 {
            caps.push("roster_v2");
        }
        if self.known_without_owns {
            caps.push("known_without_owns");
        }
        d.set_item("service_capabilities", caps)?;
        d.set_item(
            "service_version",
            self.pc.map(|_| {
                if self.known_without_owns && self.roster_v2 && !self.avdtp_hold {
                    "0.7.5"
                } else if self.roster_v2 && !self.avdtp_hold {
                    "0.7.4"
                } else if self.roster_v2 {
                    "0.7.3"
                } else if self.avdtp_hold {
                    "0.7.2"
                } else if self.ordered_idle {
                    "0.7.1"
                } else {
                    "0.7.0"
                }
            }),
        )?;
        d.set_item("supported", known)?;
        d.set_item("state", state)?;
        d.set_item("connected_devices", devices)?;
        d.set_item("current_audio_source", source)?;
        d.set_item("local_playing", self.local.active)?;
        let peer_streaming = r.streaming.and_then(|(sender, on)| {
            (r.devices.len() == 2 && Some(sender) != self.pc && r.devices.contains(&sender))
                .then_some(on)
        });
        d.set_item("peer_streaming", peer_streaming)?;
        // A final AAP drain can carry both a start and a link loss. Compare
        // with the last eligible observation, never with an initial snapshot.
        let new_peer_media = self.pc.is_some_and(|pc| {
            policy.media_rule.peer.is_some()
                && policy.media_rule.peer == r.peer(pc)
                && policy.media_rule.playing
                && !policy.media_rule.handled
                && ((source == "remote" && policy.events.2 != r.starts)
                    || (peer_streaming == Some(true)
                        && policy.media_rule.stream_starts != r.stream_starts))
        });
        d.set_item("new_peer_media", new_peer_media)?;
        let peer_media = r.streaming.is_some_and(|(sender, on)| {
            on && Some(sender) != self.pc && r.devices.contains(&sender)
        });
        d.set_item(
            "remote_playing",
            if peer_media {
                Some(true)
            } else {
                (source != "unknown").then_some(source == "remote")
            },
        )?;
        d.set_item(
            "call_active",
            if call {
                Some(true)
            } else {
                known.then_some(false)
            },
        )?;
        d.set_item(
            "ownership",
            match r.owns {
                Some(true) => "local",
                Some(false) => "other",
                None => "unknown",
            },
        )?;
        d.set_item("cooldown_remaining", cooldown)?;
        d.set_item("last_error", policy.error)?;
        d.set_item("endpoint_verified", self.local.target)?;
        d.set_item("did_applied", self.did)?;
        d.set_item(
            "playback_verified",
            self.local.active
                && self.local.target
                && r.owns == Some(true)
                && source == "local"
                && !call,
        )?;
        Ok(d)
    }
}

/// Only armed after a verified policy-initiated disconnect. Never infer phone
/// availability from this signal: a new AAP session must independently authorize.
#[pyclass(module = "poddesk._backend")]
pub(crate) struct WakeIntent {
    after: f64,
    quiet: Option<f64>,
    start: Option<f64>,
    used: bool,
}
#[pymethods]
impl WakeIntent {
    #[new]
    fn new(now: f64) -> Self {
        Self {
            after: now + 5.,
            quiet: None,
            start: None,
            used: false,
        }
    }
    fn sample(&mut self, now: f64, active: bool, media: bool, call: bool) -> bool {
        if self.used || call || now < self.after {
            self.quiet = None;
            self.start = None;
            return false;
        }
        if !active && !media {
            self.quiet.get_or_insert(now);
            self.start = None;
        } else if active && media && self.quiet.is_some_and(|time| now - time >= 1.5) {
            if now - *self.start.get_or_insert(now) >= 0.8 {
                self.used = true;
                return true;
            }
        } else {
            self.start = None;
            if active {
                self.quiet = None;
            }
        }
        false
    }
}
