# 智能流转交付和验收

2026-12-30 · 桌面 Rust 源码扩展 + PodDeskBluetooth 0.7.0。结论为**用户已在测试版 4 确认双连接恢复，测试版 5 同一应用回切尚待实机验收**。默认关闭。已在 0.7.1 单独构建[智能流转测试版](SWITCH_DEMO.md)，正式版 exe 保持原样。

## 证据分层

1. **源码和协议对照**。PodPC、BikPods、AirBridge、LibrePods 都有音源、归属或对端交接的实现。当前协议使用 0x2E 活动列表、0x0E 音源位、0x09/0x06 归属、0x10/0x11 中继，严格检查长度、地址、对端状态和可识别的 OPACK 子集。0x20 作为麦克风占用保守处理。非公开协议，不能由此保证固件兼容性。[版本与许可](../THIRD_PARTY.md)。
2. **自动化**。纯 Rust 逻辑、模拟 HCI/SDP、Windows 本地命名管道配模拟主机、PyO3 调度与 Python 系统适配模拟验证。具体见下表。覆盖的播放与通话时序不代表真实出声。
3. **本机实测**。原服务启动日志 0.4.0.0。经授权备份并替换为 0.7.0.0，服务 Running、WinUSB 绑定、保护未触发，USB/IP 附加和 HCI 启动成功。旧版桌面曾正常占用 AAP，另一客户端被拒绝 170，释放后新扩展可握手、订阅、读取三项电量、佩戴、模式和 service_capabilities。实测 17 字节的单设备报告和 13 字节音源报告，识别 local 和 idle，无归属报告。Windows 目标容器、双声道默认输出、采集和媒体会话读取成功。
4. **一次授权的空闲连接实验**。自动接管、自动让出、空闲释放和自动重连均关闭。由真实 Desk.dispatch 启用单目标授权，发起一次 disconnect。探针约第 2.2 秒发出请求、第 6.1 秒确认已配对未连接。一次 attach 后第 8.3 秒收到 did_applied=true，第 10.2 秒 ready 且端点匹配。第 25.2 秒关闭实验授权。以上是一次运行中的相对时刻，不能用于推断切换延迟。did_applied 证明服务生成了匹配响应，不能证明对端采纳。
5. **手机手选复核**。实验开关关闭后，用户在 iPhone 手选该耳机。随后一次只读采样中，Windows 先连通、耳机报告双耳佩戴，约第 3.44 秒出现 remote 和 local 两项，随即 AAP 结束，HCI 断开原因 0x14（Remote Device Terminated Connection due to Low Resources），Windows 枚举确认已断开。没有收到可确认的归属变化。没有主动反抢。原因码未指出究竟哪种资源不足，不能推断连接上限或标识方案是否成功。此轮没有在授权持续开启时测试手机接入。
6. **未验收**。稳定双链路、真实接管/让出、两端同时起播、会议和来电、实际听感、无外放、iPhone ↔ iPad/Mac 不受影响、睡眠恢复、多副耳机和更多固件仍需实机。不能默认开启或宣传原生无缝切换。

## 0.7.1 桌面测试版

开发环境运行 `.venv\Scripts\python.exe switch_demo.py`。构建执行 `.venv\Scripts\python.exe build.py --switch-demo`。需要将单独编译的服务放在 build/smart-switch-0.7.0/poddesk-bluetooth.exe，并准备原项目所需的无线服务和投送引擎。输出在 dist/appledows-0.7.1-smart-switch-demo5，目录和压缩包均与正式版分开。运行桌面程序不会部署新服务，正式版和测试版共用单实例锁。

真实模式直接进入 AirPods，右上角打开「智能流转」。首次开启时新播放优先、自动接管、自动让出、空闲断开和自动重连均关闭。前四项可在界面分别打开，空闲断开为 90 秒。通知过滤和通话保护保持开启。离线演示隐藏入口。控制操作依赖实时回报，断开后面板保留对原耳机的重新连接和关闭操作。

测试版 2 新增独立的「新播放优先，尝试暂停另一端」。验证时只开此项，稳定双连接后观察两端播放器进度。测试覆盖手机起播时先确认电脑播放器暂停再让出、暂停未确认仍让出并提示、对端起播与链路丢失同时发生、电脑新媒体请求交接、对端流停止和超时。手机只走已有 Smart Routing 交接，未获得 iOS 播放器暂停回执，未修改或重启蓝牙服务。

测试版 3 根据用户实测的抖音 → 电脑成功、电脑暂停后原抖音视频无法恢复的问题修正回切。PodPC 的 AppAap.cs QuietTick 也记录了已打开的短视频应用可能不再发起接管。已在模拟协议中复现旧版漏发让出请求，并验证手机有新报告和没有新报告的两条路径。本机对 5 个 Windows 输出端点只读检查静音及会话枚举，未改变音量。测试版 3 的 iPhone 实际出声和同一条视频恢复仍待实机验收。

测试版 4 增加仅限选中耳机的一次性准备双连接操作。用户在测试版 3 阶段反馈连接一端会断开另一端。服务日志显示期间服务重启，之后在 22:55:21、22:56:26、22:57:29 三次出现对端断开 0x14。日志无法证实当次 SDP 是否命中。两版和已安装 0.7.0 服务二进制一致。测试版 4 不改变服务或驱动。用户随后反馈双连接已恢复，但原抖音视频仍无法切回。断开前与重连前的保护、授权撤销、仅重连一次、按钮与 Rust 调度均由自动化验证。

测试版 5 修复接管期间快速暂停、已见电脑音源却未收到新的归属报告、让出后无回执、手机起播与让出确认同时到达等模拟时序。旧的对端归属不再被当作新确认。真实日志未覆盖当时的归属事件，尚不能断定用户遇到的原因。测试时先用原服务打开新播放优先，按[随包复测步骤](SWITCH_DEMO.md)返回同一条视频。失败后先点「复制记录」。若有 return_audio 和 confirmed 但音源未变，需区分手机外放、无声和耳机实际播放。候选服务的空闲通知顺序仅经模拟 HCI 和帧测试验证。

测试版 6 结合 PodPC (`QuietTick` / `HandoffRelease` / `MediaInformationNewDevice`)、AirBridge (`emit_release` / non-301 category)、BikPods (`HciProxy.Identity` / `AVDTP SUSPEND` 路由保持与 L2CAP Echo nudge) 与 LibrePods 交叉排查后，补齐了五处根因修复：

1. **蓝牙服务 0.7.2 A2DP/AVDTP 路由暂停与恢复**：释放时主动发送 `AVDTP SUSPEND` 暂停 Windows A2DP 流、丢弃尾部静默包并发送 L2CAP Echo nudge 立即刷新完成计数；拦截并应答耳机主动发起的 `AVDTP SUSPEND`；在 `OWNS_CONNECTION=1`、单设备或租约结束时自动恢复 `AVDTP START`；电脑取得归属后 500ms 若仍未见本机音源则重启 A2DP 流。
2. **完整且有序的 Smart Routing 报文**：`Greet` 补发 `MediaInformationNewDevice(NA, NO, 100)` + `AddTiPi(0, 6)`；`Release` 对所有活跃对端先发 `MediaInfo(NO, 100)` + `NearbyScore(10, 0)`，最后才发 `OWNS_CONNECTION=0`；`decode_dict` 改为大小写不敏感并接受任意 `otherDeviceAudioCategory > 100`（如 iOS 的 `0x01C9`）。
3. **非 GSMTC 暂停让出与快速循环冷却**：无系统媒体信息的播放器持续播放后停止时，即使仍占着 WASAPI 句柄也在约 2.5 秒后让出（保留 `media=true && busy=true && !muted` 的静音片段保护）；确认本机主动空闲让出时不再触发 5 秒外部接管冷却（缩短为 1 秒）；恢复后清除陈旧的 `ownership_timeout`。
4. **多会话 GSMTC 与重连重问候**：`Monitor.listen` 检查所有 GSMTC 会话而非仅 `get_current_session()`；同一 AAP 会话内对端离开后重连会重新发送 `Greet`。
测试版 7 根据用户实机提供的 Demo 6（`PodDeskBluetooth 0.7.2`）轨迹定位并修复了 `+16.3s` 触发 `claim` 时 `n=2 -> n=0`、`interrupted`、`service_rejected` 的根因：

- **根因**：`wair-ipc::routing::roster()` 严格要求 `flags == [1, 0]`、`rows.len() == count * 8`、无重复地址且 `info1 <= 2`，任一不满足即返回 `None` 并把 `self.devices` 清空为 `[]`，导致桌面和服务端后续全部操作失败；同时 `devices != self.devices` 时无条件清空 `self.source` 造成 `+8.6s -> +15.1s` 的 `source=unknown` 空窗。
- **修复**：`roster()` 改为忽略 `flags`、容忍尾部字节、接受任意非零 `info1` 并按 MAC 去重；仅当音源设备离开列表时才清除 `source` / `streaming`；OPACK `value()` 补齐 `0x62`/`0x70..=0x92`/`0xC1`/`0xC2` 字段跳过。候选服务升至 `0.7.3` 并新增能力位 `roster_v2`（`[0xf7, 1, 4]`）。
测试版 8 根据用户实机反馈（Demo 7 + `0.7.3` 成功触发 iPhone「已经移到 Mac」弹窗，但电脑永久无声）及 `service.log` 日志排查结果：

- **根因**：`00:24:11.253` 触发 `AirPods sent AVDTP SUSPEND: stream held for other device` 与 L2CAP Echo nudge 后，Windows 11 (`10.0.26300`) 的 A2DP 栈停止发送所有音频包；而此前 `00:22:15 -> 00:22:40` 无拦截时 Windows 能正常应答 `AVDTP SUSPEND` 并在 4 秒后自动重新 `AVDTP START`。
- **修复**：候选服务 `PodDeskBluetooth 0.7.4` 移除 `avdtp_route_hold` / Echo nudge / `CheckOwnedStream`，恢复 HD Voice 之外的原生 AVDTP 行为；完整保留 `ordered_idle_release`、`Greet` 补发、`roster_v2` 与非 `301` 分类解析。
- **实机结论（Demo 8 + `0.7.4`）**：`service.log` (`00:35:11 -> 00:35:52`) 确认 Windows 11 的 A2DP `START`/`SUSPEND` 恢复正常不再无声，`roster_v2` 全程保持 `n=2` 稳定，且 `0x01C9` 分类解码成功识别手机起播。

测试版 9 根据 Demo 8 实机轨迹定位并修复了剩余两处问题：

- **主阻断（`owner=unknown` 死锁）**：Demo 8 整段 40 秒内耳机未主动发送 `0x09 0x06` 归属报告（`self.owns == None`），`wair-ipc::routing::Reports::known(pc)` 因此返回 `false`，导致 `wair-service` 与桌面端 `backend` 同时拦截了 `Claim` 与 `Release`（iPhone 灵动岛也未出现）。候选服务 **`PodDeskBluetooth 0.7.5`**（新增能力位 `known_without_owns` / `[0xf7, 1, 5]`）在双连接且已出现实时流状态或非空闲音源时解锁流转，保持单设备与通话保护不变，并在无 `0x09 0x06` 回执时按新的音源切换确认。
- **次要问题（`local_unconfirmed` 误报）**：Demo 8 `+14.4s` 播放器实际已暂停，但 `pause_confirmed` 调用 `_active_media(manager)[0]` 在原会话暂停后回退到了空闲的 `get_current_session()`。新增 `_pause_target` 跟踪原会话，并将 `STOPPED (3)` 一并视为已停止。
- **状态边界**：`0.7.5` 已由用户安装，并配合 `qa/diagnose_switch.py` 完成实机排查。

测试版 10 为**纯桌面端更新**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- **实机诊断结果（`diag-switch.log` + `--wake-test`）**：
  - 用户运行 `--wake-test`（在 `耳机 (AirPods Pro)` 静音占用 150ms WASAPI 独占模式）后，**`电脑 -> 手机 -> 电脑` 完全成功**。
  - `diag-switch.log` 同时证明了 `手机 -> 电脑 -> 手机` 卡顿/无声的根因：Chrome 暂停后仍保留 `active=1` 约 10 秒，期间 Windows 不会发送 `AVDTP SUSPEND`（直到 `active` 归零后 200ms 才发出）；且在 `pause_other` 模式下点击 iPhone 灵动岛回切（`lost`）未自动暂停电脑媒体。
- **修复**：在 `poddesk/audio.py` 新增 `reset_a2dp_stream(container, 0.15)`（仅操作 AirPods 立体声端点、不切默认输出），在 `poddesk/ear/routing.py` 双向接入（让出/暂停/归属切走时立即释放残留 `active=1`，`Claim` 后仍非本机音源时自动唤醒 `AVDTP START`）；在 `backend/src/routing.rs` 支持 `pause_other` 模式下意外归属丢失暂停电脑播放器。
- **状态边界**：Demo 10 实机复测在多次切换后触发 `01:15:02` 的 `AVDTP START rejected, error 0x13 (SEP_IN_USE)` 死锁，两端无声。

测试版 11 为**纯桌面端修复**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- **根因（`service.log` `01:15:02`）**：`action == "pause"` 在 Chrome 暂停后缓冲尚未排空时立即触发独占重置，释放后 Chrome 重新发送 `AVDTP START`，被已由手机占用的耳机以 `error 0x13 (SEP_IN_USE)` 拒绝并卡死。
- **修复**：移除 `action == "pause"` 内和 `ownership == "other"` 时的独占重置；区分 `release`（要求 `active=False, media=False, busy=True` 且非远端持有）与 `wake`（要求 `sep_free` 且 `active=True`）。
- **实机验证（Demo 11 + `0.7.5`）**：断开重连后连续跑通 5 轮双向流转（零 `error 0x13`、零断连、零 A2DP 卡死），但 Bilibili 取消暂停时出现卡顿并偶发错误码 `6003`。

测试版 12 为**纯桌面端修复**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- **根因**：① `reset_a2dp_stream` 持有独占模式 `150ms`，Chrome 重开音频流撞上 `AUDCLNT_E_DEVICE_IN_USE` 导致 Bilibili 报 `6003`；② `silent_local_since` 在已经原生 `AVDTP START` 的正常播放中途仍多余触发了一次独占重置。
- **修复**：默认 `hold_seconds=0.0`（`Initialize` 后立即释放）；移除 `silent_local_since`，引入 `saw_idle_bus` 仅在 `busy` 跨越远端播放未归零时才于 `claim` 后触发一次 `wake`。
- **实机验证（Demo 12 + `0.7.5`）**：用户确认此前所有 bug（双向切换、灵动岛、Bilibili `6003` 与刷新卡顿）全部消失。

测试版 13 为**纯桌面端延迟优化**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- 媒体起播防抖从 `0.55s` 降为 `0.20s`（保留非媒体通知音 `2.2s` 过滤）。
- 音频轮询从 `0.25s/0.60s` 缩短为 `0.10s/0.20s` 并订阅 GSMTC 会话变化事件即时唤醒。
- 仅在 `busy` 未归零的异常场景下将 `wake_a2dp` 缩短为 `0.35s`（`confirmed` 后 `0.05s`），保留 `sep_free` 与 `saw_idle_bus`。
- 外部接管防回抢冷却从 `5.0s` 缩为 `2.5s`。
- **实机验证（Demo 13 + `0.7.5`）**：用户反馈电脑播放时手机起播出现外放；`service.log` 在 `01:42:20` 显示 `AVDTP START accepted` 后 90ms 即触发多余重置，且用户复制的 `+0.1s -> +4.2s` 轨迹显示 iPhone `peer`/`source` 交接存在 4.2s 抖动。

测试版 14 为**纯桌面端平衡版**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- 保留 Demo 13 安全加速项：`0.10s/0.20s` 轮询 + GSMTC 会话变更事件唤醒、`0.25s` 媒体起播防抖（保留 `2.2s` 通知音过滤）。
- 恢复 Demo 12 稳妥阈值：外部接管防回抢冷却恢复 `5.0s`（主动让出仍为 `1.0s`），`wake_a2dp` 恢复 `0.8s`（`confirmed` 后 `0.25s`）。
- **实机验证（Demo 14 + `0.7.5`）**：用户截图确认双连接下处于 `0.7.5 · 未确认兼容标识`（未应用 Apple Mac DID 导致手机不自动暂停且切回手机无声），且复制记录 `+264.2s -> +364.7s` 暴露出电脑完全空闲（`pc=0 media=0 busy=0 owner=other`）时远端 `peer`/`source` 变动仍反复触发 5s `cooldown`。

测试版 15 为**纯桌面端修复**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- 仅在电脑参与音频路径（拥有归属、本地音源、正在播放/有媒体、待确认请求/播放核验，或断连/新手机接管）时才因 `takeover` 进入 `5.0s` 冷却并取消预备，消除空闲时刷视频导致的「慢半拍」。
- 双连接且 `did_applied == False` 时明确提示保持实验开启，执行一次「断开 Windows 连接」→「重新连接」以应用兼容标识。
- **实机验证（Demo 15 + `0.7.5`）**：用户确认在抖音、Apple Music 和 Bilibili 上双向流转与自动暂停均正常（Telegram iOS 视频受其自身 `AVAudioSession` 行为影响不支持自动暂停/回切）。

测试版 16 为**纯桌面端界面精简更新**（直接运行于 `PodDeskBluetooth 0.7.5` 上，无需重启或升级蓝牙服务）：

- 移除冗余开关「电脑开始播放时自动接管」（`auto_claim`）和「其他设备播放或电脑空闲时自动让出」（`auto_release`）。
- 开启「仅对当前耳机开启」时默认同步开启「新播放优先，尝试暂停另一端」（`pause_other=True`）。
- **状态边界**：Demo 16 仅完成自动化/模拟测试与本地打包，尚待实机打开确认界面与默认行为。

### 正式合入常驻入口（音频流转）

- 将原右上角「智能流转 · 实验」按钮移至 AirPods 设置卡片内（`音频与路径` → `入耳检测` → **`音频流转`** → `搜索耳机`），更名为「音频流转」，并移除「实验」标签，作为正式版常驻入口。
- 正式构建 `build.py` 同步优先打包 `build/smart-switch-0.7.5/poddesk-bluetooth.exe`（不自动安装或重启已安装的蓝牙服务）。

本次验证包括打包版适配器导入、无线服务自检、离线三页截图、Windows 隐藏窗口模拟快照布局检查、ZIP 校验和二进制比对。桌面测试版未对真实设备执行新的断开或切换。下列实机记录来自此前后端验证。

## 运行

在仓库根目录执行，使用已有开发环境。不需要手机安装软件、Apple ID 登录、测试签名或更改安全启动。运行实机工具前先关闭其他 AAP 客户端的耳机模块，仅保留一副已配对并已连到 Windows 的目标。工具不会输出原始包、配对地址、系统端点标识。

```powershell
.venv\Scripts\python.exe build_backend.py --test
.venv\Scripts\python.exe -m pytest -q -rs
cargo test --manifest-path bluetooth/Cargo.toml --workspace --locked --release
# 只读观测，使用标准握手和订阅
.venv\Scripts\python.exe qa/smart_switch.py
# 交互模式。启动时不自动启用实验
.venv\Scripts\python.exe qa/smart_switch.py --interactive
```

交互模式输入 on 开启手动模式。auto 开启双向策略和空闲释放，仍禁用自动重连。claim、release、disconnect、attach 各自发出一次请求，watch 观察 12 秒，off 关闭，quit 退出。输出依次为相对秒、控制链路、服务版本、开关、状态、活动设备、音源、归属、通话、SDP 处理、输出匹配、错误码。只想在空闲时执行一次有中断的断开和重连实验可运行 `qa/smart_switch.py --cycle`。该参数实际操作 Windows，仅在明确同意中断且无通话时使用。

## 实机检查清单

- [ ] 基线记录型号、固件、适配器、Windows 版本和原有苹果设备间的手选/自动切换。仅保留脱敏统计，勿分享旧服务日志。
- [ ] 确认 on 后空闲时执行 disconnect → 等待 paired → attach。保持本次授权，检查 did_applied、设备数量、音源和归属，再在手机选择耳机。保持两分钟观察双链路。若仍掉线，停止接管测试，不自动连接电脑。
- [ ] 仅双连接可稳定保持且报告明确时分别点 claim 与 release。记录归属、默认输出、手机提示、原播放器是否暂停、实听是否出声。检查失败时可退回普通模式，保留用户其他输出与通信默认设备。
- [ ] auto 模式下两个方向各至少 20 次，分别记录自动成功、需点提示、需手选、未出声、意外外放、起播到出声中位和最慢耗时。成功需要实听及端点和音源一致。
- [ ] 手机来电和通话、Windows 会议、系统通知、连续短视频、双端同时播放、手动切走后持续播放。通话被抢或出现外放立即关闭实验。
- [ ] 摘耳、入盒、重新佩戴、休眠唤醒、服务重启、切换另一副耳机。不得沿用旧会话操作或恢复其他播放器。
- [ ] PC 空闲 6 秒观察归属让出，再观察长空闲物理释放。分别在开启、空闲断开、关闭和退出后测试 iPhone ↔ iPad/Mac。与基线比较，出现退化应停止发布。

## 升级与回退

测试版 9 **未自动升级或重启**已安装的蓝牙服务。用户当前已升级至 `0.7.4`（SHA-256 `FDA4C5EA8E0DD31BDC30441AA168E166846FE239F6F22DBC0EFAF15B983313D2`）。

候选 `0.7.5` 另存于 `build/smart-switch-0.7.5/poddesk-bluetooth.exe`，本次 SHA-256 为 `B83FB65F799A89381DEDE5F109A3AEEF82041BF04156384090F468188BA6B8D1`（已随 Demo 9 打包至 `dist/appledows-0.7.1-smart-switch-demo9`）。仅在获用户明确授权后才可替换并重启，蓝牙外设会短暂中断。

```powershell
# 在项目根目录执行
$new = ".\build\smart-switch-0.7.5\poddesk-bluetooth.exe"
$hash074 = "FDA4C5EA8E0DD31BDC30441AA168E166846FE239F6F22DBC0EFAF15B983313D2"
$hash075 = "B83FB65F799A89381DEDE5F109A3AEEF82041BF04156384090F468188BA6B8D1"
powershell -ExecutionPolicy Bypass -File .\bluetooth\upgrade.ps1 -Binary $new -ExpectedHash $hash075 -InstalledHash $hash074

# 如需回退到 0.7.4
$backup074 = "$env:ProgramFiles\PodDeskBluetooth\previous-$hash074.exe"
powershell -ExecutionPolicy Bypass -File .\bluetooth\upgrade.ps1 -Binary $backup074 -ExpectedHash $hash074 -InstalledHash $hash075
```

仅用于既有 PodDeskBluetooth，先准备有线输入，退出桌面、结束会议并确认可中断蓝牙。管理员 PowerShell 7 在仓库根目录执行。升级脚本只接受固定服务路径、LocalSystem、Running、WinUSB 和保护未触发。校验新旧文件后在安装目录保留 previous-原SHA256.exe，调用服务自带 --stop 保留适配器绑定，原位替换、启动和复核。启动检查失败尝试恢复原文件。不要同时运行第二个代理、重复安装驱动或用普通服务停止代替 --stop。异常保护已触发时停止反复尝试，按 [服务恢复说明](../bluetooth/README.md) 排查。

```powershell
# 先检查这两个哈希是否和可信构建、原安装一致
$live = "$env:ProgramFiles\PodDeskBluetooth\poddesk-bluetooth.exe"
$new = ".\build\smart-switch-0.7.0\poddesk-bluetooth.exe"
Get-FileHash -LiteralPath $live, $new
# 本次已核验的两个文件。仅适用于这一组文件，重新构建必须重新核验
$oldHash = "E42C79FC6755B49626B1B86498A3C6677600CECB5680E97FF9DBBEAB6BFC157F"
$newHash = "E04EE4B1FF1B1127F5D4CCE77B87AD571D774C4CA5F671C935A60E19E7791F87"
$previous = "$env:ProgramFiles\PodDeskBluetooth\previous-$oldHash.exe"
Get-FileHash -LiteralPath $previous
# 二选一，按需移除对应命令开头的注释符。已升级的本机无需再次升级
# .\bluetooth\upgrade.ps1 -Binary $new -ExpectedHash $newHash -InstalledHash $oldHash
# .\bluetooth\upgrade.ps1 -Binary $previous -ExpectedHash $oldHash -InstalledHash $newHash
```

优先用 off 恢复普通控制，必要时在空闲时重连，让耳机重新查询电脑标识。回退到 0.4.0.0 后不再收到能力消息，桌面仅走传统协议。此次在临时文件上模拟了升级与失败回退，未在真实服务上反复回滚。重新构建用 `cargo build --manifest-path bluetooth/Cargo.toml --locked --release`，本机 MinGW 需将 --target-dir 指向纯英文目录。既有通用打包目录和已发布 exe 没有替换，打包时单独核验蓝牙服务版本。

## 已知限制与下一步

- 当前仅处理已加密的目标链路、耳机主动发起的完整单记录 SDP 回复。可能遇到固件缓存、片段或不同属性编码。优先在同一次授权持续生效期间排查双连接，记录脱敏的查询次数、HFP/AVDTP 状态、归属事件和断开原因。未采用全局设备 ID 或拦截所有立体声暂停的做法。
- 先在 Windows 建立一次普通 AAP 会话，才可授权下次重连的兼容处理。没有可信归属、音源或佩戴报告时不能接管。对端无法从电脑端强制唤醒。手机手选后可能只剩手机物理连接。
- 自动控制依赖 WASAPI 与 GSMTC。未接入系统媒体控制的播放器、专用路由、独占流、多个应用并发及部分固件会降低准确性。采集占用一律保守视为通信，未采集的纯接听会议可能无法识别。无法保证零外放。Windows 自行回退或新播放开始早于监测时尤其需要实听。
- 已实现立体声端点校验、未改变原选择时的显式恢复和部分写入回退。未强制接管 AVDTP SUSPEND，若出现已归属但无声，需先以端点、音源和实际播放核验，再决定是否增加按机型限制的修复。

## 自动化结果与修改清单

| 套件 | 通过 | 跳过 | 范围 |
| --- | ---: | ---: | --- |
| 桌面扩展 Rust | 18 | 0 | 状态机起播、来电、会议、通知、冷却、手动让出、非 GSMTC 暂停让出、主动让出短冷却、未知归属双连接流转、灵动岛归属丢失暂停和既有回归 |
| 蓝牙服务 Rust | 174 | 4 | 真实本地管道配模拟主机、会话失效、HCI/SDP、白名单、日志脱敏、首次归属前双连接接管与既有驱动/恢复逻辑 |
| wair-ipc Rust | 22 | 0 | 地址字节序、截断、OPACK 请求与通话、大小写无关与非 301 媒体分类、有序空闲释放与多对端通知、问候补发、宽松 `0x2E` 解析、未知归属双连接授权 |
| Python | 262 | 3 | 含 0.7.3/0.7.4/0.7.5 能力协商、Demo 8 未知归属双向流转序列、多会话 `_pause_target` / `STOPPED (3)` 暂停确认、双向 WASAPI 独占重置触发条件及 Demo 10 UI 提示检查 |
| 合计 | 476 | 7 | 以上均为自动化/模拟验证；Demo 10 双向自动集成尚待实机验证 |

源代码与文档相对仓库根目录。未改动已有 frontend/headphones.py、tests/test_discovery_ui.py 和调研稿 docs/AIRPODS_SWITCHING.md。

| 位置 | 新增 | 修改 |
| --- | --- | --- |
| 桌面测试版 | switch_demo.py、frontend/smart_switch.py、tests/test_switch_demo.py、docs/SWITCH_DEMO.md | main.py、build.py、frontend/desktop.py、frontend/preview.py |
| backend/ | src/routing.rs | Cargo.toml、Cargo.lock、src/lib.rs、src/ear.rs、src/commands.rs |
| bluetooth/ | upgrade.ps1 | Cargo.toml、Cargo.lock、crates/wair-service/Cargo.toml、README.md |
| bluetooth/crates/wair-ipc/src/ | routing.rs | lib.rs |
| bluetooth/crates/wair-service/src/ | hci/did.rs | engine.rs、hci.rs、hci/proxy.rs、log_file.rs、pipes.rs、radio_link.rs |
| poddesk/ | ear/routing.py | core.py、audio.py、media.py、ear/__init__.py、ear/windows.py |
| 测试与文档 | tests/test_smart_switch.py、qa/smart_switch.py、docs/SMART_SWITCH.md、docs/SMART_SWITCH_VALIDATION.md | THIRD_PARTY.md、docs/contract.md、docs/rust-backend.md |

源代码之外，本机工作区刷新了 poddesk 下的 CPython 3.13 扩展，随包服务为 build/smart-switch-0.7.0，候选版单独保存在 build/smart-switch-0.7.1。安装目录的原服务备份使用原文件的完整 SHA-256 命名。
