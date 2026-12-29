# PodDesk

Windows 桌面上的 AirPods 控制、文件投送和 Wi-Fi 管理。桌面端使用 Python 和 PySide6，蓝牙、无线服务分别由独立的 Rust 进程提供。

**0.5.3 是源码预览版。** 克隆后可以运行离线演示和自动化测试。完整投送需要另行准备兼容引擎，原生 AirDrop 还依赖特定硬件和驱动。本仓库不提供通用安装包。

![PodDesk 耳机控制演示，显示左右耳电量和听音模式](docs/demo-pods.png)

## 快速体验

在 Windows x64 上安装 Python 3.13，打开 PowerShell 后执行以下命令。

~~~powershell
git clone https://github.com/ttoopp039/PodDesk.git
Set-Location PodDesk
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe main.py --demo
~~~

演示使用模拟设备和示例文件，不需要管理员权限，不会开启蓝牙、安装驱动或发送文件。去掉 --demo 即可启动真实模式。真实模式下，PodDesk 会等待 Windows 连接已配对的 AirPods。

## 功能与依赖

| 功能 | 运行条件 |
| --- | --- |
| 耳机列表、附近广播 | Windows 蓝牙适配器。广播电量为估算值，无法单凭广播确认设备归属 |
| 电量、入耳状态、降噪及通透 | 支持 AAP 的已配对耳机、[PodDeskBluetooth](bluetooth/README.md) 和 USBip-win2。已在 AirPods Pro 2 上验证 |
| Wi-Fi 扫描、连接、断开 | 支持 Windows WLAN 的原厂驱动，或已配置的 PodDeskWireless 并发模式 |
| LocalSend | 兼容的投送引擎和可信局域网 |
| 原生 AirDrop | 兼容投送引擎、[PodDeskWireless](wireless/README.md)、无线网卡、固件、代理驱动、TAP 和 AWDL 接口。已在 Intel AX210 上验证接收监听与并发扫描 |

**驱动操作会中断连接。** 系统服务使用管理员权限安装。蓝牙服务可能暂时断开键鼠，操作前请准备有线输入设备。无线服务的迁移脚本要求已有匹配版本的 NekoDrop 无线组件和有线网络。请先阅读相应服务的安装与恢复说明，勿在未验证的电脑上直接运行迁移脚本。

## 使用

- **耳机控制**　Windows 连上 AirPods 后，PodDesk 自动建立控制通道。多副耳机可手动指定。摘耳暂停默认关闭，只对当前耳机会话生效。
- **文件投送**　选择接收设备后，点击「发送文件」即提交。发送前请检查设备名称和协议。来件需手动接收。AirDrop 支持常开、15 分钟和关闭。未收到最终回执时，请与对方核实后再决定是否重发。
- **Wi-Fi**　支持刷新列表、使用已保存的密码或输入新密码。在传输或处理收件请求时，网络切换会被暂时阻止。
- **系统托盘**　关闭窗口会收起到托盘。选择退出会直接中断未完成的传输。

<details>
<summary>查看文件投送和 Wi-Fi 演示截图</summary>

![文件投送](docs/demo-send.png)
![Wi-Fi 网络列表](docs/demo-wifi.png)

</details>

## 测试与打包

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
~~~

默认测试使用模拟设备和临时文件。两项投送引擎测试需要本机准备好引擎并设置 PODDESK_TEST_ENGINE=1。另有一项无线集成测试需要 PODDESK_TEST_WIRELESS=1，会短时广播 AirDrop 并扫描 Wi-Fi，仅适合已部署服务、使用有线网络且无线空闲的测试机。

要构建完整的桌面程序，请分别按照 [无线服务](wireless/README.md) 和 [蓝牙服务](bluetooth/README.md) 的说明编译，将服务程序放在 build 目录。打包需要本机已有兼容的 NekoDrop 完整安装。以下命令会校验引擎 SHA-256 并导入引擎和第三方许可。校验值见 [poddesk/engine.py](poddesk/engine.py)。

~~~powershell
.\.venv\Scripts\python.exe build.py --prepare-engine
.\.venv\Scripts\python.exe build.py
~~~

程序输出到 dist\PodDesk-0.5.3\PodDesk。构建过程不会注册系统服务。仓库不含投送引擎、驱动、固件或用户配置。当前引擎二进制对应的确切源码版本尚未核实，不在此发布。请勿上传本机服务日志、蓝牙标识、网络记录或投送身份文件。

## 代码与许可

| 目录 | 内容 | 许可 |
| --- | --- | --- |
| [poddesk](poddesk)、main.py、build.py、[tests](tests) | 桌面应用、协议适配、构建和测试 | [GPL-3.0-only](LICENSE) |
| [bluetooth](bluetooth) | 基于 WAirPods 的蓝牙服务 | [GPL-3.0-only](bluetooth/LICENSE) |
| [wireless](wireless) | 基于 NekoDrop 的无线服务与协议库 | [GPL-2.0-only](wireless/LICENSE) |

根目录许可证适用于 PodDesk 原创部分。各独立组件保留各自的许可与版权声明。感谢 [WAirPods](https://github.com/Yurcek/wair-pods) 和 [NekoDrop](https://github.com/zheznanohana/nekodrop) 的贡献者。具体来源、上游提交与第三方依赖见 [THIRD_PARTY.md](THIRD_PARTY.md)，桌面端接口见 [docs/contract.md](docs/contract.md)。

