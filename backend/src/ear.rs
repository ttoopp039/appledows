//! Device-independent AAP session and untrusted BLE observations.
//! Identifiers and wire bytes are never placed in UI snapshots.
use super::*;
use pyo3::types::PyBytes;

const PRODUCTS: &[(u16, &str)] = &[
    (0x2002, "AirPods 1"),
    (0x200F, "AirPods 2"),
    (0x2013, "AirPods 3"),
    (0x2019, "AirPods 4"),
    (0x201B, "AirPods 4 ANC"),
    (0x2030, "AirPods 5"),
    (0x2036, "AirPods 5"),
    (0x200E, "AirPods Pro"),
    (0x2014, "AirPods Pro 2"),
    (0x2024, "AirPods Pro 2"),
    (0x2027, "AirPods Pro 3"),
    (0x200A, "AirPods Max"),
    (0x201F, "AirPods Max"),
];
const MODES: [&str; 4] = ["off", "anc", "transparency", "adaptive"];
const PARTS: [&str; 4] = ["headphone", "right", "left", "case"];
const HEADER: [u8; 4] = [4, 0, 4, 0];

fn model(pid: u16) -> Option<&'static str> {
    PRODUCTS
        .iter()
        .find(|(id, _)| *id == pid)
        .map(|(_, name)| *name)
}

#[derive(Default, Clone, Copy)]
struct Cell {
    level: Option<u8>,
    charging: Option<bool>,
}

impl Cell {
    fn new(level: u8, charging: Option<bool>) -> Self {
        if level > 100 {
            return Self::default();
        }
        Self {
            level: Some(level),
            charging,
        }
    }

    fn view<'py>(&self, py: Python<'py>, part: usize, stale: bool) -> PyResult<Bound<'py, PyDict>> {
        let row = PyDict::new(py);
        row.set_item("part", PARTS[part])?;
        row.set_item("pct", self.level)?;
        row.set_item("charging", self.charging)?;
        row.set_item("stale", stale)?;
        Ok(row)
    }
}

fn cells_view<'py>(
    py: Python<'py>,
    cells: &[Option<Cell>; 4],
    head: bool,
    stale: bool,
) -> PyResult<Bound<'py, PyList>> {
    let out = PyList::empty(py);
    let indices: &[usize] = if head { &[0] } else { &[2, 1, 3] };
    for &index in indices {
        out.append(cells[index].unwrap_or_default().view(py, index, stale)?)?;
    }
    Ok(out)
}

#[pyclass(subclass, module = "poddesk._backend")]
struct AapSession {
    #[pyo3(get)]
    epoch: String,
    routing: crate::routing::Route,
    name: String,
    pid: u16,
    model: &'static str,
    #[pyo3(get, set)]
    start: f64,
    #[pyo3(get)]
    first_report: Option<f64>,
    #[pyo3(get)]
    reported: Option<&'static str>,
    #[pyo3(get)]
    pending: Option<&'static str>,
    deadline: f64,
    timed_out: bool,
    cells: [Option<Cell>; 4],
    left_primary: Option<bool>,
    role_seen: bool,
    ears: [Option<bool>; 2],
    ear_detection: Option<bool>,
    single_anc: bool,
    off: Option<bool>,
}

#[pymethods]
impl AapSession {
    #[new]
    fn new(pid: u16, name: String, epoch: String, start: f64) -> Self {
        Self {
            pid,
            name,
            epoch,
            routing: Default::default(),
            start,
            model: model(pid).unwrap_or("AirPods"),
            first_report: None,
            reported: None,
            pending: None,
            deadline: 0.0,
            timed_out: false,
            cells: [None; 4],
            left_primary: None,
            role_seen: false,
            ears: [None; 2],
            ear_detection: None,
            single_anc: false,
            off: None,
        }
    }

    #[getter]
    fn cells<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        for (i, cell) in self.cells.iter().enumerate() {
            if let Some(cell) = cell {
                out.set_item(PARTS[i], cell.view(py, i, false)?)?;
            }
        }
        Ok(out)
    }

    fn tick(&mut self, now: f64) -> PyResult<()> {
        if self.pending.is_some() && now >= self.deadline {
            self.pending = None;
            self.timed_out = true;
        }
        if self.first_report.is_none() && now - self.start >= 60.0 {
            return Err(invalid("等待初始设置超时，请重新连接"));
        }
        Ok(())
    }

    fn receive(&mut self, packet: &[u8], now: f64) -> PyResult<()> {
        self.tick(now)?;
        self.routing.receive(packet);
        let Some(body) = packet.strip_prefix(&HEADER) else {
            return Ok(());
        };
        match body {
            [4, 0, count @ 1..=4, data @ ..] if data.len() >= usize::from(*count) * 5 => {
                let mut first = None;
                for record in data.chunks_exact(5).take(usize::from(*count)) {
                    let id = record[0];
                    if !matches!(id, 1 | 2 | 4 | 8) {
                        continue;
                    }
                    if first.is_none() && matches!(id, 2 | 4) {
                        first = Some(id == 4);
                    }
                    let charging = match record[3] {
                        1 | 5 => Some(true),
                        2 => Some(false),
                        _ => None,
                    };
                    self.cells[id.trailing_zeros() as usize] = Some(if record[3] == 4 {
                        Cell::default()
                    } else {
                        Cell::new(record[2], charging)
                    });
                }
                if !self.role_seen && first.is_some() {
                    self.left_primary = first;
                }
            }
            [8, 0, role @ 1..=2, ..] => {
                self.left_primary = Some(*role == 1);
                self.role_seen = true;
            }
            [6, 0, a, b, ..] => {
                for (slot, value) in self.ears.iter_mut().zip([*a, *b]) {
                    *slot = match value {
                        0 => Some(true),
                        1..=3 => Some(false),
                        4 => continue,
                        _ => None,
                    };
                }
            }
            [9, 0, key, value, ..] => {
                match *key {
                    13 => {
                        if !(1..=4).contains(value) {
                            return Ok(());
                        }
                        self.reported = Some(MODES[usize::from(*value) - 1]);
                        // Channel drains old reports before request. Only a
                        // later, matching frame can confirm a successful write.
                        if self.pending.is_some() && self.pending == self.reported {
                            self.pending = None;
                            self.timed_out = false;
                        }
                    }
                    0x0A | 0x1B | 0x34 if matches!(*value, 1 | 2) => {
                        let enabled = *value == 1;
                        match *key {
                            0x0A => self.ear_detection = Some(enabled),
                            0x1B => self.single_anc = enabled,
                            _ => self.off = Some(enabled),
                        }
                    }
                    _ => {}
                }
                self.first_report.get_or_insert(now);
            }
            _ => {}
        }
        Ok(())
    }

    fn service_event(&mut self, msg: &[u8]) {
        self.routing.service(msg);
    }

    fn route_reset(&mut self) {
        self.routing.reset();
    }

    #[pyo3(signature = (now, epoch, command, audio, options, pause_other=false, muted=false))]
    fn route_step(
        &mut self,
        now: f64,
        epoch: &str,
        command: &str,
        audio: (bool, bool, bool, bool, bool),
        options: (bool, bool, bool, bool, u32),
        pause_other: bool,
        muted: bool,
    ) -> PyResult<&'static str> {
        if self.epoch != epoch || !self.ready(now) || !now.is_finite() {
            return Err(stale());
        }
        let worn = self.ears.contains(&Some(true)) && self.ear_detection != Some(false);
        Ok(self.routing.step(now, command, worn, audio, options, pause_other, muted))
    }

    fn route_view<'py>(&self, py: Python<'py>, now: f64) -> PyResult<Bound<'py, PyDict>> {
        self.routing.view(py, now)
    }

    fn allowed(&self, now: f64) -> Vec<&'static str> {
        let head = self.headphone();
        if !self.ready(now)
            || self.reported.is_none()
            || (!head && (self.left_primary.is_none() || !self.ears.contains(&Some(true))))
        {
            return vec![];
        }
        let mut choices = vec!["transparency"];
        if head || self.ears == [Some(true); 2] || self.single_anc {
            choices.push("anc");
            if matches!(
                self.pid,
                0x201B | 0x2030 | 0x2036 | 0x2014 | 0x2024 | 0x2027
            ) || self.reported == Some("adaptive")
            {
                choices.push("adaptive");
            }
        }
        if self.off.unwrap_or(matches!(
            self.pid,
            0x200E | 0x200A | 0x201F | 0x201B | 0x2030 | 0x2036
        )) {
            choices.push("off");
        }
        choices
    }

    fn request(&mut self, epoch: &str, mode: &str, write: Host<'_>, now: f64) -> PyResult<()> {
        self.tick(now)?;
        if epoch != self.epoch {
            return Err(invalid("耳机会话已变化，请重新选择"));
        }
        if self.pending.is_some() {
            return Err(invalid("请等待上一次模式切换的回报"));
        }
        let code = MODES
            .iter()
            .position(|m| *m == mode)
            .filter(|_| self.allowed(now).contains(&mode))
            .ok_or_else(|| invalid("当前佩戴状态或设备能力不支持该模式"))?;
        let packet = [4, 0, 4, 0, 9, 0, 13, code as u8 + 1, 0, 0, 0];
        write.call1((PyBytes::new(write.py(), &packet),))?;
        self.pending = Some(MODES[code]);
        self.deadline = now + 5.0;
        self.timed_out = false;
        Ok(())
    }

    fn state<'py>(&mut self, py: Python<'py>, now: f64) -> PyResult<Bound<'py, PyDict>> {
        self.tick(now)?;
        let ready = self.ready(now);
        let choices = self.allowed(now);
        let issue = if self.timed_out {
            "未收到耳机回报，请核对当前模式"
        } else if ready && choices.is_empty() {
            if self.reported.is_none() {
                "尚无听音模式报告"
            } else {
                "请佩戴耳机后切换听音模式"
            }
        } else {
            ""
        };
        let ears = match self.left_primary {
            Some(true) => self.ears,
            Some(false) => [self.ears[1], self.ears[0]],
            None => [None; 2],
        };
        let out = PyDict::new(py);
        out.set_item("source", "aap")?;
        out.set_item("link", if ready { "ready" } else { "syncing" })?;
        out.set_item("epoch", &self.epoch)?;
        out.set_item("name", &self.name)?;
        out.set_item("model", self.model)?;
        out.set_item("in_ear", ears.to_vec())?;
        out.set_item("ear_detection", self.ear_detection)?;
        out.set_item(
            "cells",
            cells_view(py, &self.cells, self.headphone(), false)?,
        )?;
        out.set_item("reported", self.reported)?;
        out.set_item("shown", self.reported)?;
        out.set_item("pending", self.pending)?;
        out.set_item(
            "allowed",
            if self.pending.is_some() {
                vec![]
            } else {
                choices
            },
        )?;
        out.set_item("issue", issue)?;
        Ok(out)
    }
}

impl AapSession {
    fn headphone(&self) -> bool {
        self.cells[0].is_some() || self.model.contains("Max")
    }
    fn ready(&self, now: f64) -> bool {
        self.first_report.is_some_and(|first| now - first >= 1.0)
    }
}

struct Observation {
    key: String,
    model: &'static str,
    seen: f64,
    open: bool,
    event: String,
    until: f64,
    cells: [Option<Cell>; 4],
}

#[pyclass(subclass, module = "poddesk._backend")]
struct Broadcasts {
    seen: IndexMap<(u64, u16), Observation>,
}

impl Broadcasts {
    fn expire(&mut self, now: f64) {
        self.seen.retain(|_, entry| now - entry.seen < 45.0);
    }
}

fn uuid(py: Python<'_>) -> PyResult<String> {
    py.import("uuid")?
        .call_method0("uuid4")?
        .getattr("hex")?
        .extract()
}

#[pymethods]
impl Broadcasts {
    #[new]
    fn new() -> Self {
        Self {
            seen: IndexMap::new(),
        }
    }

    fn observe(
        &mut self,
        py: Python<'_>,
        address: u64,
        random_address: bool,
        payload: &[u8],
        now: f64,
    ) -> PyResult<()> {
        if !random_address
            || address >> 46 != 1
            || payload.len() != 27
            || !payload.starts_with(&[7, 25, 1])
        {
            return Ok(());
        }
        let pid = u16::from_le_bytes([payload[3], payload[4]]);
        let Some(name) = model(pid) else {
            return Ok(());
        };
        self.expire(now);
        let key = (address, pid);
        if !self.seen.contains_key(&key) {
            if self.seen.len() >= 32 {
                return Ok(());
            }
            self.seen.insert(
                key,
                Observation {
                    key: uuid(py)?,
                    model: name,
                    seen: now,
                    open: false,
                    event: String::new(),
                    until: 0.0,
                    cells: [None; 4],
                },
            );
        }
        let entry = &mut self.seen[&key];
        entry.seen = now;
        let (status, buds, case, lid) = (payload[5], payload[6], payload[7], payload[8]);
        let level = |n: u8, bit: u8| Cell::new(n * 10, Some(case & bit != 0));
        if name.contains("Max") {
            entry.cells[0] = Some(level(buds & 15, 0x10));
        } else {
            let (left, right) = if status & 0x20 != 0 { (2, 1) } else { (1, 2) };
            entry.cells[left] = Some(level(buds & 15, 0x10));
            entry.cells[right] = Some(level(buds >> 4, 0x20));
            entry.cells[3] = Some(level(case & 15, 0x40));
            if status & 0x54 != 0 {
                let open = lid & 8 == 0;
                if open && !entry.open {
                    entry.event = uuid(py)?;
                    entry.until = now + 12.0;
                }
                if !open {
                    entry.event.clear();
                }
                entry.open = open;
            }
        }
        Ok(())
    }

    fn devices<'py>(&mut self, py: Python<'py>, now: f64) -> PyResult<Bound<'py, PyList>> {
        self.expire(now);
        let out = PyList::empty(py);
        for entry in self.seen.values() {
            let row = PyDict::new(py);
            row.set_item("key", &entry.key)?;
            row.set_item("name", entry.model)?;
            row.set_item("kind", "broadcast")?;
            row.set_item("stale", now - entry.seen >= 15.0)?;
            out.append(row)?;
        }
        Ok(out)
    }

    #[pyo3(signature=(now,selected=None))]
    fn state<'py>(
        &mut self,
        py: Python<'py>,
        now: f64,
        selected: Option<&str>,
    ) -> PyResult<Bound<'py, PyDict>> {
        self.expire(now);
        let mut entries = self
            .seen
            .values()
            .filter(|entry| selected.is_none_or(|key| key.is_empty() || key == entry.key));
        let out = PyDict::new(py);
        let Some(entry) = entries.next() else {
            return Ok(out);
        };
        out.set_item("source", "ble")?;
        if entries.next().is_some() {
            out.set_item("link", "nearby")?;
            out.set_item("name", "附近有多副耳机")?;
            out.set_item("issue", "无法确定归属，已隐藏广播电量。请连接指定耳机。")?;
            return Ok(out);
        }
        let stale = now - entry.seen >= 15.0;
        out.set_item("name", entry.model)?;
        out.set_item("model", entry.model)?;
        out.set_item("link", if stale { "stale" } else { "nearby" })?;
        out.set_item(
            "cells",
            cells_view(py, &entry.cells, entry.model.contains("Max"), stale)?,
        )?;
        out.set_item(
            "case_event",
            if now < entry.until {
                entry.event.as_str()
            } else {
                ""
            },
        )?;
        out.set_item(
            "issue",
            if stale {
                "广播暂未更新，连接状态未知"
            } else {
                "附近广播，归属未验证，电量约为 10% 一档"
            },
        )?;
        Ok(out)
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<AapSession>()?;
    m.add_class::<Broadcasts>()?;
    m.add(
        "PRODUCT",
        PRODUCTS.iter().copied().collect::<HashMap<_, _>>(),
    )?;
    m.add(
        "MODE",
        MODES
            .into_iter()
            .enumerate()
            .map(|(i, m)| (i + 1, m))
            .collect::<HashMap<_, _>>(),
    )?;
    m.add("HEADER", PyBytes::new(m.py(), &HEADER))
}
