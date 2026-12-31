# 桌面 Rust 后端

## 编译和验证

在 Windows x64 项目根目录运行。使用与启动程序相同的 CPython 3.13 虚拟环境，先按 [README](../README.md) 安装依赖。首次编译需要访问 crates.io 或使用已有的 Cargo 缓存。

~~~powershell
.\.venv\Scripts\python.exe build_backend.py --test
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m qa.bench_backend
.\.venv\Scripts\python.exe main.py --demo
~~~

构建脚本按 backend/Cargo.lock 编译 release 版本，通过 PyO3 将扩展放到 poddesk 目录。它优先使用 PATH 中的 Cargo，也能使用本机 build/toolchain/rust/bin 下的工具链。Windows GNU 工具链用 rust-lld 处理中文路径。编译后的 .pyd 与 Python 版本、平台绑定，不提交到仓库。修改 Rust 源码、切换解释器或更新锁文件后需重新编译。若 Windows 拒绝替换已加载的扩展，请先退出使用源码启动的实例。

`build.py` 会自动编译扩展、收集依赖许可并验证打包后的入口。生成的程序沿用已有服务和文件格式，不会自动安装或替换服务。独立的蓝牙与无线系统服务仍按各自的 README 编译。完整投送仍依赖本机兼容的引擎，仓库不分发该引擎。

## 模块边界

| 模块 | 职责 |
| --- | --- |
| [lib.rs](../backend/src/lib.rs)、[commands.rs](../backend/src/commands.rs) | 串行处理命令和事件，隔离设备会话，过滤过期回调，生成界面快照 |
| [transfers.rs](../backend/src/transfers.rs) | 目标和来件、任务状态、取消、回执、保留最近 100 条终态记录 |
| [wireless.rs](../backend/src/wireless.rs) | AirDrop 倒计时和收尾、一次性无线唤醒、Wi-Fi 操作互斥、下次唤醒时间 |
| [networks.rs](../backend/src/networks.rs) | Wi-Fi 列表排序、选择键复用和连接前复核。相同名称的不同安全类型或配置不能互换 |
| [ear.rs](../backend/src/ear.rs) | AAP 报文、耳机能力和模式确认、BLE 观测过期及开盒提示。广播不作为已配对身份 |
| [core.py](../poddesk/core.py)、[runtime.py](../poddesk/runtime.py) | 持有设备适配器、文件句柄和单写入线程，执行系统操作和历史读写，连接 Qt 界面 |

消息结构见 [桌面接口](contract.md)。适配器只向队列投递事件，不能在调用期间同步重入 Rust 控制器。引擎仍通过独立进程处理数据传输。Windows WLAN、WinRT、COM 和命名管道适配保持在 Python 中。Wi-Fi 密码只交给连接操作，不存入 Rust 状态、快照或历史。

控制线程在没有命令、事件和到期任务时阻塞等待。活动期间根据倒计时、无线状态、演示事件和媒体采样时间唤醒。连续更新合并至最多每 40 毫秒一次，Qt 通过队列信号读取最新快照。设备适配器有独立的采样频率。

## 离线性能对比

在同一台 Windows x64 电脑和同一 CPython 3.13.17 环境上，分别对提交 `d773ce2` 的 poddesk 和 Rust 1.101.0 release 构建运行 [同一脚本](../qa/bench_backend.py)。每项执行七组，表中为每次操作的中位耗时，单位为微秒。数据均为模拟输入。

| 操作 | 原版 | Rust 版 |
| --- | ---: | ---: |
| 三个电量项的 AAP 报文 | 1.549 | 0.080 |
| 同一设备的重复 BLE 广播 | 2.147 | 0.108 |
| 128 个已有 Wi-Fi 网络的列表更新 | 120.487 | 58.527 |
| 空白界面快照 | 23.161 | 3.348 |
| 100 条历史下检查是否有活动任务 | 4.285 | 0.047 |
| 更新 32 台设备中的最后一台 | 2.138 | 0.735 |
| 单条传输进度 | 0.996 | 0.646 |
| 100 条历史、32 台设备、1 个活动任务的完整快照 | 578.025 | 25.127 |

这些测量只覆盖进程内操作。Wi-Fi 用例复用已解析的网络对象，未计入系统扫描、网络请求和对象构造。快照用例未计入界面绘制。数据不能用来推算实际无线带宽、设备连接时间或整机耗电。

## 实验性 AirPods 流转

桌面扩展通过相对路径依赖同仓库的 `bluetooth/crates/wair-ipc` 纯 Rust 编解码库，构建时保留 bluetooth 工作区。该库不启动服务、不加载驱动。AapSession 按 epoch 持有 Reports 和路由状态，`backend/src/routing.rs` 按单调时间处理 AAP 事件、音频采样和命令。Python 耳机线程串行写管道，独立 COM 线程仅在开启时运行。关闭模块或退出清理句柄。见 [接口](SMART_SWITCH.md) 和 [验收](SMART_SWITCH_VALIDATION.md)。
