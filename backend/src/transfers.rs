//! Protocol-scoped engine keys stay private. Public keys expire on removal.
use super::*;
use pyo3::types::{PyList, PyListMethods};

#[derive(Clone)]
struct Entry {
    key: String,
    module: String,
    raw: String,
    name: String,
    description: String,
}

#[derive(Default)]
pub(crate) struct Roster(IndexMap<(String, String), Entry>);

impl Roster {
    fn get(&self, key: &str) -> Option<&Entry> {
        self.0.values().find(|entry| entry.key == key)
    }

    pub fn has(&self, module: &str) -> bool {
        self.0.values().any(|e| e.module == module)
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn remove_module(&mut self, module: &str) {
        self.0.retain(|_, entry| entry.module != module);
    }

    pub fn decline(&mut self, host: Host<'_>) -> PyResult<()> {
        let player = player(host, "airdrop")?;
        self.0.retain(|_, entry| {
            if entry.module != "airdrop" {
                return true;
            }
            // The worker may have expired this request already.
            let _ = player.call_method1("answer", (&entry.raw, false));
            false
        });
        Ok(())
    }

    pub fn export<'py>(
        &self,
        py: Python<'py>,
        offers: bool,
        draining: bool,
    ) -> PyResult<Bound<'py, PyDict>> {
        let rows = PyDict::new(py);
        for e in self.0.values() {
            if draining && e.module == "airdrop" {
                continue;
            }
            let row = PyDict::new(py);
            row.set_item("key", &e.key)?;
            row.set_item("protocol", &e.module)?;
            row.set_item("name", &e.name)?;
            row.set_item(if offers { "summary" } else { "kind" }, &e.description)?;
            rows.set_item(&e.key, row)?;
        }
        Ok(rows)
    }
}

pub(crate) const FINAL: [&str; 8] = [
    "sent",
    "stored",
    "partial",
    "declined",
    "cancelled",
    "unconfirmed",
    "failed",
    "interrupted",
];

fn rank(phase: &str) -> Option<u8> {
    match phase {
        "queued" => Some(0),
        "asking" => Some(1),
        "sending" | "receiving" => Some(2),
        "finishing" => Some(3),
        p if FINAL.contains(&p) => Some(4),
        _ => None,
    }
}

fn allowed(old: &str, new: &str, incoming: bool) -> bool {
    rank(old) != Some(4)
        && rank(new) >= rank(old)
        && !matches!(
            (incoming, new),
            (true, "sent" | "sending" | "partial") | (false, "stored" | "receiving")
        )
}

struct Job {
    module: String,
    raw: String,
    target: Option<String>,
    incoming: bool,
    created: f64,
    phase: String,
    done: u64,
    total: Option<u64>,
    reason: String,
    can_cancel: bool,
    cancelling: bool,
    // Materialize fields only on change. This dict never escapes the controller.
    row: Py<PyDict>,
}

impl Job {
    fn snapshot<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let row = self.row.bind(py).copy()?;
        // Paths are the only mutable children. Each view owns a fresh list.
        let key = intern!(py, "paths");
        let paths = row.get_item(key)?.ok_or_else(stale)?;
        row.set_item(key, paths.cast::<PyList>()?.get_slice(0, paths.len()?))?;
        Ok(row)
    }

    fn advance(&mut self, e: Dict<'_>) -> PyResult<bool> {
        let py = e.py();
        let value = e.get_item(intern!(py, "phase"))?.ok_or_else(stale)?;
        let mut phase = value.extract::<&str>()?;
        if !allowed(&self.phase, phase, self.incoming) {
            return Ok(false);
        }
        let mut reason = optional::<String>(e, intern!(py, "reason"))?.unwrap_or_default();
        if reason == "unconfirmed" {
            phase = "unconfirmed";
        }
        if phase == "unconfirmed" {
            reason = "未收到最终回执，请先向对方核实".into();
        }
        let done = self
            .done
            .max(optional(e, intern!(py, "done"))?.unwrap_or(0));
        let total = optional::<u64>(e, intern!(py, "total"))?
            .filter(|n| *n > 0)
            .or(self.total);
        let cancel = !FINAL.contains(&phase)
            && !self.cancelling
            && optional(e, intern!(py, "can_cancel"))?.unwrap_or(self.can_cancel);
        if self.phase == phase
            && self.done == done
            && self.total == total
            && self.can_cancel == cancel
            && self.reason == reason
        {
            return Ok(false);
        }
        let row = self.row.bind(e.py());
        if phase == "stored" {
            let paths = optional::<Vec<String>>(e, "paths")?.unwrap_or_default();
            row.set_item("paths", paths)?;
        }
        if total != self.total {
            row.set_item("total", total)?;
            self.total = total;
        }
        if self.phase != phase {
            row.set_item("phase", phase)?;
            self.phase = phase.to_owned();
        }
        if self.done != done {
            row.set_item(intern!(py, "done"), done)?;
        }
        if self.can_cancel != cancel {
            row.set_item("can_cancel", cancel)?;
        }
        if self.reason != reason {
            row.set_item("reason", &reason)?;
            self.reason = reason;
        }
        self.done = done;
        self.can_cancel = cancel;
        Ok(true)
    }
}

#[derive(Default)]
pub(crate) struct Transfers {
    pub peers: Roster,
    pub offers: Roster,
    jobs: IndexMap<String, Job>,
    active: HashMap<(String, String), String>,
}

impl Transfers {
    pub fn busy(&self, module: Option<&str>) -> bool {
        match module {
            None => !self.active.is_empty(),
            Some(m) => self.active.keys().any(|(p, _)| p == m),
        }
    }

    pub fn roster_event(
        &mut self,
        host: Host<'_>,
        m: &str,
        kind: &str,
        e: Dict<'_>,
    ) -> PyResult<bool> {
        let offer = matches!(kind, "offer" | "expired");
        let rows = if offer {
            &mut self.offers.0
        } else {
            &mut self.peers.0
        };
        let raw = field(e, "key")?;
        let id = (m.to_owned(), raw);
        if matches!(kind, "gone" | "expired") {
            return Ok(rows.shift_remove(&id).is_some());
        }
        if self.active.contains_key(&id) {
            return Ok(false);
        }
        let name = field(e, "name")?;
        let description = if offer {
            field(e, "summary")?
        } else {
            optional(e, "kind")?.unwrap_or_else(|| "unknown".into())
        };
        if let Some(entry) = rows.get_mut(&id) {
            if entry.name == name && entry.description == description {
                return Ok(false);
            }
            entry.name = name;
            entry.description = description;
        } else {
            let entry = Entry {
                key: token(host)?,
                module: m.into(),
                raw: id.1.clone(),
                name,
                description,
            };
            rows.insert(id, entry);
        }
        Ok(true)
    }

    fn add(
        &mut self,
        host: Host<'_>,
        entry: Entry,
        target: Option<String>,
        paths: &[String],
        total: Option<u64>,
    ) -> PyResult<String> {
        let key = token(host)?;
        let created = host.call_method0("_wall_time")?.extract::<f64>()?;
        let incoming = target.is_none();
        let row = PyDict::new(host.py());
        row.set_item("key", &key)?;
        row.set_item("created", created)?;
        row.set_item("protocol", &entry.module)?;
        row.set_item("name", entry.name)?;
        row.set_item("summary", entry.description)?;
        row.set_item("incoming", incoming)?;
        row.set_item("phase", "queued")?;
        row.set_item("done", 0)?;
        row.set_item("total", total)?;
        row.set_item("can_cancel", false)?;
        row.set_item("reason", "")?;
        row.set_item("paths", paths)?;
        if let Some(t) = &target {
            row.set_item("target", t)?;
        }
        self.active
            .insert((entry.module.clone(), entry.raw.clone()), key.clone());
        self.jobs.insert(
            key.clone(),
            Job {
                module: entry.module,
                raw: entry.raw,
                created,
                target,
                incoming,
                phase: "queued".into(),
                done: 0,
                total,
                reason: String::new(),
                can_cancel: false,
                cancelling: false,
                row: row.unbind(),
            },
        );
        Ok(key)
    }

    pub fn restore(&mut self, rows: Dict<'_>) -> PyResult<()> {
        if !self.active.is_empty() {
            return Err(invalid("仍有进行中的传输"));
        }
        let mut jobs = IndexMap::new();
        for (key, row) in rows.iter() {
            let row = row.cast::<PyDict>()?;
            let phase = field(row, "phase")?;
            if !FINAL.contains(&phase.as_str()) {
                continue;
            }
            jobs.insert(
                key.extract()?,
                Job {
                    module: field(row, "protocol")?,
                    raw: String::new(),
                    target: None,
                    incoming: row.get_item("incoming")?.ok_or_else(stale)?.extract()?,
                    created: row.get_item("created")?.ok_or_else(stale)?.extract()?,
                    phase,
                    done: 0,
                    total: None,
                    reason: String::new(),
                    can_cancel: false,
                    cancelling: false,
                    row: row.copy()?.unbind(),
                },
            );
        }
        self.jobs = jobs;
        Ok(())
    }

    pub fn export<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        for (key, job) in &self.jobs {
            out.set_item(key, job.snapshot(py)?)?;
        }
        Ok(out)
    }

    pub fn view<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let mut jobs: Vec<_> = self.jobs.values().rev().collect();
        jobs.sort_by(|a, b| b.created.total_cmp(&a.created));
        let out = PyList::empty(py);
        for j in jobs {
            out.append(j.snapshot(py)?)?;
        }
        Ok(out)
    }

    pub fn cancel(&mut self, host: Host<'_>, key: &str) -> PyResult<()> {
        let job = self.jobs.get_mut(key).ok_or_else(stale)?;
        if !job.can_cancel {
            return Err(invalid("任务已结束或正在处理取消"));
        }
        player(host, &job.module)?.call_method1("cancel", (&job.raw,))?;
        job.cancelling = true;
        job.can_cancel = false;
        job.row.bind(host.py()).set_item("can_cancel", false)
    }
}

impl Controller {
    fn update(&mut self, host: Host<'_>, key: &str, e: Dict<'_>, now: f64) -> PyResult<()> {
        let job = self.transfers.jobs.get_mut(key).ok_or_else(stale)?;
        if !job.advance(e)? {
            return Ok(());
        }
        self.revision += 1;
        if !FINAL.contains(&job.phase.as_str()) {
            return Ok(());
        }
        self.transfers
            .active
            .remove(&(job.module.clone(), std::mem::take(&mut job.raw)));
        host.call_method1("_release", (key,))?;
        let t = &mut self.transfers;
        if t.jobs.len() > t.active.len() + 100 {
            if let Some(i) = t
                .jobs
                .values()
                .position(|j| FINAL.contains(&j.phase.as_str()))
            {
                t.jobs.shift_remove_index(i);
            }
        }
        if !self.demo && !host.getattr("history")?.is_none() {
            let rows = t.export(host.py())?;
            if !host.call_method1("_save", (rows,))?.is_truthy()? {
                self.notify("无法保存传输记录，请检查用户目录", now);
            }
        }
        Ok(())
    }

    pub fn feedback(&mut self, host: Host<'_>, m: &str, e: Dict<'_>, now: f64) -> PyResult<()> {
        let id = (m.to_owned(), field(e, "key")?);
        if let Some(key) = self.transfers.active.get(&id).cloned() {
            self.update(host, &key, e, now)?;
            if m == "airdrop" && self.airdrop_mode == "off" && !self.transfers.busy(Some(m)) {
                self.stop(host, m, "未开启", now)?;
            }
        }
        Ok(())
    }

    fn finish(
        &mut self,
        host: Host<'_>,
        key: &str,
        phase: &str,
        reason: &str,
        now: f64,
    ) -> PyResult<()> {
        let e = PyDict::new(host.py());
        e.set_item("phase", phase)?;
        e.set_item("reason", reason)?;
        self.update(host, key, &e, now)
    }

    pub fn interrupt(&mut self, host: Host<'_>, m: &str, now: f64) -> PyResult<()> {
        let t = &mut self.transfers;
        t.peers.remove_module(m);
        t.offers.remove_module(m);
        let keys: Vec<_> = t
            .active
            .iter()
            .filter(|((p, _), _)| p == m)
            .map(|(_, key)| key.clone())
            .collect();
        for key in keys {
            self.finish(
                host,
                &key,
                "interrupted",
                "引擎中断，请先核实对方是否收到",
                now,
            )?;
        }
        Ok(())
    }

    pub fn answer(&mut self, host: Host<'_>, cmd: Dict<'_>, now: f64) -> PyResult<()> {
        let key = field(cmd, "offer")?;
        let entry = self.transfers.offers.get(&key).ok_or_else(stale)?.clone();
        let accept = flag(cmd, "accept")?;
        if accept && self.switching() {
            return Err(invalid("Wi-Fi 正在切换，请稍后接收"));
        }
        player(host, &entry.module)?.call_method1("answer", (&entry.raw, accept))?;
        self.transfers
            .offers
            .0
            .shift_remove(&(entry.module.clone(), entry.raw.clone()));
        let job = self.transfers.add(host, entry, None, &[], None)?;
        if !accept {
            self.finish(host, &job, "declined", "", now)?;
        }
        Ok(())
    }

    pub fn send(&mut self, host: Host<'_>, cmd: Dict<'_>, direct: bool, now: f64) -> PyResult<()> {
        if self.switching() {
            return Err(invalid("Wi-Fi 正在切换，请稍后发送"));
        }
        if !direct
            && (host.getattr("files")?.len()? == 0
                || optional(cmd, "batch_rev")? != Some(self.batch))
        {
            return Err(invalid("待发批次已变化，请检查文件后重新发送"));
        }
        let keys: IndexSet<String> = if !direct && cmd.contains("targets")? {
            cmd.get_item("targets")?
                .ok_or_else(stale)?
                .extract::<Vec<String>>()?
                .into_iter()
                .collect()
        } else {
            IndexSet::from([field(cmd, "target")?])
        };
        let offline = || invalid("目标已离线或发生变化，请重新选择");
        if keys.is_empty() {
            return Err(offline());
        }
        let peers: Vec<_> = keys
            .iter()
            .map(|key| self.transfers.peers.get(key).cloned().ok_or_else(offline))
            .collect::<PyResult<_>>()?;
        if self.airdrop_mode == "off" && peers.iter().any(|p| p.module == "airdrop") {
            return Err(invalid("AirDrop 已关闭"));
        }
        if self.transfers.active.values().any(|key| {
            self.transfers.jobs[key]
                .target
                .as_ref()
                .is_some_and(|t| keys.contains(t))
        }) {
            return Err(invalid("目标设备已有进行中的投送，请等待完成"));
        }
        let (items, paths, summary, total): (Py<PyList>, Vec<String>, String, u64) =
            host.call_method1("_prepare", (cmd, direct))?.extract()?;
        let mut submitted = 0;
        let mut reason = String::new();
        for mut entry in peers {
            let target = entry.key.clone();
            let peer_raw = std::mem::replace(&mut entry.raw, token(host)?);
            entry.description = summary.clone();
            let key = self
                .transfers
                .add(host, entry, Some(target), &paths, Some(total))?;
            let job = &self.transfers.jobs[&key];
            let result = host.call_method1(
                "_submit",
                (
                    &job.module,
                    &job.raw,
                    &key,
                    peer_raw,
                    &items,
                    &paths,
                    self.demo,
                ),
            );
            match result {
                Ok(_) => submitted += 1,
                Err(err) => {
                    reason = if err.is_instance_of::<PyValueError>(host.py()) {
                        err.value(host.py()).to_string()
                    } else {
                        "无法提交，请核实设备和文件".into()
                    };
                    job.row
                        .bind(host.py())
                        .set_item("total", host.py().None())?;
                    self.finish(host, &key, "failed", &reason, now)?;
                }
            }
        }
        if submitted > 0 && !direct {
            host.getattr("files")?.call_method0("clear")?;
            self.batch += 1;
        }
        self.notify(
            if submitted == 0 {
                &reason
            } else if submitted != keys.len() {
                "部分任务未能提交，请查看传输记录，避免重复发送"
            } else {
                "已提交发送，等待对方响应"
            },
            now,
        );
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn receipts_are_terminal_and_directional() {
        for phase in FINAL {
            assert!(!allowed(phase, "sending", false));
            assert!(!allowed(phase, "stored", true));
        }
        assert!(!allowed("finishing", "sending", false));
        assert!(!allowed("asking", "unknown", false));
        assert!(!allowed("queued", "sent", true));
        assert!(!allowed("queued", "stored", false));
        assert!(allowed("finishing", "unconfirmed", false));
    }
}
