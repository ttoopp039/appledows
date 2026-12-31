use super::*;

impl Controller {
    pub fn start(
        &mut self,
        host: Host<'_>,
        m: &str,
        wake: bool,
        standby: bool,
        now: f64,
    ) -> PyResult<()> {
        if self.generations.contains_key(m) {
            return Ok(());
        }
        self.status.insert(m.into(), "正在连接…".into());
        if m == "ear" && !self.demo {
            let (link, detail) = if standby {
                ("waiting", "等待 Windows 连接 AirPods")
            } else {
                ("starting", "正在检查系统蓝牙…")
            };
            host.getattr("pods")?.set_item("link", link)?;
            self.status.insert(m.into(), detail.into());
        }
        if m == "airdrop" && !self.demo {
            self.wireless(
                if wake { "starting" } else { "passive" },
                "正在启动 AirDrop 引擎…",
                now + 10.0,
            );
        }
        let id = token(host)?;
        self.generations.insert(m.into(), id.clone());
        if let Err(err) = host.call_method1("_start", (m, id, self.demo, standby)) {
            self.stop(host, m, "启动失败", now)?;
            return Err(err);
        }
        if m == "airdrop" {
            self.airdrop_mode = "always".into();
        }
        Ok(())
    }

    pub fn stop(&mut self, host: Host<'_>, m: &str, detail: &str, now: f64) -> PyResult<()> {
        if m == "airdrop" {
            self.airdrop_mode = "off".into();
            self.until = None;
            self.airdrop_seconds = None;
            self.awdl = "off".into();
            self.preparing = false;
            self.link_due = 0.0;
        }
        self.generations.remove(m);
        self.status.insert(m.into(), detail.into());
        host.call_method1("_stop", (m,))?;
        self.interrupt(host, m, now)
    }

    fn reset(&mut self, host: Host<'_>, demo: bool, now: f64) -> PyResult<()> {
        if self.active(None) || !self.transfers.offers.is_empty() || self.switching() {
            return Err(invalid("请等当前任务完成或取消后再切换"));
        }
        self.close(host, now)?;
        self.transfers = Transfers::default();
        self.batch += 1;
        self.demo = demo;
        let rows = host.call_method1("_reset_files", (demo,))?;
        if !rows.is_none() {
            self.transfers.restore(rows.cast::<PyDict>()?)?;
        }
        if demo {
            for m in MODULES {
                self.start(host, m, false, false, now)?;
            }
        }
        self.notify(
            if demo {
                "演示模式 · 不会访问设备或传输文件"
            } else {
                "已退出演示，所有连接已关闭"
            },
            now,
        );
        Ok(())
    }

    fn ear_device(&self, host: Host<'_>, cmd: Dict<'_>, attach: bool) -> PyResult<()> {
        let key = field(cmd, "device")?;
        let devices = host.getattr("pods")?.get_item("devices")?;
        for value in devices.try_iter()? {
            let row = value?;
            let d = row.cast::<PyDict>()?;
            if field(d, "key")? != key {
                continue;
            }
            let kind = optional::<String>(d, "kind")?.unwrap_or_else(|| "paired".into());
            if !(kind == "paired" && optional(d, "audio")?.unwrap_or(true)
                || !attach && kind == "broadcast")
            {
                return Err(invalid("请先在 Windows 中配对蓝牙耳机"));
            }
            player(host, "ear")?.call_method1(if attach { "attach" } else { "select" }, (key,))?;
            return Ok(());
        }
        Err(invalid("耳机已不在列表中"))
    }

    fn smart_switch(&self, host: Host<'_>, cmd: Dict<'_>) -> PyResult<()> {
        if self.demo || !self.generations.contains_key("ear") {
            return Err(stale());
        }
        let action = field(cmd, "action")?;
        let epoch = field(cmd, "epoch")?;
        let device = field(cmd, "device")?;
        let settings = PyDict::new(cmd.py());
        match action.as_str() {
            "configure" => {
                let obj = cmd.get_item("settings")?.ok_or_else(stale)?;
                for (key, v) in obj.cast::<PyDict>()?.iter() {
                    let k = key.extract::<String>()?;
                    let valid = match k.as_str() {
                        "smart_switch_enabled"
                        | "auto_claim"
                        | "pause_other"
                        | "auto_reconnect"
                        | "auto_release"
                        | "ignore_notifications"
                        | "release_when_idle" => v.is_instance_of::<pyo3::types::PyBool>(),
                        "idle_release_timeout" => {
                            v.is_exact_instance_of::<pyo3::types::PyInt>()
                                && v.extract::<u32>().is_ok_and(|n| (30..=1800).contains(&n))
                        }
                        _ => false,
                    };
                    if !valid {
                        return Err(invalid("流转设置无效"));
                    }
                    settings.set_item(k, v)?;
                }
                if settings.is_empty() {
                    return Err(stale());
                }
            }
            "claim" | "release" | "disconnect" | "prepare_dual" if !cmd.contains("settings")? => {}
            _ => return Err(invalid("未知流转操作")),
        }
        let pods = host.getattr("pods")?;
        let p = pods.cast::<PyDict>()?;
        if epoch != field(p, "epoch")? {
            return Err(stale());
        }
        let disabling = optional::<bool>(&settings, "smart_switch_enabled")? == Some(false);
        for row in pods.get_item("devices")?.try_iter()? {
            let item = row?;
            let d = item.cast::<PyDict>()?;
            if field(d, "key")? == device
                && field(d, "kind")? == "paired"
                && flag(d, "selected")?
                && (disabling
                    || (flag(d, "active")?
                        && !epoch.is_empty()
                        && field(p, "source")? == "aap"
                        && field(p, "link")? == "ready"))
            {
                player(host, "ear")?.call_method1("smart", (device, epoch, action, settings))?;
                return Ok(());
            }
        }
        Err(stale())
    }

    fn ear_control(&mut self, host: Host<'_>, cmd: Dict<'_>, media: bool) -> PyResult<()> {
        let pods = host.getattr("pods")?;
        let p = pods.cast::<PyDict>()?;
        let epoch = field(cmd, "epoch")?;
        let ready = !epoch.is_empty()
            && field(p, "epoch")? == epoch
            && field(p, "link")? == "ready"
            && field(p, "source")? == if self.demo { "demo" } else { "aap" };
        if media {
            if !ready || self.demo || optional(p, "ear_detection")? == Some(false) {
                return Err(invalid("仅在真实耳机会话已就绪且入耳检测可用时才能开启"));
            }
            let id = self.generations.get("ear").ok_or_else(stale)?;
            host.call_method1("_media", (flag(cmd, "enabled")?, id))?;
        } else {
            let mode = field(cmd, "mode")?;
            if !ready
                || p.get_item("pending")?.is_some_and(|v| !v.is_none())
                || !matches!(mode.as_str(), "anc" | "adaptive" | "transparency" | "off")
                || !p.get_item("allowed")?.ok_or_else(stale)?.contains(&mode)?
            {
                return Err(invalid("耳机会话已变更或该模式不可用"));
            }
            player(host, "ear")?.call_method1("set_mode", (epoch, &mode))?;
            p.set_item("pending", mode)?;
        }
        Ok(())
    }

    pub fn command(&mut self, host: Host<'_>, cmd: Dict<'_>, now: f64) -> PyResult<()> {
        let op = field(cmd, "op")?;
        match op.as_str() {
            "demo" => {
                let demo = flag(cmd, "enabled")?;
                if demo != self.demo {
                    self.reset(host, demo, now)?;
                }
            }
            "scenario" => {
                if !self.demo {
                    return Err(invalid("请先开启演示"));
                }
                let name = field(cmd, "name")?;
                if !matches!(
                    name.as_str(),
                    "overlap" | "unconfirmed" | "switch" | "readonly" | "headphone" | "offline"
                ) {
                    return Err(invalid("未知演示场景"));
                }
                self.reset(host, true, now)?;
                for m in MODULES {
                    player(host, m)?.call_method1("scenario", (&name,))?;
                }
                if name == "unconfirmed" {
                    self.notify("演示 · 选中任意目标发送，模拟最终回执丢失", now);
                }
            }
            "audio" => {
                if !self.generations.contains_key("audio") {
                    self.generations.insert("audio".into(), token(host)?);
                }
                host.call_method1("_audio", (cmd, self.demo, &self.generations["audio"]))?;
            }
            "wifi" => self.wifi(host, cmd)?,
            "airdrop" => {
                self.set_airdrop(host, &field(cmd, "mode")?, flag(cmd, "allow_wake")?, now)?
            }
            "toggle" => {
                let m = field(cmd, "module")?;
                if !MODULES.contains(&m.as_str()) {
                    return Err(invalid("不支持的模块"));
                }
                let enable = flag(cmd, "enabled")?;
                if m == "airdrop" {
                    self.set_airdrop(
                        host,
                        if enable { "always" } else { "off" },
                        flag(cmd, "allow_wake")?,
                        now,
                    )?;
                } else if enable {
                    if m == "ear" && host.getattr("pods")?.get_item("link")?.eq("waiting")? {
                        self.stop(host, &m, "未开启", now)?;
                    }
                    self.start(host, &m, false, false, now)?;
                } else {
                    if self.active(Some(&m)) {
                        return Err(invalid("仍有进行中的传输，请先完成或取消"));
                    }
                    self.stop(host, &m, "未开启", now)?;
                }
            }
            "wake" => {
                if self.awdl != "retry" {
                    return Err(invalid("当前无需重新连接无线接口"));
                }
                self.wake(host, now)?;
            }
            "sound_settings" | "bluetooth_settings" | "open_folder" => {
                if op == "bluetooth_settings"
                    && (self.demo || !self.generations.contains_key("ear"))
                {
                    return Err(invalid("请在真实模式下开启耳机功能"));
                }
                if op == "open_folder" && self.demo {
                    return Err(invalid("演示模式没有实际接收文件"));
                }
                if !self.demo {
                    host.call_method1("_open", (op,))?;
                }
            }
            "stage" | "clear" | "remove" => {
                if host.call_method1("_stage", (cmd,))?.is_truthy()? {
                    self.batch += 1;
                }
            }
            "send" | "direct_send" => self.send(host, cmd, op == "direct_send", now)?,
            "answer" => self.answer(host, cmd, now)?,
            "cancel" => {
                self.transfers.cancel(host, &field(cmd, "job")?)?;
                self.notify("已请求取消，等待引擎结果", now);
            }
            "follow_ear" => {
                if !self.demo {
                    self.start(host, "ear", false, true, now)?;
                }
            }
            "smart_switch" => self.smart_switch(host, cmd)?,
            "ear_search" => {
                if host.getattr("pods")?.get_item("link")?.eq("waiting")? {
                    self.stop(host, "ear", "未开启", now)?;
                }
                self.start(host, "ear", false, false, now)?;
                player(host, "ear")?.call_method0("search")?;
            }
            "attach" | "ear_select" => self.ear_device(host, cmd, op == "attach")?,
            "media" | "mode" => self.ear_control(host, cmd, op == "media")?,
            _ => return Err(invalid("不支持的操作")),
        }
        Ok(())
    }
}
