//! Immutable scan entries. Identity includes authentication and profile, not RSSI.
use super::*;
use pyo3::types::PyString;
use std::cmp::Reverse;

#[derive(Clone, PartialEq, Eq)]
#[pyclass(frozen, eq, get_all, module = "poddesk._backend")]
struct Network {
    name: String,
    security: String,
    quality: Option<u8>,
    saved: bool,
    profile: String,
    supported: bool,
    auto: Option<bool>,
    connected: bool,
    folded: String,
}

impl Network {
    fn identity(&self) -> (&str, &str, &str, bool) {
        (&self.name, &self.security, &self.profile, self.saved)
    }

    fn order(&self) -> (Reverse<Option<u8>>, &str, &str) {
        (Reverse(self.quality), &self.folded, &self.security)
    }
}

#[pymethods]
impl Network {
    #[new]
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature=(name,security,quality,saved=false,profile="",supported=true,auto=None,connected=false))]
    fn new(
        name: &Bound<'_, PyString>,
        security: String,
        quality: Option<u8>,
        saved: bool,
        profile: &str,
        supported: bool,
        auto: Option<bool>,
        connected: bool,
    ) -> PyResult<Self> {
        Ok(Self {
            name: name.extract()?,
            security,
            quality,
            saved,
            profile: profile.into(),
            supported,
            auto,
            connected,
            folded: name.call_method0("casefold")?.extract()?,
        })
    }

    #[pyo3(signature=(auto,saved=None))]
    fn with_profile(&self, auto: Option<bool>, saved: Option<bool>) -> Self {
        Self {
            auto,
            saved: saved.unwrap_or(self.saved),
            ..self.clone()
        }
    }

    fn personal(&self) -> bool {
        matches!(
            self.security.as_str(),
            "wpa2-psk" | "wpa2/3-psk" | "wpa3-sae"
        )
    }

    fn joinable(&self) -> bool {
        self.supported
            && (self.saved || self.personal() || matches!(self.security.as_str(), "open" | "owe"))
    }

    fn public<'py>(&self, py: Python<'py>, key: &str) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        let label = match self.security.as_str() {
            "open" => "开放网络",
            "owe" => "增强开放网络",
            "wpa2-psk" => "WPA2",
            "wpa2/3-psk" => "WPA2 / WPA3",
            "wpa3-sae" => "WPA3",
            "802.1x" => "企业网络",
            "wep" => "WEP / WPA",
            _ => "其他安全类型",
        };
        out.set_item(intern!(py, "key"), key)?;
        out.set_item(intern!(py, "name"), &self.name)?;
        out.set_item(
            intern!(py, "profile"),
            if self.profile.is_empty() {
                &self.name
            } else {
                &self.profile
            },
        )?;
        out.set_item(intern!(py, "connected"), self.connected)?;
        out.set_item(intern!(py, "auto"), self.auto)?;
        out.set_item(intern!(py, "signal"), self.quality)?;
        out.set_item(intern!(py, "saved"), self.saved)?;
        out.set_item(intern!(py, "security"), label)?;
        out.set_item(intern!(py, "password"), self.personal())?;
        out.set_item(intern!(py, "open"), self.security == "open")?;
        out.set_item(intern!(py, "supported"), self.joinable())?;
        Ok(out)
    }
}

#[pyfunction]
fn scan_rows<'py>(
    py: Python<'py>,
    mut rows: Vec<Py<Network>>,
    prior: Option<Bound<'py, PyDict>>,
    token: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyList>)> {
    let mut entries = Vec::new();
    if let Some(prior) = &prior {
        entries.reserve(prior.len());
        for (key, row) in prior.iter() {
            entries.push((key, row.cast_into::<Network>()?));
        }
    }
    let mut previous: HashMap<_, _> = entries
        .iter()
        .map(|(key, row)| (row.get().identity(), key))
        .collect();
    rows.sort_by(|a, b| a.get().order().cmp(&b.get().order()));
    let table = PyDict::new(py);
    let public = PyList::empty(py);
    for row in &rows {
        let n = row.get();
        let key = if let Some(key) = previous.remove(&n.identity()) {
            key.clone()
        } else {
            token.call0()?
        };
        public.append(n.public(py, key.extract()?)?)?;
        table.set_item(key, row)?;
    }
    Ok((table, public))
}

#[pyfunction]
fn match_network(rows: Vec<Py<Network>>, target: &Network) -> Option<Py<Network>> {
    let mut matches = rows
        .into_iter()
        .filter(|n| n.get().supported && n.get().identity() == target.identity());
    let candidate = matches.next()?;
    matches.next().is_none().then_some(candidate)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Network>()?;
    m.add_function(wrap_pyfunction!(scan_rows, m)?)?;
    m.add_function(wrap_pyfunction!(match_network, m)?)
}
