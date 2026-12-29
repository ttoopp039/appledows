# appledows 蓝牙服务 0.6.0

appledows 的 Windows x64 蓝牙控制服务。它在本机提供 `PodDeskBluetooth.Aap` 消息管道。服务不启动 WAirPods 客户端，也不安装上游更新。没有此服务时，appledows 仍能查看配对记录、搜索经典蓝牙、查看开盒广播和请求连接蓝牙音频。

## 本机状态与恢复

- 安装后的程序位于 `C:\Program Files\PodDeskBluetooth\poddesk-bluetooth.exe`。以 LocalSystem 自动启动，用户退出 appledows 后继续运行。运行该程序并传入 `--status` 可查看服务、适配器绑定和保护状态。
- 该服务使用 WinUSB 和 USBip-win2 转交蓝牙适配器。首次安装、恢复、更新可能中断蓝牙耳机、键盘和鼠标。预备有线输入。安装程序要求重启时，请先保存工作再手动重启。
- 需要恢复时，先退出 appledows，再双击本目录的 **restore.cmd** 并确认管理员授权。它调用安装目录中的 `poddesk-bluetooth.exe --uninstall`，停止并移除服务、恢复原驱动。共享的 USBip-win2 和服务文件会保留。仅在确认没有其他使用者后，才在 Windows 已安装的应用中卸载 USBip。恢复后精确控制将停用。
- 系统服务日志位于安装目录下的 `logs\service.log`，可能含蓝牙地址和硬件标识。请勿公开分享。10 分钟内连续三次短时接管失败会进入保护状态并尝试恢复原厂驱动。

## 源码与构建

改编自 [wair-pods 0.5.4](https://github.com/Yurcek/wair-pods/tree/5e2015bb8e428782c7f388dbfc355f2fbfadc69e) 的 wair-service、wair-ipc 和 jitter 模块，原作者包含 Yurcek 和 fpndev。修改于 2026-12-29，适用 GPL-3.0-only，见 LICENSE。保留原有 USB/IP、HCI、WinUSB、驱动恢复与测试实现。2026-12-30 更新显示名称及版本，保留原有服务和管道标识。appledows 改动包括独立服务名、设备序列号、配置键、日志路径与管道，去除更新器与启动器，关闭虚拟麦克风和管理管道，限制写入为握手、能力标志、通知订阅及听音模式。未启用的音频模块仍有部分共享代码与上游回归测试，构建会报告未使用代码警告。

源码包的 bluetooth 目录包含 Cargo.lock。Windows x64 安装 Rust 1.101 和匹配的链接工具后，在该目录执行以下命令。桌面打包脚本会附带 build 目录中的服务文件，不自动安装。

```powershell
cargo test --workspace --release --locked
cargo build --release --locked
Copy-Item .\target\release\poddesk-bluetooth.exe ..\build\poddesk-bluetooth.exe
```

## 仅供新机器首次部署

已运行 PodDeskBluetooth 或 WPodsService 时请勿重复安装。确保使用可信的本地服务构建，并单独下载 [USBip-win2 0.9.8.1 x64](https://github.com/vadimgrn/usbip-win2/releases/download/v.0.9.8.1/USBip-0.9.8.1-x64.exe)。将安装包和服务程序放在本目录，核对来源和版本后，在管理员 PowerShell 中执行以下命令。安装脚本校验驱动安装包的 SHA-256 和数字签名。

```powershell
.\install.ps1 -ExpectedHash (Get-FileHash .\poddesk-bluetooth.exe).Hash
```
