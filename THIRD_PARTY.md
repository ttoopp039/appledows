# appledows · 组件与许可记录

appledows 0.6.0 的原创桌面端（含 frontend 界面与工具）、构建脚本与测试采用 GPL-3.0-only，见 [LICENSE](LICENSE)。本仓库只发布源码、文档和演示截图。独立服务和第三方组件分别保留以下许可。

- [NekoDrop](https://github.com/zheznanohana/nekodrop/tree/7241036f0b6722e22d64293ec78034ed057125b3) 工作区标注 GPL-2.0-only。参考协议事件与服务消息格式。运行时经标准输入输出调用应用目录的独立引擎，经 Windows 本地命名管道对接 PodDeskWireless。独立无线服务从该提交的 nekodrop-service 和 nekodrop-contracts 源码改造编译，遵循 GPL-2.0-only。对应源码、测试清单、修改和构建说明见 wireless/。部署时从本机原安装复制并验证无线后端、驱动、固件、AWDL 组件及其许可，摘要见 wireless/components.sha256。没有链接 GPUI 及其例外所列依赖。
  - 投送引擎的本地构建从以下位置导入 C:\Program Files\nekodrop\nekodrop-engine.exe，SHA-256 为 f78872c7cabdeb3329ada76f0d2950d79d1f3ed247332b3e82f8e451c2419e17。本地构建时将许可复制到 transfer/licenses。二进制未标注版本，上方提交是无线服务的源码基线，投送引擎二进制与该提交的对应关系尚未核实。仓库不分发该引擎。对外提供前须核对来源版本、取得并按许可提供完整对应源码、构建脚本与第三方声明。
- [WAirPods](https://github.com/Yurcek/wair-pods/tree/5e2015bb8e428782c7f388dbfc355f2fbfadc69e) 标注 GPL-3.0-only。参考蓝牙字段、状态文件、AAP 消息与服务名称。独立实现 Python 适配层。另行构建的 PodDeskBluetooth 系统服务是基于该项目 Rust 服务层的 GPL-3.0-only 修改版，保留上游许可、源码与修改说明，见 bluetooth/。USBip-win2 为单独安装的外部依赖，未纳入仓库。
- [Qt for Python 6.10.2](https://pypi.org/project/PySide6-Essentials/6.10.2/) 与 [Shiboken 6.10.2](https://pypi.org/project/shiboken6/6.10.2/) 按 LGPLv3 选项使用动态库。程序目录保留可替换的运行时库，不限制调试修改后的库。参阅 [Qt 源码归档](https://download.qt.io/archive/qt/6.10/6.10.2/) 与 [Qt for Python 源码](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.10.2)。LGPLv3 与 GPLv3 文本位于源码 docs/licenses 或程序 notices。
- CPython 3.13、psutil、PyWinRT 及 PyInstaller 启动器的许可文本见程序 notices。构建环境版本见 requirements-lock.txt。打包使用 PyInstaller 的独立目录模式。
- 桌面 Rust 扩展使用 [PyO3](https://pyo3.rs/) 和 [indexmap](https://github.com/indexmap-rs/indexmap)，两者均提供 MIT 或 Apache-2.0 许可。完整版本与传递依赖见 backend/Cargo.lock，打包时将目标平台的依赖许可复制到 notices/backend。

进程隔离主要解决升级、依赖和故障隔离问题。对外再分发前仍须审查组件是否形成派生组合、相应源码提供方式、第三方许可与商标、Qt 运行库及插件的完整声明。本记录不作分发许可保证。

## AirPods 智能流转实验

核对时间 2026-12-30。按公开协议字段和场景独立实现 Rust / Python，未引入以下项目的源文件、二进制、驱动或图片。桌面与蓝牙改动继续采用 GPL-3.0-only。以下版本固定到调研时默认分支的提交。

| 来源与许可 | 对照内容与取舍 |
| --- | --- |
| [PodPC](https://github.com/jallkay/PodPC/tree/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738) · [MIT](https://github.com/jallkay/PodPC/blob/95bcb7509ac7d15ffa12cbc33e8cbf2f492c9738/LICENSE) · Copyright (c) 2026 jallkay and PodPC contributors | Aap.cs、AppAap.cs、PodPC.cs、Audio.cs、hci/SdpDid.cs、hci/L2capMitm.cs、SelfTest.cs。参考每条链路的 SDP Device ID、KS 音频连接、归属、多设备释放和 QuietTick 对已打开的手机播放器的空闲通知。[问题 #2](https://github.com/jallkay/PodPC/issues/2) 的两连接解释仍是假设。此处只处理完整单记录，未记录对端历史。 |
| [BikPods](https://github.com/Dr0Rick/BikPods/tree/42aece721d7b6da0f9e2d8567b64632968ee3f2d) · [GPL-3.0](https://github.com/Dr0Rick/BikPods/blob/42aece721d7b6da0f9e2d8567b64632968ee3f2d/LICENSE) · Dr0Rick 与 WPods 贡献者 | SmartRouting、AutoSwitchPolicy、AutoSwitchTracker、TrayApp.AutoSwitch、HciProxy.Identity 和相关测试。核对地址字节序、音源位、OPACK 字段、安静期和反抢。这里拒绝截断报告，未接管 Windows 的 AVDTP SUSPEND。 |
| [AirBridge](https://github.com/Techpotato1/AirBridge/tree/a5423f82c378e0a66daad6c0ff387f3a65108058) · [MIT](https://github.com/Techpotato1/AirBridge/blob/a5423f82c378e0a66daad6c0ff387f3a65108058/LICENSE) · Copyright (c) 2026 Techpotato1 | app/src 下 aap、routing、audio、transport。参考事件和时序、休眠设备过滤、媒体类别及 emit_release 中先通知媒体空闲和附近分数再让出归属的顺序。未使用其驱动、全局身份修改与自动反切策略。 |
| [LibrePods](https://github.com/librepods-org/librepods/tree/89356c08cea3db0b6b54792d9329d09a87cc85fa) · [GPL-3.0](https://github.com/librepods-org/librepods/blob/89356c08cea3db0b6b54792d9329d09a87cc85fa/LICENSE) · Copyright (C) 2025 LibrePods contributors | Android AACPManager.kt 和 AirPodsService.kt 的连接列表、音源、归属回调、对端请求。未移入 Android 依赖或依赖苹果端软件。 |
