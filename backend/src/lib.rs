//! Single-writer desktop controller. No service threads or Python callbacks are
//! retained here. The adapter host is borrowed only for the current operation.
mod commands;
mod ear;
mod routing;
mod networks;
mod transfers;
mod wireless;

use indexmap::{IndexMap, IndexSet};
use pyo3::exceptions::PyValueError;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyDictMethods, PyList};
use std::collections::HashMap;
use transfers::Transfers;

type Host<'py> = &'py Bound<'py, PyAny>;
type Dict<'py> = &'py Bound<'py, PyDict>;
const MODULES: [&str; 3] = ["airdrop", "localsend", "ear"];

fn invalid(msg: &str) -> PyErr {
    PyValueError::new_err(msg.to_owned())
}
fn stale() -> PyErr {
    invalid("操作对象已失效，请重新选择")
}
fn field(d: Dict<'_>, k: &str) -> PyResult<String> {
    d.get_item(k)?.ok_or_else(stale)?.extract()
}
fn optional<'py, T>(d: Dict<'py>, k: impl IntoPyObject<'py>) -> PyResult<Option<T>>
where
    T: for<'a> FromPyObject<'a, 'py, Error = PyErr>,
{
    match d.get_item(k)? {
        Some(v) if !v.is_none() => Ok(Some(v.extract()?)),
        _ => Ok(None),
    }
}
fn flag(d: Dict<'_>, k: &str) -> PyResult<bool> {
    Ok(d.get_item(k)?
        .is_some_and(|v| v.is(&pyo3::types::PyBool::new(d.py(), true))))
}
fn token(host: Host<'_>) -> PyResult<String> {
    host.call_method0("_token")?.extract()
}
fn player<'py>(host: Host<'py>, m: &str) -> PyResult<Bound<'py, PyAny>> {
    host.getattr("players")?.get_item(m)
}

// Only JSON containers can be mutable in adapter messages.
fn snapshot<'py>(v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    copy_value(v, 0)
}

fn copy_value<'py>(v: &Bound<'py, PyAny>, depth: u8) -> PyResult<Bound<'py, PyAny>> {
    if depth > 32 {
        return Err(invalid("设备状态嵌套过深"));
    }
    if let Ok(d) = v.cast::<PyDict>() {
        let out = PyDict::new(v.py());
        for (k, x) in d.iter() {
            out.set_item(k, copy_value(&x, depth + 1)?)?;
        }
        Ok(out.into_any())
    } else if let Ok(list) = v.cast::<PyList>() {
        let out = PyList::empty(v.py());
        for x in list.iter() {
            out.append(copy_value(&x, depth + 1)?)?;
        }
        Ok(out.into_any())
    } else {
        Ok(v.clone())
    }
}

#[pyclass(module = "poddesk._backend")]
struct Controller {
    #[pyo3(get)]
    revision: u64,
    #[pyo3(get)]
    batch: u64,
    #[pyo3(get)]
    demo: bool,
    #[pyo3(get)]
    notice: String,
    deadline: f64,
    #[pyo3(get)]
    generations: HashMap<String, String>,
    #[pyo3(get)]
    status: HashMap<String, String>,
    #[pyo3(get)]
    awdl: String,
    preparing: bool,
    link_due: f64,
    #[pyo3(get)]
    airdrop_mode: String,
    #[pyo3(get)]
    airdrop_seconds: Option<u32>,
    until: Option<f64>,
    wifi_busy: String,
    seen: IndexSet<String>,
    transfers: Transfers,
}

#[pymethods]
impl Controller {
    #[new]
    fn new() -> Self {
        Self {
            revision: 0,
            batch: 0,
            demo: false,
            notice: String::new(),
            deadline: 0.0,
            generations: HashMap::new(),
            status: MODULES
                .iter()
                .map(|m| (m.to_string(), "未开启".into()))
                .collect(),
            awdl: "off".into(),
            preparing: false,
            link_due: 0.0,
            airdrop_mode: "off".into(),
            airdrop_seconds: None,
            until: None,
            wifi_busy: String::new(),
            seen: IndexSet::new(),
            transfers: Transfers::default(),
        }
    }

    #[getter]
    fn jobs<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        self.transfers.export(py)
    }

    #[getter]
    fn targets<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        self.transfers.peers.export(py, false, false)
    }

    #[getter]
    fn offers<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        self.transfers.offers.export(py, true, false)
    }

    #[pyo3(signature=(module=None))]
    fn active(&self, module: Option<&str>) -> bool {
        self.transfers.busy(module)
    }

    fn restore(&mut self, rows: Dict<'_>) -> PyResult<()> {
        self.transfers.restore(rows)?;
        self.revision += 1;
        Ok(())
    }

    fn tell(&mut self, msg: &str, now: f64) {
        self.notify(msg, now);
    }

    fn tick(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        self.timers(host, now)?;
        host.call_method1("_tick", (self.demo,))?;
        Ok(())
    }

    fn next_deadline(&self, host: Host<'_>) -> PyResult<Option<f64>> {
        self.next_due(host)
    }

    fn close(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        self.generations.remove("audio");
        self.generations.remove("wifi");
        self.wifi_busy.clear();
        host.call_method0("_close_sessions")?;
        for m in MODULES {
            if self.generations.contains_key(m) {
                self.stop(host, m, "未开启", now)?;
            }
        }
        self.revision += 1;
        Ok(())
    }

    fn dispatch(&mut self, host: Host<'_>, cmd: Dict<'_>, now: f64) -> PyResult<()> {
        self.expire(host, now)?;
        if let Some(id) = cmd.get_item("id")?.filter(|v| !v.is_none()) {
            let id = id.str()?.to_string();
            if !id.is_empty() {
                if !self.seen.insert(id) {
                    return Ok(());
                }
                if self.seen.len() > 1024 {
                    self.seen.shift_remove_index(0);
                }
            }
        }
        self.revision += 1;
        self.command(host, cmd, now)
    }

    fn receive(
        &mut self,
        host: Host<'_>,
        m: &str,
        generation: &str,
        e: Dict<'_>,
        now: f64,
    ) -> PyResult<()> {
        if m == "airdrop" {
            self.expire(host, now)?;
        }
        if self.generations.get(m).map(String::as_str) != Some(generation) {
            return Ok(());
        }
        let event = e.get_item(intern!(e.py(), "event"))?.ok_or_else(stale)?;
        let kind = event.extract::<&str>()?;
        match (m, kind) {
            ("audio", "audio") | ("wifi", "wifi") => {
                let result = e.get_item("result")?.ok_or_else(stale)?;
                let row = result.cast::<PyDict>()?;
                if m == "wifi" {
                    self.wifi_busy = field(row, "busy")?;
                }
                if let Some(issue) = optional::<String>(row, "issue")? {
                    if !issue.is_empty() && (m == "wifi" || self.notice.is_empty()) {
                        self.notify(&issue, now);
                    }
                }
                host.setattr(m, snapshot(&result)?)?;
            }
            ("airdrop", "offer") if self.airdrop_mode == "off" => {
                let _ = player(host, m)?.call_method1("answer", (field(e, "key")?, false));
                return Ok(());
            }
            ("airdrop", "awdl") if !self.demo => return self.link(host, &field(e, "state")?, now),
            (_, "status") => {
                self.status.insert(m.into(), field(e, "detail")?);
                if m == "airdrop" {
                    self.preparing = flag(e, "preparing")?;
                }
            }
            (_, "stopped") => {
                let detail = field(e, "detail")?;
                self.stop(host, m, &detail, now)?;
                self.notify(&detail, now);
            }
            ("ear", "pods") => {
                host.call_method1(
                    "_pods",
                    (snapshot(&e.get_item("pods")?.ok_or_else(stale)?)?,),
                )?;
            }
            ("ear", "media_error") => {
                host.call_method1("_media_error", (field(e, "epoch")?,))?;
            }
            ("airdrop" | "localsend", "peer" | "gone" | "offer" | "expired") => {
                if !self.transfers.roster_event(host, m, kind, e)? {
                    return Ok(());
                }
            }
            ("airdrop" | "localsend", "job") => return self.feedback(host, m, e, now),
            _ => return Ok(()),
        }
        self.revision += 1;
        Ok(())
    }

    fn view<'py>(&self, py: Python<'py>, host: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        let draining = self.airdrop_mode == "off" && self.generations.contains_key("airdrop");
        let radios = PyDict::new(py);
        for m in MODULES {
            let status = PyDict::new(py);
            if m == "airdrop" && draining {
                status.set_item("enabled", false)?;
                status.set_item("detail", "已停止新投送，正在完成当前传输")?;
            } else {
                status.set_item("enabled", self.generations.contains_key(m))?;
                status.set_item("detail", &self.status[m])?;
                if m == "airdrop" {
                    status.set_item("preparing", self.preparing)?;
                }
            }
            radios.set_item(m, status)?;
        }
        out.set_item("radios", radios)?;
        out.set_item("demo", self.demo)?;
        out.set_item("notice", &self.notice)?;
        out.set_item("batch_rev", self.batch)?;
        out.set_item("airdrop_mode", &self.airdrop_mode)?;
        out.set_item("airdrop_seconds", self.airdrop_seconds)?;
        out.set_item("awdl", &self.awdl)?;
        out.set_item(
            "can_wake",
            self.awdl == "retry" && !self.active(None) && self.transfers.offers.is_empty(),
        )?;
        out.set_item(
            "targets",
            self.transfers.peers.export(py, false, draining)?.values(),
        )?;
        out.set_item("offers", self.offers(py)?.values())?;
        out.set_item("jobs", self.transfers.view(py)?)?;
        out.set_item("files", host.call_method0("_files_view")?)?;
        out.set_item("folder", host.getattr("folder")?.str()?)?;
        for key in ["wifi", "audio", "pods"] {
            out.set_item(key, snapshot(&host.getattr(key)?)?)?;
        }
        let pods = out.get_item("pods")?.ok_or_else(stale)?;
        pods.set_item("media", !host.getattr("media")?.is_none())?;
        pods.set_item("media_issue", host.getattr("media_error")?)?;
        Ok(out)
    }
}

impl Controller {
    fn notify(&mut self, msg: &str, now: f64) {
        self.notice = msg.into();
        self.deadline = now + 6.0;
        self.revision += 1;
    }
}

#[pymodule]
fn _backend(m: &Bound<'_, PyModule>) -> PyResult<()> {
    ear::register(m)?;
    m.add_class::<routing::WakeIntent>()?;
    networks::register(m)?;
    m.add_class::<Controller>()?;
    m.add("FINAL", transfers::FINAL.to_vec())?;
    Ok(())
}
