# appledows 更新记录

## [0.8.0](https://github.com/ttoopp039/appledows/releases/tag/v0.8.0)

- AirPods 控制页接入实验性音频流转，配套 PodDeskBluetooth 0.7.5。切换与自动暂停效果受设备、固件和播放器影响。
- Rust 后端增加音频归属和播放状态判断，更新蓝牙服务及 Windows 媒体适配。
- Wi-Fi 已保存网络改为页内管理，可调整自动加入或忘记网络。

## [0.7.1](https://github.com/ttoopp039/appledows/releases/tag/v0.7.1)

- 更新 AirPods 耳机和充电盒图片，搜索气泡按原图比例显示耳机。
- 调整左右耳与充电盒电量标识，增加低电量颜色过渡。Rust 后端及独立服务保持不变。

## [0.7.0](https://github.com/ttoopp039/appledows/releases/tag/v0.7.0)

- 更新 AirPods 控制页、耳机图片和聆听模式切换交互。
- 桌面控制器、传输状态机、耳机协议解析和 Wi-Fi 列表处理迁移至 Rust。Python 和 PySide6 继续负责界面与系统适配。
- 从源码运行前需执行 build_backend.py 编译扩展，详见 [构建说明](docs/rust-backend.md)。独立蓝牙和无线服务分别沿用 0.6.0 和 0.6.1。

## [0.6.2](https://github.com/ttoopp039/appledows/releases/tag/v0.6.2)

- 回退已保存网络列表的确认框。点击「忘记」直接删除配置，详情页仍需确认。无线服务沿用 0.6.1。

## [0.6.1](https://github.com/ttoopp039/appledows/releases/tag/v0.6.1)

- AirDrop 增加准备提示和拖入文件预览，支持 Ctrl+O 选取文件。修复接收失败后可能一直显示准备中的问题。
- AirPods 新增附近设备搜索页，可连接已配对设备，显示连接失败原因。附近广播的电量为估算值。
- Wi-Fi 详情跟随连接状态更新，同名网络按 Windows 连接标志区分。从已保存列表删除配置前需确认。
- 正式启动时，已开启且空闲的并发服务若没有网络缓存，会提前扫描一次。部分无线后端仅在扫描结束时整批返回结果。
- Wi-Fi 页面先显示可用缓存，再按扫描结果增量刷新。当前连接单独显示，其他网络按信号从强到弱排列。
- 扫描期间可关闭 Wi-Fi 或选择网络。切换后忽略过期扫描，保留传输保护。并发模式的逐步扫描需要 0.6.1 无线服务。

## [0.6.0](https://github.com/ttoopp039/appledows/releases/tag/v0.6.0)

- PodDesk 更名为 appledows，桌面端和两个独立服务的版本同步升级。默认入口使用新版 PySide6 窗口，保留独立预览、框选编辑器、彩色应用图标和银灰色任务栏图标。
- AirDrop 增加六档计时和持续模式，支持框选多个目标并分别跟踪进度。拖到气泡立即发送。接收需要明确同意。历史记录按时间混排收发，支持打开目录。
- 耳机页显示左右耳及充电盒读数、充电、入耳及连接状态。模式切换以设备回报为准。支持 Windows 播放输出选择和音量调节。
- Wi-Fi 增加状态同步、开关、自动加入和已保存网络管理。旧并发服务需更新至 0.6.0 才能使用新增操作。
- 保留原服务名、驱动标识和投送身份。未核实再分发条件的投送引擎只用于本机构建。

## [0.5.3](https://github.com/ttoopp039/appledows/tree/v0.5.3)

PodDesk 首次公开源码，包含 Python 桌面端和两个 Windows 服务。
