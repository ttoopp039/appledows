//! Smart Routing v1. Addresses are internal, in display order.
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_complete_active_roster_and_known_source_authorize_claim() {
        let mut reports = Reports::default();
        let list = [
            4, 0, 4, 0, 46, 0, 1, 0, 2, 1, 2, 3, 4, 5, 6, 2, 6, 2, 3, 4, 5, 6, 7, 1, 0,
        ];
        reports.receive(&list);
        reports.receive(&[4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
        let pc = [1, 2, 3, 4, 5, 6];
        assert!(!reports.can_claim(pc));
        reports.receive(&[4, 0, 4, 0, 14, 0, 7, 6, 5, 4, 3, 2, 2]);
        assert!(reports.can_claim(pc));
        reports.receive(&list[..20]);
        assert!(!reports.can_claim(pc));
    }
}

pub type Address = [u8; 6];
pub fn address(value: u64) -> Address {
    value.to_be_bytes()[2..].try_into().unwrap()
}
fn valid(a: Address) -> bool {
    a != [0; 6] && a != [255; 6]
}

#[derive(Clone, Default)]
pub struct Reports {
    pub devices: Vec<Address>,
    pub source: Option<(Address, u8)>,
    pub owns: Option<bool>,
    pub requests: u64,
    pub stream_starts: u64,
    pub losses: u64,
    pub starts: u64,
    pub streaming: Option<(Address, bool)>,
    pub ownership_seq: u64,
}
impl Reports {
    pub fn receive(&mut self, packet: &[u8]) {
        let Some(body) = packet.strip_prefix(&[4, 0, 4, 0]) else {
            return;
        };
        match body {
            [46, 0, rest @ ..] => {
                let devices = roster(rest).unwrap_or_default();
                if devices != self.devices {
                    if self
                        .source
                        .is_some_and(|(a, b)| !devices.contains(&a) && !(a == [0; 6] && b & 3 == 0))
                    {
                        self.source = None;
                    }
                    if self.streaming.is_some_and(|(s, _)| !devices.contains(&s)) {
                        self.streaming = None;
                    }
                    self.devices = devices;
                }
            }
            [14, 0, rest @ ..] => {
                let next = match rest {
                    [a, b, c, d, e, f, bits @ (0..=3 | 32..=35)] => {
                        let id = [*f, *e, *d, *c, *b, *a];
                        (valid(id) || (id == [0; 6] && bits & 3 == 0)).then_some((id, *bits))
                    }
                    _ => None,
                };
                if self.source != next && next.is_some_and(|(_, b)| b & 3 != 0) {
                    self.starts += 1;
                }
                self.source = next;
            }
            [9, 0, 6, rest @ ..] => {
                let new = match rest {
                    [v @ 0..=1, 0, 0, 0] => Some(*v == 1),
                    _ => None,
                };
                if new == Some(false) && self.owns == Some(true) {
                    self.losses += 1;
                }
                self.owns = new;
                self.ownership_seq += 1;
            }
            [17, 0, a, b, c, d, e, f, lo, hi, 1, dict @ ..]
                if usize::from(u16::from_le_bytes([*lo, *hi])) == 1 + dict.len() =>
            {
                let sender = [*f, *e, *d, *c, *b, *a];
                if self.devices.contains(&sender)
                    && let Some((request, stream)) = decode_dict(dict)
                {
                    if request {
                        self.requests += 1;
                    }
                    if let Some(on) = stream {
                        if on && self.streaming != Some((sender, true)) {
                            self.stream_starts += 1;
                        }
                        self.streaming = Some((sender, on));
                    }
                }
            }
            _ => {}
        }
    }
    pub fn known(&self, pc: Address) -> bool {
        self.devices.contains(&pc)
            && (self.owns.is_some()
                || (self.devices.len() >= 2
                    && (self.streaming.is_some()
                        || self.source.is_some_and(|(_, b)| b & 3 != 0))))
            && self
                .source
                .is_some_and(|(a, b)| self.devices.contains(&a) || (a == [0; 6] && b & 3 == 0))
    }
    pub fn peer(&self, pc: Address) -> Option<Address> {
        if !self.devices.contains(&pc) {
            return None;
        }
        let mut others = self.devices.iter().copied().filter(|a| *a != pc);
        let first = others.next()?;
        if others.next().is_none() {
            return Some(first);
        }
        self.source
            .filter(|(a, b)| *a != pc && self.devices.contains(a) && b & 3 != 0)
            .map(|s| s.0)
    }
    pub fn can_claim(&self, pc: Address) -> bool {
        self.known(pc)
            && self.source.is_some_and(|(_, b)| b & 0x21 == 0)
            && (self.devices.len() == 1 || self.peer(pc).is_some())
    }
}
fn roster(data: &[u8]) -> Option<Vec<Address>> {
    let [_f0, _f1, count @ 0..=16, rows @ ..] = data else {
        return None;
    };
    let need = usize::from(*count) * 8;
    if rows.len() < need {
        return None;
    }
    let mut active = Vec::new();
    for r in rows[..need].chunks_exact(8) {
        let a = r[..6].try_into().ok()?;
        if !valid(a) {
            return None;
        }
        if r[6] != 0 && !active.contains(&a) {
            active.push(a);
        }
    }
    Some(active)
}

#[test]
fn dual_host_without_initial_ownership_report_still_authorizes_claim() {
    let pc = [1, 2, 3, 4, 5, 6];
    let phone = [2, 3, 4, 5, 6, 7];
    // Solo PC without ownership remains unknown
    let solo = Reports {
        devices: vec![pc],
        owns: None,
        source: Some((pc, 2)),
        ..Default::default()
    };
    assert!(!solo.known(pc));
    assert!(!solo.can_claim(pc));
    // Dual host with no owns, no streaming, and idle-only source remains unknown
    let mut r = Reports {
        devices: vec![pc, phone],
        owns: None,
        source: Some((pc, 0)),
        streaming: None,
        ..Default::default()
    };
    assert!(!r.known(pc));
    assert!(!r.can_claim(pc));
    // Live streaming report (even false) establishes dual-host Smart Routing
    r.streaming = Some((phone, false));
    assert!(r.known(pc));
    assert!(r.can_claim(pc));
    // Active remote media source also authorizes claim without streaming or owns
    r.streaming = None;
    r.source = Some((phone, 2));
    assert!(r.known(pc));
    assert!(r.can_claim(pc));
    let frames = r.frames(pc, Operation::Claim);
    assert_eq!(frames.len(), 4);
    assert_eq!(frames[0], [4, 0, 4, 0, 9, 0, 6, 1, 0, 0, 0]);
    // Remote call stays protected
    r.source = Some((phone, 1));
    assert!(!r.can_claim(pc));
    assert!(r.frames(pc, Operation::Claim).is_empty());
}

#[test]
fn roster_accepts_nonzero_info1_flags_and_dedupes_while_preserving_idle_source() {
    let pc = [1, 2, 3, 4, 5, 6];
    let phone = [2, 3, 4, 5, 6, 7];
    let mut reports = Reports::default();
    // Initial solo PC with idle source
    reports.receive(&[4, 0, 4, 0, 46, 0, 1, 0, 1, 1, 2, 3, 4, 5, 6, 2, 6]);
    reports.receive(&[4, 0, 4, 0, 14, 0, 6, 5, 4, 3, 2, 1, 0]);
    assert_eq!(reports.devices, vec![pc]);
    assert_eq!(reports.source, Some((pc, 0)));
    // Non-[1, 0] flags, info1=3/4, duplicate MAC, trailing byte
    reports.receive(&[
        4, 0, 4, 0, 46, 0, 2, 0, 3,
        1, 2, 3, 4, 5, 6, 3, 6,
        2, 3, 4, 5, 6, 7, 4, 0,
        2, 3, 4, 5, 6, 7, 1, 0,
        0xaa,
    ]);
    assert_eq!(reports.devices, vec![pc, phone]);
    assert_eq!(reports.source, Some((pc, 0)));
    // Departing source is cleared when that peer leaves
    reports.receive(&[4, 0, 4, 0, 14, 0, 7, 6, 5, 4, 3, 2, 2]);
    assert_eq!(reports.source, Some((phone, 2)));
    reports.receive(&[4, 0, 4, 0, 46, 0, 1, 0, 2, 1, 2, 3, 4, 5, 6, 2, 6, 2, 3, 4, 5, 6, 7, 0, 0]);
    assert_eq!(reports.devices, vec![pc]);
    assert_eq!(reports.source, None);
}

#[test]
fn claims_only_relay_to_live_peer_and_reject_calls() {
    let pc = [1, 2, 3, 4, 5, 6];
    let phone = [2, 3, 4, 5, 6, 7];
    let mut r = Reports {
        devices: vec![pc, phone],
        owns: Some(false),
        source: Some((phone, 2)),
        ..Default::default()
    };
    let mut frames = r.frames(pc, Operation::Claim);
    assert_eq!(frames[0], [4, 0, 4, 0, 9, 0, 6, 1, 0, 0, 0]);
    let mut relay = frames.pop().unwrap();
    assert_eq!(&relay[6..12], &[7, 6, 5, 4, 3, 2]);
    relay[4] = 17;
    r.receive(&relay);
    assert_eq!(r.requests, 1);
    relay[12] += 1;
    r.receive(&relay);
    assert_eq!(r.requests, 1);
    r.source = Some((phone, 1));
    assert!(r.frames(pc, Operation::Claim).is_empty());
}

#[test]
fn idle_pair_notifies_phone_before_relinquishing_ownership() {
    let pc = [1; 6];
    let peer = [2, 3, 4, 5, 6, 7];
    let peer2 = [3, 4, 5, 6, 7, 8];
    let mut r = Reports {
        devices: vec![pc, peer],
        owns: Some(true),
        source: Some((pc, 0)),
        ..Default::default()
    };
    let frames = r.frames(pc, Operation::Release);
    assert_eq!(frames.len(), 3);
    for frame in &frames[..2] {
        assert_eq!(&frame[..12], &[4, 0, 4, 0, 16, 0, 7, 6, 5, 4, 3, 2]);
        assert_eq!(
            u16::from_le_bytes([frame[12], frame[13]]) as usize,
            frame.len() - 14
        );
    }
    assert_eq!(decode_dict(&frames[0][15..]), Some((false, Some(false))));
    assert!(frames[0].ends_with(b"otherDeviceAudioCategory\x30\x64"));
    assert!(frames[1][15..].starts_with(b"\xe5\x48idleTime\x12"));
    assert!(frames[1].ends_with(b"nearbyAudioScore\x08"));
    assert_eq!(frames[2], [4, 0, 4, 0, 9, 0, 6, 0, 0, 0, 0]);
    r.source = Some((peer, 1));
    assert_eq!(r.frames(pc, Operation::Release), frames);
    r.source = None;
    assert_eq!(r.frames(pc, Operation::Release), frames);
    r.devices = vec![pc, peer, peer2];
    let multi = r.frames(pc, Operation::Release);
    assert_eq!(multi.len(), 5);
    assert_eq!(&multi[0][6..12], &[7, 6, 5, 4, 3, 2]);
    assert_eq!(&multi[1][6..12], &[7, 6, 5, 4, 3, 2]);
    assert_eq!(&multi[2][6..12], &[8, 7, 6, 5, 4, 3]);
    assert_eq!(&multi[3][6..12], &[8, 7, 6, 5, 4, 3]);
    assert_eq!(multi[4], frames[2]);
    r.devices = vec![pc];
    assert_eq!(r.frames(pc, Operation::Release), frames[2..]);
}

#[test]
fn greet_sends_media_info_idle_and_tipi() {
    let pc = [1; 6];
    let peer = [2, 3, 4, 5, 6, 7];
    let r = Reports {
        devices: vec![pc, peer],
        owns: Some(false),
        source: Some((peer, 2)),
        ..Default::default()
    };
    let frames = r.frames(pc, Operation::Greet);
    assert_eq!(frames.len(), 2);
    assert_eq!(decode_dict(&frames[0][15..]), Some((false, Some(false))));
    assert!(frames[0].ends_with(b"otherDeviceAudioCategory\x30\x64"));
    assert!(frames[1][15..].starts_with(b"\xe5\x48idleTime\x08"));
    assert!(frames[1].ends_with(b"nearbyAudioScore\x0e"));
}

#[test]
fn decode_dict_accepts_non_301_ios_media_categories_and_rejects_idle() {
    // 0x01C9 (457) captured from iPhone video playback
    let active = b"\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x31\xc9\x01";
    assert_eq!(decode_dict(active), Some((false, Some(true))));
    // Case-insensitive keys/values
    let upper = b"\xe2\x52HostStreamingState\x43yes\x58otherDeviceAudioCategory\x31\x2d\x01";
    assert_eq!(decode_dict(upper), Some((false, Some(true))));
    // Category 100 (idle) or small-int <= 100 must NOT count as active media
    let idle = b"\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x30\x64";
    assert_eq!(decode_dict(idle), Some((false, None)));
    let small = b"\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x0e";
    assert_eq!(decode_dict(small), Some((false, None)));
    // NO always decodes as Some(false)
    let stopped = b"\xe2\x52HostStreamingState\x42no\x58otherDeviceAudioCategory\x30\x64";
    assert_eq!(decode_dict(stopped), Some((false, Some(false))));
}

// Only accept flat, bounded OPACK dictionaries. Never interpret substrings in names.
fn take<'a>(bytes: &mut &'a [u8], n: usize) -> Option<&'a [u8]> {
    let (head, tail) = bytes.split_at_checked(n)?;
    *bytes = tail;
    Some(head)
}
fn value<'a>(data: &mut &'a [u8]) -> Option<(&'a [u8], u8)> {
    let tag = take(data, 1)?[0];
    let n = match tag {
        1..=4 | 8..=47 | 0xa0..=0xbf => 0,
        0x30 | 0xc1 => 1,
        0x31 | 0xc2 => 2,
        0x32 | 0x35 => 4,
        0x33 | 0x36 => 8,
        0x40..=0x60 => (tag - 0x40) as usize,
        0x61 => take(data, 1)?[0] as usize,
        0x62 => u16::from_le_bytes(take(data, 2)?.try_into().ok()?) as usize,
        0x70..=0x90 => (tag - 0x70) as usize,
        0x91 => take(data, 1)?[0] as usize,
        0x92 => u16::from_le_bytes(take(data, 2)?.try_into().ok()?) as usize,
        _ => return None,
    };
    Some((take(data, n)?, tag))
}
fn decode_dict(mut data: &[u8]) -> Option<(bool, Option<bool>)> {
    let count = take(&mut data, 1)?[0].checked_sub(0xe0)?;
    if count > 15 {
        return None;
    }
    let mut keys = Vec::new();
    let (mut request, mut stream, mut media) = (false, None, false);
    for _ in 0..count {
        if count == 15 && data == [3] {
            break;
        }
        let (k, kind) = value(&mut data)?;
        if !(0x41..=0x61).contains(&kind) || keys.contains(&k) {
            return None;
        }
        keys.push(k);
        let (v, t) = value(&mut data)?;
        match k {
            b"audioRoutingSetOwnershipToFalse" => request = t == 1,
            _ if k.eq_ignore_ascii_case(b"hostStreamingState") => {
                stream = if v.eq_ignore_ascii_case(b"YES") {
                    Some(true)
                } else if v.eq_ignore_ascii_case(b"NO") {
                    Some(false)
                } else {
                    None
                };
            }
            _ if k.eq_ignore_ascii_case(b"otherDeviceAudioCategory") => {
                let category = match (t, v) {
                    (0x08..=0x2F, _) => Some(u16::from(t - 8)),
                    (0x30, [b]) => Some(u16::from(*b)),
                    (0x31, [lo, hi]) => Some(u16::from_le_bytes([*lo, *hi])),
                    _ => None,
                };
                media = category.is_some_and(|c| c > 100);
            }
            _ => {}
        }
    }
    if count == 15 {
        take(&mut data, 1).filter(|t| *t == [3])?;
    }
    data.is_empty()
        .then_some((request, stream.filter(|on| !on || media)))
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Operation {
    Query,
    Greet,
    Claim,
    Release,
}
impl Operation {
    pub fn decode(bytes: &[u8]) -> Option<Self> {
        match bytes {
            [0xf4, 1, 0] => Some(Self::Query),
            [0xf4, 1, 1] => Some(Self::Greet),
            [0xf4, 1, 2] => Some(Self::Claim),
            [0xf4, 1, 3] => Some(Self::Release),
            _ => None,
        }
    }
}

enum Field<'a> {
    Text(&'a str),
    Number(u16),
    True,
}
fn string(out: &mut Vec<u8>, s: &str) {
    out.push(0x40 + s.len() as u8);
    out.extend(s.as_bytes());
}
fn relay(target: Address, pairs: &[(&str, Field<'_>)]) -> Vec<u8> {
    let mut packet = vec![4, 0, 4, 0, 16, 0];
    packet.extend(target.into_iter().rev());
    packet.extend([0, 0, 1, 0xe0 + pairs.len() as u8]);
    for (key, val) in pairs {
        string(&mut packet, key);
        match val {
            Field::Text(s) => string(&mut packet, s),
            Field::True => packet.push(1),
            Field::Number(n) => match *n {
                0..=39 => packet.push(8 + *n as u8),
                40..=127 => packet.extend([48, *n as u8]),
                _ => {
                    packet.push(49);
                    packet.extend(n.to_le_bytes());
                }
            },
        }
    }
    let len = (packet.len() - 14) as u16;
    packet[12..14].copy_from_slice(&len.to_le_bytes());
    packet
}
impl Reports {
    pub fn active_peers(&self, pc: Address) -> Vec<Address> {
        if !self.devices.contains(&pc) {
            return Vec::new();
        }
        self.devices.iter().copied().filter(|a| *a != pc).collect()
    }
    /// All payloads originate here. No peer addresses, strings or bytes from app commands.
    pub fn frames(&self, pc: Address, op: Operation) -> Vec<Vec<u8>> {
        use Field::*;
        if op == Operation::Query {
            return vec![vec![4, 0, 4, 0, 45, 0, 0, 0]];
        }
        let claiming = op == Operation::Claim;
        if claiming && !self.can_claim(pc) {
            return vec![];
        }
        let mut out = Vec::new();
        let ownership = vec![4, 0, 4, 0, 9, 0, 6, claiming as u8, 0, 0, 0];
        let name = pc.map(|b| format!("{b:02X}")).join(":");
        let media_info = |target, active| {
            relay(
                target,
                &[
                    ("playingApp", Text("NA")),
                    ("hostStreamingState", Text(if active { "YES" } else { "NO" })),
                    ("btAddress", Text(&name)),
                    ("btName", Text("Windows")),
                    ("otherDeviceAudioCategory", Number(if active { 301 } else { 100 })),
                ],
            )
        };
        let nearby = |target, idle, score| {
            relay(
                target,
                &[
                    ("idleTime", Number(idle)),
                    ("newTipi", True),
                    ("btAddress", Text(&name)),
                    ("btName", Text("Windows")),
                    ("nearbyAudioScore", Number(score)),
                ],
            )
        };
        if op == Operation::Greet {
            if let Some(peer) = self.peer(pc) {
                out.push(media_info(peer, false));
                out.push(nearby(peer, 0, 6));
            }
            return out;
        }
        if op == Operation::Release {
            // An existing phone player may not renegotiate after we drop ownership.
            // Notify every active peer that we are idle with score 0 before dropping ownership.
            for peer in self.active_peers(pc) {
                out.push(media_info(peer, false));
                out.push(nearby(peer, 10, 0));
            }
            out.push(ownership);
            return out;
        }
        out.push(ownership);
        let Some(peer) = self.peer(pc) else {
            return out;
        };
        out.push(media_info(peer, true));
        out.push(relay(
            peer,
            &[
                ("SmartRoutingKeyShowNearbyUI", True),
                ("localscore", Number(301)),
                ("reason", Text("Hijackv2")),
                ("audioRoutingScore", Number(301)),
                ("audioRoutingSetOwnershipToFalse", True),
                ("remotescore", Number(301)),
            ],
        ));
        out.push(relay(
            peer,
            &[
                ("localscore", Number(100)),
                ("reason", Text("Hijackv2")),
                ("audioRoutingScore", Number(301)),
                ("audioRoutingSetOwnershipToFalse", True),
                ("remotescore", Number(301)),
            ],
        ));
        out
    }
}
