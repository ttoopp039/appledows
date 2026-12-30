# appledows 0.6.1 测试报告

2026-12-30，在 Windows x64 上以 `20400e8` 为基准，测试当前工作区的 24 个已跟踪文件改动和 3 个原有未跟踪文件。未修改产品代码、驱动、系统服务或已保存网络。

**发布复测已通过。** 修复后再次运行本文的 14 项 Python 用例和 2 项 Rust 模拟网卡用例，全部通过。编辑列表删除网络的测试还覆盖了取消和确认。下文保留修复前的结果。

这两项用同一套模拟网卡测试对比，基准版全部通过，当前工作区重复运行均失败。W3 另涉及桌面端的操作交接，需要独立修复。未在真实网卡上测量触发频率。

| 测试范围 | 通过 | 失败 | 跳过或忽略 |
|---|---:|---:|---:|
| Python 桌面端、预览、引擎自检与本机投送回环 | 193 | 0 | 1 |
| Rust 蓝牙服务 | 184 | 0 | 4 |
| Rust 无线服务 | 220 | 0 | 1 |
| 原套件合计 | 597 | 0 | 6 |
| 本次新增的 Python 边界与对照测试 | 6 | 8 | 0 |
| 本次新增的 Rust 模拟网卡测试 | 0 | 2 | 0 |

另测本机已有的 `dist/appledows-0.6.1-ui5`，五个页面均在离线演示模式生成截图并正常退出，适配器自检退出码为 0。此项只验证已有构建。未执行真实 AirDrop 广播、跨设备传输、蓝牙连接或无线切换。跳过项包括无线实机集成、蓝牙本机设备与安装状态检查、联网分类读取。

## 需求与交互偏差（Spec）

10 个失败用例对应 9 个问题。W3 的关闭和连接是同一处状态丢失的两种表现。优先级按本轮影响评估。P1 建议发布前解决，P2 影响实际操作或状态判断，P3 影响效率或提示。

| 编号 | 复现操作 | 实际结果 | 修复验收条件 |
|---|---|---|---|
| W1 · P1 | 并发模式空闲且未关联，向服务提交扫描，在处理命令的下一轮 tick 前关闭 Wi-Fi | 开关已为关，模拟网卡仍收到 `scan`。基准版通过 | 关闭后不再发送排队中的扫描，保留 AWDL |
| W2 · P1 | 扫描 A 时暂存 West 及完成事件，关再开 Wi-Fi，启动 B 后送达 A 的事件 | B 还没有结果就返回 West，`scanning=false`。基准版通过 | 旧结果不能结束新扫描，待 B 完成后只显示 B 的 East |
| W3 · P2 | 已有列表，状态轮询尚未结束时点刷新，在首批结果到达前立即关 Wi-Fi 或连接开放网络 | 两项操作都报「网络已变化，请先刷新」，开关显示未知。只有一次中断时操作成功 | 两次中断后仍能使用最近一次有效快照执行操作，过期回调无效 |
| W4 · P2 | 模拟 Windows 已连接信号 50% 的 WPA2 网络，加入同名、信号 90% 的开放网络，查看已连接网络详情 | 详情显示「开放网络」。开放网络信号降至 25% 后才正确。已确认显示错误，未证明实际切换网络 | 当前行和详情跟随 Windows 的已连接标志，显示 WPA2、50% 和正确配置 |
| W5 · P2 | Wi-Fi → 编辑 → 忘记，单击一次 | 直接提交 `forget`。详情页的「忽略此网络」有确认。基准版也存在。并发模式修改的是本机共享配置 | 两个入口均须在确认后才删除，取消时不发命令 |
| A1 · P2 | AirDrop 常开，回放 `ready → receiving(false) → link(up) → receiving(false)` | 第二次失败未显示，模拟一小时后仍提示「正在准备接收」。基准版显示失败。真实引擎是否会按此次序上报尚未验证 | 最后一次失败应退出准备状态并提示接收未就绪 |
| E1 · P2 | 模拟 WAirPods 正在控制耳机 A，打开搜索，尝试连接已配对的 B | 后端返回「请先退出其他耳机控制端」，搜索页仍显示通用配对说明，错误只在隐藏的详情面板里 | 当前页面明确提示占用原因，或在占用时禁止连接并说明原因 |
| W6 · P3 | 首次扫描快速完成，界面直接收到成功快照，8 秒内离开再进入 Wi-Fi | 再次发送 `scan`。界面见过扫描中状态时才会发送 `status` | 成功时间不受刷新帧率影响，8 秒内重进只查状态，手动刷新仍可扫描 |
| A2 · P3 | LocalSend 已开启且无目标，启动 AirDrop | 只显示 LocalSend 发现设备的文字，AirDrop 等待动画未启用。关闭 LocalSend 时正常 | AirDrop 准备期间无目标时显示等待状态，设置页保留各协议详情 |

依据包括 [无线服务开关说明](../wireless/README.md)、[更新记录](../CHANGELOG.md)、[桌面接口](../docs/contract.md) 和 [界面设计](../frontend/DESIGN.md)。W4 的同名匹配和 W5 的编辑入口均可追溯至基准版。W5 是两个入口的行为不一致，设计文件明确说明了详情页的确认要求。

## 实现与规范核查（Standards）

| 编号 | 代码定位及原因 |
|---|---|
| W1、W2 | [supervisor_wifi.rs](../wireless/crates/nekodrop-service/src/supervisor_wifi.rs) 291–310 行在无连接时跳过重启，原有清队列和隔离旧输出的行为随之失效。[supervisor_watchdog.rs](../wireless/crates/nekodrop-service/src/supervisor_watchdog.rs) 392–396、488–490、799–811 行消费结果和发送命令。建议分别检查未发送命令和已发出扫描的迟到事件。 |
| W3 | [wifi.py](../poddesk/wifi.py) 296–300 行只解包上次快照，未保留可继续交接的 `published`。[core.py](../poddesk/core.py) 327–335 行再次创建会话时丢失网络提供方和键。 |
| W4 | [wlan.py](../poddesk/wlan.py) 82–93 行把连接标志简化为网络名，[networks.py](../frontend/networks.py) 76–82 行在按信号排序后取第一个同名网络。 |
| W5 | [networks.py](../frontend/networks.py) 187–195 行直接提交删除，[device_pages.py](../frontend/device_pages.py) 749–766 行另有确认流程。 |
| A1 | [drop.py](../poddesk/drop.py) 244–247、308–321 行按文案去重，未感知 [core.py](../poddesk/core.py) 183–199 行已经将显示状态改回准备中。 |
| E1 | [headphones.py](../frontend/headphones.py) 103–105、210–212 行，已连接时搜索页只取搜索错误，连接拒绝原因保存在另一处。 |
| W6 | [desktop.py](../frontend/desktop.py) 98–106、147–149 行依赖先后两帧，[runtime.py](../poddesk/runtime.py) 37–43 行只发布最新快照。 |
| A2 | [transfers.py](../frontend/transfers.py) 259–267、282–287 行用拼接后的文案是否为空来决定准备动画，混入另一协议的文案。 |

另有两个维护建议，未计入缺陷数。网络身份字段在前端和后端分别组装，建议用共享测试覆盖同名、不同配置和安全类型。Wi-Fi 的四个快照字段可用带名称的结构保存，区分会话交接和错误恢复。

## 复测

在仓库根目录用 PowerShell 执行。新增用例独立运行，保留失败断言，便于修复后直接复测。它们不在默认 pytest 收集目录内。

~~~powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m pytest qa/repro_061.py -q --tb=short
~~~

本次结果为 `8 failed, 6 passed`。可追加 `-k preempt_reads` 单独检查 W3。W4、W5、W6 分别对应 `same_ssid`、`forget_needs_confirmation`、`reenter_wifi`。A1、A2、E1 分别对应 `reports_receiving_failure`、`initializing_without_targets`、`search_shows_why`。

以下配置使用本机已有的 Rust 工具链及离线依赖，仅对当前 PowerShell 进程生效。[运行脚本](run_wireless.py) 将无线源码复制到临时目录并加入 [模拟网卡用例](wifi_061.rs)，不改动工作区的 Rust 源码。

~~~powershell
$base = "$env:LOCALAPPDATA\appledows060-build"
$env:PATH = "$base\rust\bin;$PWD\build\toolchain\mingw64\bin;$env:PATH"
$env:CARGO_HOME = "$PWD\build\netcargo"
$env:CARGO_TARGET_DIR = "$base\net-target"
.\.venv\Scripts\python.exe qa/run_wireless.py
~~~

本次结果为 `0 passed, 2 failed`。W1 的关键输出为 `commands after power off: ["scan"]`。W2 返回了旧网络 West，扫描标志提前变为假。基准版同组测试为 `2 passed, 0 failed`。
