//! AirDrop visibility, one-shot AWDL authorization and Wi-Fi exclusion.
use super::*;

fn duration(mode: &str) -> Option<u32> {
    match mode {
        "5min" => Some(300),
        "10min" => Some(600),
        "15min" => Some(900),
        "20min" => Some(1200),
        "25min" => Some(1500),
        "30min" => Some(1800),
        _ => None,
    }
}

impl Controller {
    pub fn switching(&self) -> bool {
        !matches!(self.wifi_busy.as_str(), "" | "scan" | "status")
    }

    pub fn wifi(&mut self, host: Host<'_>, cmd: Dict<'_>) -> PyResult<()> {
        let action = field(cmd, "action")?;
        let read = matches!(action.as_str(), "scan" | "status");
        let blocked = self.transfers.busy(None) || !self.transfers.offers.is_empty();
        if action == "warmup" {
            if !self.demo
                && !blocked
                && self.awdl == "off"
                && !self.generations.contains_key("wifi")
            {
                host.call_method0("_warmup")?;
            }
            return Ok(());
        }
        host.call_method0("_cancel_warmup")?;
        if !read
            && !matches!(
                action.as_str(),
                "connect" | "disconnect" | "power" | "auto" | "forget"
            )
        {
            return Err(invalid("不支持的 Wi-Fi 操作"));
        }
        if matches!(action.as_str(), "power" | "auto")
            && !cmd
                .get_item("enabled")?
                .is_some_and(|v| v.is_instance_of::<pyo3::types::PyBool>())
        {
            return Err(invalid("请选择开关状态"));
        }
        if !read && self.pending_link() {
            return Err(invalid("请等待无线接口就绪"));
        }
        let busy = !self.wifi_busy.is_empty();
        if busy && (self.switching() || action == "status" || action == self.wifi_busy) {
            if read {
                return Ok(());
            }
            return Err(invalid("请等待当前 Wi-Fi 操作完成"));
        }
        if !self.demo && blocked {
            return Err(invalid("请在投送和来件请求处理完毕后操作 Wi-Fi"));
        }
        if busy || !self.generations.contains_key("wifi") {
            let gen_id = token(host)?;
            self.generations.insert("wifi".into(), gen_id);
        }
        // Pass the borrowed command directly to the adapter. Never retain credentials.
        let started = host
            .call_method1("_wifi", (cmd, self.demo, &self.generations["wifi"]))?
            .is_truthy()?;
        self.wifi_busy = if started { action } else { String::new() };
        Ok(())
    }

    pub fn set_airdrop(
        &mut self,
        host: Host<'_>,
        mode: &str,
        wake: bool,
        now: f64,
    ) -> PyResult<()> {
        if mode == "off" {
            return self.close_airdrop(host, now);
        }
        let seconds = duration(mode);
        if seconds.is_none() && mode != "always" {
            return Err(invalid("请选择 AirDrop 允许时长"));
        }
        if self.switching() {
            return Err(invalid("Wi-Fi 正在切换，请稍后开启 AirDrop"));
        }
        host.call_method0("_cancel_warmup")?;
        self.start(host, "airdrop", wake, false, now)?;
        self.airdrop_mode = mode.to_owned();
        self.airdrop_seconds = seconds;
        self.until = seconds.map(|n| now + f64::from(n));
        Ok(())
    }

    fn close_airdrop(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        if !self.transfers.busy(Some("airdrop")) {
            return self.stop(host, "airdrop", "未开启", now);
        }
        self.airdrop_mode = "off".into();
        self.until = None;
        self.airdrop_seconds = None;
        self.transfers.offers.decline(host)
    }

    pub fn expire(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        if let Some(until) = self.until {
            let secs = (until - now).ceil() as u32;
            if secs == 0 {
                self.close_airdrop(host, now)?;
                self.notify("AirDrop 定时已到，已停止新投送", now);
            } else if Some(secs) != self.airdrop_seconds {
                self.airdrop_seconds = Some(secs);
                self.revision += 1;
            }
        }
        Ok(())
    }

    pub fn wireless(&mut self, state: &str, detail: &str, due: f64) {
        self.awdl = state.into();
        self.preparing = matches!(
            state,
            "starting" | "passive" | "probing" | "waiting" | "linked"
        );
        self.link_due = due;
        self.status.insert("airdrop".into(), detail.into());
        self.revision += 1;
    }

    pub fn link(&mut self, host: Host<'_>, state: &str, now: f64) -> PyResult<()> {
        match (state, self.awdl.as_str()) {
            ("ready", "starting") if now < self.link_due => {
                self.wireless("probing", "正在检测 AWDL 无线接口…", now + 1.5)
            }
            ("ready", "passive" | "expired" | "starting") => {
                self.wireless("retry", "等待可用的 AWDL 无线接口", 0.0)
            }
            ("up", s) if s != "linked" => self.wireless("linked", "AWDL 已连接，正在准备接收", 0.0),
            ("down", "linked") => {
                host.setattr("radio", host.py().None())?;
                self.wireless("retry", "AWDL 已断开，可重新连接", 0.0);
            }
            _ => {}
        }
        Ok(())
    }

    pub fn wake(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        if self.demo
            || self.airdrop_mode == "off"
            || !matches!(self.awdl.as_str(), "probing" | "retry")
        {
            return Ok(());
        }
        if self.transfers.busy(None)
            || !self.transfers.offers.is_empty()
            || !self.wifi_busy.is_empty()
        {
            self.wireless("retry", "有传输或收件请求，暂不切换无线接口", 0.0);
            return Ok(());
        }
        let (state, msg): (String, String) = host.call_method0("_wake")?.extract()?;
        self.wireless(&state, &msg, now + 15.0);
        Ok(())
    }

    fn pending_link(&self) -> bool {
        matches!(self.awdl.as_str(), "starting" | "probing" | "waiting")
    }

    pub fn timers(&mut self, host: Host<'_>, now: f64) -> PyResult<()> {
        self.expire(host, now)?;
        if self.pending_link() && now >= self.link_due {
            if self.awdl == "starting" {
                self.wireless("expired", "AirDrop 引擎启动超时，请关闭后重试", 0.0);
            } else if self.awdl == "waiting"
                || now > self.link_due + 3.0
                || self.airdrop_mode == "off"
            {
                self.wireless("retry", "AWDL 仍未连接，请检查无线模式、网卡和驱动", 0.0);
            } else {
                self.wake(host, now)?;
            }
        }
        if !host.getattr("radio")?.is_none()
            && (self.transfers.busy(Some("airdrop")) || self.transfers.offers.has("airdrop"))
        {
            if let Some(issue) = host.call_method0("_touch")?.extract::<Option<String>>()? {
                self.notify(&issue, now);
            }
        }
        if !self.notice.is_empty() && now >= self.deadline {
            self.notify("", now);
        }
        Ok(())
    }

    pub fn next_due(&self, host: Host<'_>) -> PyResult<Option<f64>> {
        let mut due = f64::INFINITY;
        if self.pending_link() {
            due = due.min(self.link_due);
        }
        if !self.notice.is_empty() {
            due = due.min(self.deadline);
        }
        if let (Some(until), Some(seconds)) = (self.until, self.airdrop_seconds) {
            due = due.min(until - f64::from(seconds) + 1.0);
        }
        if self.transfers.busy(Some("airdrop")) || self.transfers.offers.has("airdrop") {
            let radio = host.getattr("radio")?;
            if !radio.is_none() && !radio.getattr("pid")?.is_none() {
                due = due.min(radio.getattr("due")?.extract()?);
            }
        }
        Ok(due.is_finite().then_some(due))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_exact_five_minute_steps() {
        for n in 0..=31 {
            assert_eq!(
                duration(&format!("{n}min")),
                (n > 0 && n % 5 == 0).then_some(n * 60)
            );
        }
        assert_eq!(duration("05min"), None);
    }
}
