# appledows Wireless 0.6.1

独立的 Windows x64 无线服务。基于 [NekoDrop 的 Rust 服务和协议库](https://github.com/zheznanohana/nekodrop/tree/7241036f0b6722e22d64293ec78034ed057125b3/rust)，遵循 GPL-2.0-only。appledows 于 2026-12-29 修改并拆分工作区，保留原始 crate 名、协议测试样例、版权标记和 LICENSE。

## 本机迁移

迁移脚本针对已安装匹配版本的 NekoDrop 完整无线组件、Intel AX210、原有 TAP 和可用有线网的测试环境。下文的 Windows 包需要先按根目录说明在本地构建。请退出投送程序，确保没有传输，断开并发 Wi-Fi 后，双击 Windows 包中 wireless\install.cmd，确认 Windows 管理员提示。驱动交接会短暂中断无线接口。无需重启或另开 NekoDrop。2026-12-30 的 0.6.0 版本新增并发网络管理。使用这些操作前须按下述条件更新服务。

* 从 0.5.x 升级时，脚本核验已部署组件，备份旧服务程序，检查 TAP 驱动和 GUID，改名后再次由新程序核对。名称冲突时不执行改名。升级失败时尝试恢复原版本和原名称。
* 首次安装程序从原 Program Files 目录校验并复制 radio、firmware、driver、awdl 和许可文件。芯片后端保留上游文件名。固件只使用本地文件。缺少或版本不符会停止安装。安装包不分发这些驱动与固件，也不适用于空白系统。
* 原 NekoDropService 停止并禁用。旧文件和原始配置留作回退。首次接管在管理员和 SYSTEM 专用的 ProgramData\PodDeskWireless 下复制 service.json 和 DPAPI 加密的 networks.dat，已有文件不会覆盖。各服务后续的网络记录分别保存。不会复制锁、未完成的交接、临时站点配置、插件或旧日志。只允许签名无线插件。
* PodDeskWireless 使用 LocalSystem 自动启动，程序位于 Program Files\PodDeskWireless。它管理物理卡、TAP 和 awdl0。TAP 名为 poddesk，识别时优先使用这个名称，并兼容旧名。独立管道 \\.\pipe\PodDeskWireless 只接受状态、打开客户端、唤醒、保活、扫描、连接、断开、并发上网开关、自动加入及忘记网络，单帧上限 16 KiB。桌面端按服务 PID 检查管道。旧服务仍可启动时会拒绝接管。请勿再运行上游客户端的还原、更新、卸载或同时启动两个管理服务。
* 安装时核对并发模式、保存记录数、TAP 和 awdl0。切换失败会尝试恢复原服务。检查 Program Files\PodDeskWireless\setup.log。退出投送程序后双击 Windows 包内的 wireless\restore.cmd 可将 TAP 改回 nekodrop 并恢复旧服务自动启动并禁用新服务，文件及配置保留。回退后需使用支持旧版 NekoDropService 管道的客户端。真实服务日志和 Wi-Fi 配置属本机隐私，不要上传。

0.6.1 扫描期间会合并已发现的接入点与上一次列表，按信号强度更新排序，完成时移除未再次发现的网络。并发开关通过 wifi-power 控制当前服务会话中的上网连接，不改变网卡归属。关闭后停止加入和扫描，保留 AWDL 功能。服务重启后恢复默认启用。wifi-auto 和 wifi-forget 修改本机服务共享的已保存配置，操作会影响其他本机用户。

## 源码构建

在 Windows x64 的开发环境中进入 wireless，运行以下命令。标准 MSVC 工具链需要 Windows SDK。本机 GNU 工具链使用 GNU binutils 的 dlltool 生成系统导入库，并通过 raw-dylib 链接 WLAN、NewDev 和 WTS。若工具链默认选择 llvm-dlltool，请先把 GNU dlltool 加入 PATH 并使用 $env:RUSTFLAGS="-C dlltool=dlltool.exe"。必须验证生成程序能启动。

~~~powershell
cargo build --release --locked
cargo test --workspace --release --locked
.\target\release\poddesk-wireless.exe --selftest
New-Item -ItemType Directory -Path ..\build -Force | Out-Null
Copy-Item .\target\release\poddesk-wireless.exe ..\build\
~~~

如设置 CARGO_TARGET_DIR，请相应替换 target 路径。联网环境可额外运行只读网络分类测试，给 cargo test 追加 -- --include-ignored。根目录的 build.py 会校验自检并生成带本次 EXE 和硬件清单摘要的 install.ps1。源码中的脚本是模板，请用构建产物部署。摘要用于校验文件匹配，不能代替发布者签名。

