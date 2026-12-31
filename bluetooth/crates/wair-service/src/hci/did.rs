//! Only a remote-initiated SDP channel on the opted-in classic link.
#[cfg(test)]
mod tests {
    use super::super::proxy::testing::*;
    #[test]
    fn did_requires_selected_live_aap_and_sdp_channel() {
        let rig = Rig::new();
        *rig.registry.services.lock().unwrap() = (true, 0);
        rig.connect();
        rig.encrypt();
        let _ch = rig.open_aap();
        let pdu = [
            7, 0, 1, 0, 31, 0, 28, 53, 26, 53, 24, 9, 2, 1, 9, 0, 6, 9, 2, 2, 9, 0, 1, 9, 2, 3, 9,
            10, 0, 9, 2, 5, 9, 0, 2, 0,
        ];
        let send = |cid| rig.proxy.windows_did(&acl(HANDLE, 2, &l2(cid, &pdu)));
        assert!(!rig.proxy.lease(ADDRESS + 1, true));
        assert!(rig.proxy.lease(ADDRESS, true));
        assert!(send(0x60).is_none());
        rig.signal_in(2, 9, &[1, 0, 0x60, 0]);
        rig.proxy.windows_did(&acl(
            HANDLE,
            2,
            &l2(1, &sig(3, 9, &[0x50, 0, 0x60, 0, 0, 0, 0, 0])),
        ));
        assert!(send(0x61).is_none());
        let changed = send(0x60).unwrap();
        assert_eq!(changed[24], 76);
        assert_eq!(changed[42], 1);
        assert!(rig.proxy.lease(ADDRESS, false));
        assert!(send(0x60).is_none());
    }
}

use super::proxy::{HciProxy, find_link};
#[derive(Default)]
pub(crate) struct Channel {
    pending: Option<(u8, u16)>,
    pair: Option<(u16, u16)>,
}

impl Channel {
    pub(crate) fn inbound(&mut self, sig: &[u8]) {
        match sig {
            [2, id, 4, 0, 1, 0, a, b] if *id != 0 => {
                let remote = u16::from_le_bytes([*a, *b]);
                self.pending = (remote >= 64).then_some((*id, remote));
            }
            [6 | 7, ..] => *self = Self::default(),
            _ => {}
        }
    }
    fn outbound(&mut self, sig: &[u8]) {
        match sig {
            [3, id, 8, 0, a, b, c, d, res, 0, 0, 0] => {
                let local = u16::from_le_bytes([*a, *b]);
                let remote = u16::from_le_bytes([*c, *d]);
                if self.pending == Some((*id, remote)) && *res != 1 {
                    self.pending = None;
                    self.pair = (*res == 0 && local >= 64).then_some((local, remote));
                }
            }
            [6 | 7, ..] => *self = Self::default(),
            _ => {}
        }
    }
}
impl HciProxy {
    // Pipe lifetime, deliberately independent of the AAP/ACL lifetime.
    pub(crate) fn lease(&self, address: u64, enable: bool) -> bool {
        let mut st = self.lock();
        if enable {
            if st.core.route_target.is_some()
                || !find_link(&mut st.links, address).is_some_and(|l| {
                    l.encrypted && l.aap_device && l.aap.as_ref().is_some_and(|ch| ch.is_open())
                })
            {
                return false;
            }
            st.core.route_target = Some(address);
        } else {
            if st.core.route_target != Some(address) {
                return false;
            }
            st.core.route_target = None;
            if let Some(link) = find_link(&mut st.links, address) {
                link.sdp = Channel::default();
            }
        }
        true
    }
    pub(crate) fn windows_did(&self, p: &[u8]) -> Option<Vec<u8>> {
        let word = |i| u16::from_le_bytes([p[i], p[i + 1]]);
        if p.len() < 8
            || !matches!(word(0) >> 12, 0 | 2)
            || usize::from(word(2)) + 4 != p.len()
            || usize::from(word(4)) + 8 != p.len()
        {
            return None;
        }
        let mut st = self.lock();
        let target = st.core.route_target?;
        let link = st.links.get_mut(&(word(0) & 4095))?;
        if link.address != target || !link.aap_device || !link.encrypted {
            return None;
        }
        if word(6) == 1 {
            link.sdp.outbound(&p[8..]);
            return None;
        }
        if link.sdp.pair?.1 != word(6) {
            return None;
        }
        let offsets = attributes(&p[8..])?;
        let mut out = p.to_vec();
        for (index, value) in offsets.into_iter().zip([76u16, 0, 0, 1]) {
            out[index + 8..index + 10].copy_from_slice(&value.to_be_bytes());
        }
        if !link.did_applied {
            link.did_applied = true;
            if let Some(ch) = link.aap.as_ref().filter(|c| c.is_open()) {
                ch.post(vec![0xf7, 1, 1]);
            }
        }
        Some(out)
    }
}

// Require a complete, single-record response with all four uint16 attributes.
// No scanning inside strings or changing lengths, fragments or continuations.
fn attributes(p: &[u8]) -> Option<[usize; 4]> {
    if p.len() < 8 || p.last() != Some(&0) || !matches!(p[0], 5 | 7) {
        return None;
    }
    let be = |i| usize::from(u16::from_be_bytes([p[i], p[i + 1]]));
    if be(3) + 5 != p.len() || be(5) + 8 != p.len() {
        return None;
    }
    let mut i = 7;
    for _ in 0..if p[0] == 7 { 2 } else { 1 } {
        let (n, header) = match *p.get(i)? {
            53 => (*p.get(i + 1)? as usize, 2),
            54 if i + 2 < p.len() => (be(i + 1), 3),
            _ => return None,
        };
        i += header;
        if i + n + 1 != p.len() {
            return None;
        }
    }
    let mut offsets = [0; 4];
    while i + 1 < p.len() {
        if p[i] != 9 || i + 4 >= p.len() {
            return None;
        }
        let attr = be(i + 1);
        i += 3;
        if let Some(slot) = [0x201, 0x202, 0x203, 0x205].iter().position(|a| *a == attr) {
            if p[i] != 9 || offsets[slot] != 0 {
                return None;
            }
            offsets[slot] = i + 1;
        }
        i += match p[i] {
            8 | 40 => 2,
            9 | 25 => 3,
            10 => 5,
            53 | 37 => 2 + usize::from(p[i + 1]),
            _ => return None,
        };
    }
    (i + 1 == p.len() && !offsets.contains(&0)).then_some(offsets)
}
