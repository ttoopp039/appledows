# <img src="frontend/appledows.svg" width="36" alt=""> appledows

Windows 桌面上的 AirPods 控制、文件投送和 Wi-Fi 管理。桌面控制器、传输状态机、AAP 与 BLE 解析、Wi-Fi 网络列表由 [Rust 后端](backend) 处理。Python 和 PySide6 负责桌面界面与系统适配，蓝牙、无线服务分别由独立的 Rust 进程提供。[构建说明和本机性能对比](docs/rust-backend.md)。

**appledows 界面预览**　安装下方依赖后，双击 [frontend/预览.cmd](frontend/预览.cmd) 体验 AirDrop 文件投送与记录、AirPods 聆听模式与音量、Wi-Fi 网络选择与详情。预览独立运行，使用本地示例数据，不连接设备、发送文件或更改系统设置。

**[v0.8.0 源码发布](https://github.com/ttoopp039/appledows/releases/tag/v0.8.0)**　AirPods 控制页接入实验性音频流转，配套蓝牙服务 0.7.5。实际切换与自动暂停受设备、固件及播放器影响。并发模式下 Wi-Fi 增量扫描需要 0.6.1 无线服务。正式启动时若并发 Wi-Fi 已开启、空闲且没有缓存，会提前扫描一次。网络按信号排序，显示速度取决于无线后端逐条或整批返回的时间。

原 PodDesk 已更名为 appledows。默认启动新版正式界面。截图来自正式程序的匿名离线演示。详见 [更新记录](CHANGELOG.md)。

完整投送需要另行准备兼容引擎，原生 AirDrop 还依赖特定硬件和驱动。本仓库不提供通用安装包。

![appledows 耳机控制演示，显示左右耳电量和听音模式](docs/demo-pods.png)

## 快速体验

当前工作区需要 Windows x64、CPython 3.13 和带 Cargo 的 Rust 工具链。请使用 Rust 1.101 或兼容版本，MSVC 工具链还需要 Visual Studio C++ 生成工具和 Windows SDK。已打包程序无需安装 Rust。进入含 backend 目录的源码根目录后执行以下命令。

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe build_backend.py
.\.venv\Scripts\python.exe main.py --demo
~~~

演示使用模拟设备和示例文件，不需要管理员权限，不会开启蓝牙、安装驱动或发送文件。去掉 --demo 即可启动真实模式。真实模式下，appledows 会等待 Windows 连接已配对的 AirPods。

## 功能与依赖

| 功能 | 运行条件 |
| --- | --- |
| 耳机列表、附近广播 | Windows 蓝牙适配器。广播电量为估算值，无法单凭广播确认设备归属 |
| 电量、入耳状态、降噪及通透 | 支持 AAP 的已配对耳机、[PodDeskBluetooth](bluetooth/README.md) 和 USBip-win2。不同型号支持的模式有差异 |
| Wi-Fi 扫描、连接、断开 | 支持 Windows WLAN 的原厂驱动，或已配置的 PodDeskWireless 并发模式 |
| LocalSend | 兼容的投送引擎和可信局域网 |
| 原生 AirDrop | 兼容投送引擎、[PodDeskWireless](wireless/README.md)、无线网卡、固件、代理驱动、TAP 和 AWDL 接口。本版未进行实机传输验收 |

**驱动操作会中断连接。** 系统服务使用管理员权限安装。蓝牙服务可能暂时断开键鼠，操作前请准备有线输入设备。无线服务的迁移脚本要求已有匹配版本的 NekoDrop 无线组件和有线网络。请先阅读相应服务的安装与恢复说明，勿在未验证的电脑上直接运行迁移脚本。

## 使用

- **耳机控制**　Windows 连上 AirPods 后，appledows 自动建立控制通道。多副耳机可手动指定。摘耳暂停默认关闭，只对当前耳机会话生效。音量作用于 Windows 默认播放设备，切换输出需要系统提供相应接口。耳机重命名、长按手势和实时翻译暂不可用。
- **文件投送**　选择接收设备后，点击「发送文件」即提交。发送前请检查设备名称和协议。来件需手动接收。支持框选多台设备。拖到单个气泡会立即发送本次拖入的文件，待发列表保持不变。AirDrop 可按 5 分钟一档开启 5 到 30 分钟，或持续开启。LocalSend 在设置中独立开启。未收到最终回执时，请与对方核实后再决定是否重发。
- **Wi-Fi**　支持刷新、连接、断开、自动加入和忘记已保存网络。并发模式下，开关控制上网连接，保留 AWDL。此开关及并发网络管理需要无线服务 0.6.0 或更高版本。在传输或处理收件请求时，网络切换会被暂时阻止。
- **系统托盘**　关闭窗口会收起到托盘。选择退出会直接中断未完成的传输。

<details>
<summary>查看文件投送和 Wi-Fi 演示截图</summary>

![文件投送](docs/demo-send.png)
![Wi-Fi 网络列表](docs/demo-wifi.png)

</details>

## 从 PodDesk 升级

请先从托盘退出 0.5.3。为兼容旧版，保留 Python 包名 poddesk、服务 PodDeskBluetooth / PodDeskWireless、命名管道、驱动和 TAP 标识。沿用 %LOCALAPPDATA%\PodDesk\engines 中的投送身份。已有的下载目录 PodDesk 会继续使用，新用户默认使用下载目录下的 appledows。旧版只在内存记录任务，无法恢复已退出的会话。新版在 %LOCALAPPDATA%\appledows\history.json 保留最近 100 条已结束的传输，包含本地路径与设备显示名，请勿上传。

请在 [无线组件说明](wireless/README.md) 中核对部署条件。仅升级桌面程序不会替换系统服务。旧服务仍可扫描、连接或断开，新增管理操作会显示升级提示。独立设计预览和框选工具见 [界面说明](frontend/DESIGN.md)。

## 测试与打包

~~~powershell
.\.venv\Scripts\python.exe build_backend.py --test
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m qa.bench_backend
~~~

默认测试包含正式窗口、独立预览和框选工具，使用模拟设备和临时文件。两项投送引擎测试需要本机准备好引擎并设置 PODDESK_TEST_ENGINE=1。另有一项无线集成测试需要 PODDESK_TEST_WIRELESS=1，会短时广播 AirDrop 并扫描 Wi-Fi，仅适合已部署服务、使用有线网络且无线空闲的测试机。

要构建完整的桌面程序，请分别按照 [无线服务](wireless/README.md) 和 [蓝牙服务](bluetooth/README.md) 的说明编译，将服务程序放在 build 目录。打包需要本机已有兼容的 NekoDrop 完整安装。以下命令会校验引擎 SHA-256 并导入引擎和第三方许可。校验值见 [poddesk/engine.py](poddesk/engine.py)。

~~~powershell
.\.venv\Scripts\python.exe build.py --prepare-engine
.\.venv\Scripts\python.exe build.py
~~~

打包时会先编译 Rust 扩展。程序输出到 dist\appledows-0.6.2-rust\appledows\appledows.exe，并在 dist 下生成仅供本机使用的归档和校验文件。构建过程不会注册系统服务。仓库不含投送引擎、驱动、固件或用户配置。当前引擎二进制对应的确切源码版本尚未核实，不在此发布。请勿上传本机服务日志、蓝牙标识、网络记录或投送身份文件。

## 代码与许可

| 目录 | 内容 | 许可 |
| --- | --- | --- |
| [backend](backend)、[frontend](frontend)、[poddesk](poddesk)、main.py、build*.py、[tests](tests) | 桌面应用、协议适配、构建和测试 | [GPL-3.0-only](LICENSE) |
| [bluetooth](bluetooth) | 基于 WAirPods 的蓝牙服务 | [GPL-3.0-only](bluetooth/LICENSE) |
| [wireless](wireless) | 基于 NekoDrop 的无线服务与协议库 | [GPL-2.0-only](wireless/LICENSE) |

根目录许可证适用于 appledows 原创部分。各独立组件保留各自的许可与版权声明。感谢 [WAirPods](https://github.com/Yurcek/wair-pods) 和 [NekoDrop](https://github.com/zheznanohana/nekodrop) 的贡献者。具体来源、上游提交与第三方依赖见 [THIRD_PARTY.md](THIRD_PARTY.md)，桌面端接口见 [docs/contract.md](docs/contract.md)。

