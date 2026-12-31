# AirPods 在 Windows 与苹果设备间自动切换的可行性

2026-12-30 · appledows 0.7.1（`e61afe2`）· 公开源码、作者说明和用户反馈，未做本机音频切换测试。

**建议先做 Windows ↔ iPhone 双向切换原型，默认关闭。** 两端各自配对后，让耳机同时保留两条蓝牙连接，再随播放意图交接音频。PodPC 和 BikPods 已有对应的 Windows 实现。现有 appledows 能复用蓝牙传输层，首要验证的是耳机能否维持双连接、报告当前音源，并在切回时真正出声。无需引入投送引擎或要求用户在程序里登录 Apple 账户。

区分三个结果。① 电脑能主动连回已配对耳机，可行性高。② 手机和电脑在双连接下随播放双向切换，有直接先例，值得验证。③ Windows 参与同一 Apple 账户下全部设备的原生调度，未找到证据。本文讨论音频输出的交接，不涉及跨设备同步播放器进度。

## Windows 项目对照

| 项目 | 核实到的实现 | 适合 appledows 的部分 |
| --- | --- | --- |
| [PodPC](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/README.md#L99-L116) · [MIT](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/LICENSE) | 基础模式连接或断开蓝牙音频。代理模式使用 WinUSB、USB/IP 和 AAP，在[指定耳机的 SDP 响应](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/hci/SdpDid.cs#L1-L18)中调整电脑对外报告的设备标识，协商双连接。[作者主要在 Pro 3、Intel AX210 和 iPhone 上测试](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/README.md#L20-L22)。 | 最接近现有架构。优先读[音源与设备报告](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/Aap.cs#L237-L255)、[让出与恢复输出](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/AppAap.cs#L442-L503)、[多设备释放测试](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/SelfTest.cs#L268-L299)。 |
| [BikPods](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/README.md#L15-L28) · [GPL-3.0](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/README.md#L123-L127) | 基于 WPods 的 C# 分支。作者报告两端保持连接，iPhone 起播时暂停 PC，PC 起播时切回。其[实测范围](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/README.md#L77-L81)限一台 Windows 11 笔记本、Intel 8087:0026 和 AirPods Pro 2 USB-C。 | [播放判定](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/src/WPods/Core/AutoSwitchPolicy.cs)过滤短音效和通话，[路由追踪](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/src/WPods/Core/AutoSwitchTracker.cs)处理对端重新接管。还应核对[免提配置和立体声暂停后的恢复](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/src/WPods.Service/HciProxy.Identity.cs#L28-L68)。 |
| [AirBridge](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/README.md#L8-L21) · [MIT](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/LICENSE) | Rust 的[路由状态机](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/app/src/routing.rs)和[模拟时序测试](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/app/src/routing.rs#L753-L943)覆盖短音效、对端暂停、防止反复切换及休眠设备。 | 适合参考纯逻辑和测试。其[驱动部署](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/README.md#L48-L58)要求测试签名、关闭安全启动，还需[改本机蓝牙标识](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/README.md#L87-L96)。本项目沿用已有代理，避免这些全局改动。 |
| [SoundBaton](https://github.com/yuvarajvodiboina/SoundBaton/blob/1dbf0fd91eccde9e085a0f257399f9bdf751bb7d/README.md) · MIT | Mac 与 Windows 各运行客户端，通过蓝牙或 Wi-Fi 协调。对 iPhone 来电的处理依赖 Mac 的接力通话。 | 如果目标是两台电脑，值得单独考虑。它没有解决仅有 iPhone 和 Windows 时的双向媒体切换。 |

仅需要普通蓝牙模式时，可对照 [airpods-handoff 的限制说明](https://github.com/michaljach/airpods-handoff#limitations)。PC 主动连接、空闲后断开，都不能确保 iOS 接手，连接期间还可能先从电脑扬声器出声。

### 多台苹果设备是单独的风险

[PodPC #2](https://github.com/jallkay/PodPC/issues/2) 有用户报告，Windows 和 iPhone、iPad 分别能切，但 iPhone 与 iPad 之间的自动切换失效。维护者推测 Windows 占用了一条连接，从 0.13 起加入空闲释放策略，尚未在该用户的组合上确认修复。不能把所有机型的连接上限都当作已证事实。

[PodPC 的 FAQ](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/README.md#L181-L190)给出了可供对照的时序。检测到多台苹果设备后，声音移走约 20 秒或 PC 静音约 60 秒时断开 PC 连接。作者也记录了某些手机 App 仍从扬声器播放的情况。因此要分开处理**让出音频**（保留蓝牙连接，方便切回）和**释放连接**（让另一台苹果设备接入）。建议允许用户直接选择“电脑空闲时断开”，避免等程序观察到第三台设备才释放。

## appledows 需要补什么

| 位置 | 现状与建议 |
| --- | --- |
| [桌面跟随逻辑](../poddesk/ear/__init__.py#L119-L132) · [契约](contract.md) | 现在等待已配对耳机先连上 Windows。保留默认行为。实验开关只作用于用户选定的已配对耳机。播放监听要能在 AAP 尚未建立时运行，不能只挂在已连接会话下。 |
| [Windows 音频连接](../poddesk/ear/windows.py#L229-L258) · [控制会话](../poddesk/ear/__init__.py#L221-L231) | 已有一次性重连与默认输出检查。`_disconnect()` 只关闭控制管道。需单独实现蓝牙音频断开并复核实际连接，避免把关闭面板或控制通道当成已归还耳机。 |
| [HCI 代理](../bluetooth/crates/wair-service/src/hci/proxy.rs) · [服务说明](../bluetooth/README.md) | 已有 WinUSB、USB/IP 和 AAP 通道。需验证双连接的设备标识条件。若确需兼容处理，限定在明确选择的耳机链路、显式开启后生效，关闭后恢复正常标识并重新连接验证。不要让两个代理同时接管同一个适配器。 |
| [服务管道](../bluetooth/crates/wair-service/src/pipes.rs#L356-L374) · [收发循环](../bluetooth/crates/wair-service/src/pipes.rs#L411-L454) | 入站包可交给桌面端。出站仅允许握手、能力、订阅和听音模式，发送额外指令会关掉通道。为新服务提供版本和能力查询、限定目标的接管与让出操作，保留白名单。旧服务不发送新命令。 |
| [Rust 耳机解析](../backend/src/ear.rs#L145-L221) | 目前关注电量、主耳、佩戴和设置。可先只读识别[已连接设备、音源、归属及对端请求](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/src/WPods/Core/SmartRouting.cs#L19-L44)。区分本机、对端和未知，按会话隔离迟到事件。未知报告不能当作对端空闲。 |
| [媒体控制](../poddesk/media.py) · [输出端点](../poddesk/audio.py#L43-L86) | 复用“只恢复本程序暂停的同一会话”。新增 Windows 单应用音频活动及通话检测，与播放器状态交叉核验。按设备容器匹配立体声输出，保留通信默认设备。切走前先尝试暂停，不能暂停的应用单独验证外放风险。 |

## 推荐的验证顺序

1. **先看双连接能否成立。** 保持现有服务，先做只读观测，按时间记录本机连接、对端数量、声源、通话状态和输出端点，不记录地址或原始报文。若缺少报告，不能据此判定耳机不支持。再在独立实验构建中对比仅对目标耳机生效的设备标识兼容模式。先确认双端稳定共存，再做自动策略。
2. **手动交接验证。** 做“在电脑上播放”和“让出音频”两项操作。以路由回报、Windows 端点和实际听到声音三者验收。若手机未连接，明确显示“电脑已释放，等待其他设备连接”。失败时保留原有手动连接功能，停止重试。
3. **播放触发。** 只对新开始的有效媒体播放发起一次请求。另一端接管、用户手动切走或状态过期后，电脑持续的旧音频不得触发反抢。任一端通话、会议或通话状态不可靠时暂停自动接管。冷却与空闲释放时间按实测调整。
4. **验收后再决定开放范围。** 建议每个方向各做 20 次，分开统计自动成功、需点提示、需手选、无声和外放，记录从按播放到听到声音的中位及最慢耗时。覆盖通知声、短视频连续滑动、手机来电、电脑会议、手动切走、睡眠恢复和多副耳机。另测 PC 空闲、退出、关闭功能后 iPhone ↔ iPad/Mac 是否恢复原有行为。通话被抢、意外外放或干扰苹果设备原有切换均应阻止默认开启。

若目标耳机不能稳定双连，保留“一键连接电脑”和“释放给其他设备”，不承诺手机自动接续。若引用上游代码，按各自许可保留版权与许可声明并更新 [THIRD_PARTY.md](../THIRD_PARTY.md)。

## 苹果原生自动切换的条件

[Apple 支持《将 AirPods 切换至另一台设备》](https://support.apple.com/zh-cn/104988)列出的设备包括 iPhone、iPad、Mac、Apple Watch 和 Apple Vision Pro。AirPods 2 及后续机型、全系列 Pro 和 Max 支持此功能。各设备需更新系统，以开启双重认证的同一 Apple 账户登录，并保留自动连接设置。Windows 未列入支持范围。

苹果举例说明，Mac 正播放音乐时，用户在 iPhone 开始播放播客，耳机可自动转到手机。通话、FaceTime 或视频会议进行中则不应自动切走。手动在 iPhone 控制中心选择 AirPods 是另一条路径。测试时应把“自动转移”“出现提示后确认”和“手动选耳机”分开记录。

## LibrePods 能做到哪一步

[LibrePods 功能表](https://github.com/librepods-org/librepods/blob/89356c08cea3db0b6b54792d9329d09a87cc85fa/README.md#L45-L58)将自动连接与两台设备同时连接分列。后者需要改变蓝牙厂商标识，项目提示风险自担。[双设备说明](https://github.com/librepods-org/librepods/blob/89356c08cea3db0b6b54792d9329d09a87cc85fa/README.md#L107-L115)描述了 Android 接管时苹果设备出现“Move to iPhone”提示，以及另一端接管时 Android 弹窗。这个例子说明两台已连接设备可交接音频，不能据此推断已断开的 iPhone 会自行回连。

在 [Issue #158](https://github.com/librepods-org/librepods/issues/158#issuecomment-2977017389) 中，维护者明确区分了 Linux 端能发起自动连接和无法让 iPhone 自动连接。其[后续回复](https://github.com/librepods-org/librepods/issues/158#issuecomment-3556333169)指向 Linux 重写版 [PR #241](https://github.com/librepods-org/librepods/pull/241)。核查时该 PR 仍为未合并的草稿。下表列出对应源码的三种行为。

| 场景 | Linux 重写版的实际行为 |
| --- | --- |
| 本机尚未连接 | [蓝牙广播监听](https://github.com/librepods-org/librepods/blob/672e65ad36eebf21ff1c1a508066f9197ee56d17/linux-rust/src/bluetooth/le.rs#L178-L224)检查自动连接偏好，由 Linux 发起连接。 |
| 本机开始播放 | [播放监听](https://github.com/librepods-org/librepods/blob/672e65ad36eebf21ff1c1a508066f9197ee56d17/linux-rust/src/media_controller.rs#L118-L195)检测播放器从停止或暂停转为播放，确认耳机入耳后启用本机 A2DP 音频，并向已连接的其他设备请求交接。 |
| 另一端接管 | [收到让出请求](https://github.com/librepods-org/librepods/blob/672e65ad36eebf21ff1c1a508066f9197ee56d17/linux-rust/src/devices/airpods.rs#L343-L352)或[失去控制权](https://github.com/librepods-org/librepods/blob/672e65ad36eebf21ff1c1a508066f9197ee56d17/linux-rust/src/devices/airpods.rs#L210-L228)时，暂停本地媒体并停用本机 A2DP 音频。 |

**对 Windows 的启示**是可以借鉴“检测播放、判断入耳、接管或让出”的决策逻辑。LibrePods 的这些源码没有验证 Windows 能维持同样的双设备连接，也没有证明 Windows 断开后 iPhone 会自动接续播放。
