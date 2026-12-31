# appledows 0.6.1 桌面接口
Python 3.13，所有跨模块消息为新 dict（不可二次修改），值只含 JSON 类型。错误用适合展示的简短中文，不传绝对路径及原始日志。所有用户操作由中央控制器在单线程排序。窗口 render(view) 接收完整快照。
```
view={
 "demo":bool, "batch_rev":int, "files":[{"path":str,"name":str,"size":int}],
 "targets":[{"key":str,"name":str,"kind":"phone|tablet|laptop|desktop|unknown","protocol":"localsend"|"airdrop"}],
 "offers":[{"key":str,"name":str,"summary":str,"protocol":str}],
 "jobs":[{"key":str,"created":float,"paths":[str],"target"?:str,"name":str,"summary":str,"protocol":str,"incoming":bool,
          "phase":"queued|asking|sending|finishing|receiving|sent|stored|partial|declined|cancelled|unconfirmed|failed|interrupted",
          "done":int,"total":int|null,"reason":str,"can_cancel":bool}],
 "audio":{"current":str|null,"volume":int|null,"muted":bool|null,"outputs":[{"key":str,"name":str}],"issue":str},
 "wifi":{"power":bool|null,"manage":bool,"profiles":[{"key":str,"name":str,"auto":bool}],"source":str,"current":str|null,"networks":[NETWORK],"busy":""|"scan"|"status"|"connect"|"disconnect"|"power"|"auto"|"forget","issue":str},
 "airdrop_mode":"always|5min|10min|15min|20min|25min|30min|off", "airdrop_seconds":int|null,
 "awdl":"off|passive|starting|probing|expired|waiting|linked|retry|blocked", "can_wake":bool,
 "pods":PODS, "notice":str, "folder":str, "radios":{"localsend":STATUS,"airdrop":STATUS,"ear":STATUS}
}
NETWORK={"key":str,"name":str,"signal":int|null,"security":str,"saved":bool,"password":bool,"open":bool,"supported":bool}
STATUS={"enabled":bool,"detail":str,"preparing"?:bool}  # AirDrop 准备中时保留详情，设备区只显示等待动画
PODS={"source":"none|demo|ble|windows|external|aap","link":"unavailable|waiting|starting|disconnected|nearby|paired|linked|syncing|ready|stale",
 "epoch":str,"name":str,"model":str,"cells":[{"part":"left|right|case|headphone","pct":int|null,"charging":bool|null,"stale":bool}],
 "in_ear":[bool|null,bool|null],"reported":MODE|null,"shown":MODE|null,"allowed":[MODE],"pending":MODE|null,
 "case_event":str,"issue":str,"devices":[DEVICE],"searching"?:bool,"connecting"?:bool,"search_issue"?:str}
DEVICE={"key":str,"name":str,"kind":"paired|found|broadcast","selected"?:bool,"audio"?:bool,"connected"?:bool,"active"?:bool,"control"?:bool,"stale"?:bool,"model"?:str} 
# case_event 无则空串，有则唯一 id。devices 可选耳机列表，issue 直接显示。MODE="anc|transparency|adaptive|off"
```
## UI dispatch(dict)
每条含 "op" 字段。其余参数按以下给定。中央自动分配命令 id。
```
stage(paths:[str]), remove(path:str), clear(), send(target:str,batch_rev:int), send(targets:[str],batch_rev:int), direct_send(target:str,paths:[str]), answer(offer:str,accept:bool),
cancel(job:str), mode(epoch:str,mode:MODE), attach(device:str), toggle(module:"localsend|airdrop|ear",enabled:bool,allow_wake:bool=false),
follow_ear(), ear_select(device:str), ear_search(), bluetooth_settings(),
wifi(action:"scan"|"status"|"connect"|"disconnect"|"power"|"auto"|"forget",key?:str,password?:str,enabled?:bool),
media(epoch:str,enabled:bool), wake(), airdrop(mode:"always|5min|10min|15min|20min|25min|30min|off",allow_wake:bool=false),
demo(enabled:bool), scenario(name:"overlap|unconfirmed|switch|readonly|headphone|offline"), open_folder()
```
真实桌面启动时发送一次 follow_ear，等待已配对且具备已知 AirPods AAP 节点的耳机连接 Windows。等待阶段仅读取已配对设备，不查询附近设备或打开系统蓝牙。确认连接后自动建立控制通道。关闭模块后停止跟随。投送和媒体联动仍须手动开启。演示与截图模式不触发自动跟随。点击「连接」或「连接控制」直接触发一次 attach，选择和搜索不会主动建立 Windows 音频连接。蓝牙耳机开关单击生效。点击发送、取消、开启 LocalSend、摘耳暂停、切换演示以及退出均直接执行。接收请求仍需主动选择接收或拒绝。已保存和免密码网络单击即连接，新密码只需提交一次。AirDrop 由时长菜单直接选择，无需再次确认。UI 不直接接触后端。

开启 media 仅在本次真实 AAP 会话内有效。PODS 扩展字段 default_output、ear_detection、media、media_issue 分别表示已核实的默认输出、入耳检测三态、联动开关和诊断短句。case_hint 存在时，开盒来自身份未匹配的附近广播，界面只使用该提示，禁止拼接当前会话电量。AirDrop 在开关旁提示 Wi-Fi 可能短暂断开。仅在非演示模式选择常开或任一定时档时传 allow_wake=true，服务会记住恢复状态。收到 ready 后给首次链路探测留出 1.5 秒，未连通时最多请求一次。关闭、演示、超时和换代撤销自动授权。wake 仅在 can_wake 为真且用户点击重连后调用。存在任何活跃传输或待答请求时禁止唤醒。实际网络可用性根据引擎报告决定。服务缺失或禁用时进入 blocked，禁止重复唤醒，保留对引擎真实链路恢复事件的处理。
AirDrop 允许时长由控制器维护。always 在本次运行内常开，5min 至 30min 每档相差 300 秒，使用单调时钟计时，每次重新选择都会重置。airdrop_seconds 向上取整，仅计时中有值。off 或计时结束时不允许新增收发，仍在传输的任务继续处理直到终态。控制器在最后一个任务结束后关闭引擎。旧 toggle 操作仍映射到常开和关闭。进入和退出演示、引擎停止时清空原计时。
## Wi-Fi

正式启动到其他页面时，warmup 仅对已开启且空闲、列表为空的并发服务请求一次预扫描。进入页面时读取已有结果并发出 scan，最近 8 秒内已扫描成功则只发 status。点击刷新发出 scan。connect 使用当次扫描签发的网络 key，disconnect 的 key 是页面显示的当前连接名称，执行前均复核。NETWORK.password 为是否支持密码输入的布尔值。真实密码仅在连接命令中短暂使用，禁止将该命令原文写入任何日志、回执或快照。扫描期间按可见网络变化发布 busy=scan 的快照。手动开关和连接可中止只读扫描或状态轮询，先撤销旧代结果，再提交新操作。修改网络的请求互斥，切换演示时撤销旧代回调。并发模式经核验的服务管道使用 wifi-scan、wifi-connect、wifi-disconnect，0.6.0 新增 wifi-power、wifi-auto、wifi-forget，Windows 模式用 WLAN API。连接结果以实际状态为准。

## 耳机

启用真实耳机模块时使用 starting 表示正在检查蓝牙、请求开启或等待扫描就绪。Windows 报告蓝牙为 OFF 时，单次模块会话最多请求打开一次，最多等待 8 秒。仅在确认打开后启动 BLE 监听，启动中不显示不可用。失败时保留明确原因，后续只读检测可恢复。退出模块不切换系统蓝牙。演示不访问真实蓝牙。

poddesk.ear.Ear(emit:Callable[[dict],None])。方法 start(standby:bool=false), search(), select(device:str), attach(device:str), set_mode(epoch:str,mode:str), close()。后台自有循环，方法短时非阻塞，close 可等待合理时间。发送 {"event":"pods","pods":PODS} 全量，或 {"event":"status","detail":str}。中央封装代次。select 仅指定已配对音频设备或预览临时广播，切换时释放旧控制会话。attach 只接受已配对的音频设备，必要时请求 Windows 重连，等待已配对设备的真实连接状态，并核实 AAP 服务节点。search 异步主动搜索经典蓝牙，配对由系统蓝牙设置完成。服务优先使用 PodDeskBluetooth 和同名 .Aap 管道，核对服务 PID，兼容旧 WPodsService。
## 收发
poddesk.drop.Drop(protocol:str,folder:str,emit:Callable[[dict],None]) 每协议单独实例。start(), send(job:str,target:str,paths:list[str]), answer(offer:str,accept:bool), cancel(job:str), close()。命令均由单独工作线程调用。发现目标和来件用各自的不透明 key（中央另包代次），发送 job 由中央提供，接收 job 用原始 offer 的 key。emit 字段如下。
```
{"event":"status","detail":str,"preparing"?:bool}
{"event":"awdl","state":"ready|up|down"} # ready 仅表示进程就绪，up 表示接口可用
{"event":"peer","key":str,"name":str}
{"event":"gone","key":str}
{"event":"offer","key":str,"name":str,"summary":str}
{"event":"expired","key":str}
{"event":"job","key":str,"phase":str,"done":int,"total":int|null,"reason":str,"can_cancel":bool} # 后四字段可省略，phase 如上
{"event":"stopped","detail":str} # 不再可用，中央回收，所有目标过期
```
命令立即无效时 raise ValueError(中文)；已发出后按事件报告。没有 send 自动重试。后台不能泄露未授权身份或放宽入站接收条件。

## 0.6.0 交互细节

- 界面使用 frontend.desktop.MainWindow。Runtime.read 返回新快照或 None。直接拖放使用 direct_send，仅绑定鼠标松开处的目标键。多选使用同一个 batch_rev，每个设备持有独立只读文件句柄，按任务回执更新。设备类型优先来自引擎字段，缺失时使用名称推断，无法识别显示问号。
- created 为任务建立的 Unix 时间。发送路径来自本地验证文件，接收路径只取 stored 回执里可在收件目录内核验的文件，无法核验时仅打开收件夹。仅保存终态，保留最近 100 个任务。演示不写历史。
- audio(action="read"|"volume"|"output",key?:str,value?:int) 操作 Windows 播放设备，key 是当前会话的不透明标识，音量范围 0 到 100，写入前重新核对输出。sound_settings 打开系统声音设置。控制器仅使用 reported 显示已确认模式。
- Wi-Fi 的 status 仅读取状态，scan 主动扫描并重新签发选择键。power 和 auto 使用 enabled 布尔值。auto 和 forget 使用 profiles 的 key。NETWORK 增加 profile 与 auto。manage 为假时禁止提交保存管理和开关操作。Windows 使用 WLAN API，服务并发模式通过 stationEnabled 确认开关。连接命令的密码不会进入快照或本地历史。

## AirPods 智能流转实验（蓝牙服务 0.7.x）

全量快照增加 `pods.smart_switch`。使用现有 `dispatch` 发送 `{"op":"smart_switch","action":"configure|claim|release|disconnect|prepare_dual","device":DEVICE.key,"epoch":PODS.epoch}`，五选一。仅 configure 附带 settings 对象。查询直接读当前快照。仅真实已配对、选中的 ready 会话可开启。断线可用最新空 epoch 关闭。配置仅当前耳机模块内有效，关闭重置，服务不持久化。旧服务和演示不发送流转命令。代次、设备键、会话和设置均会复核。

测试版 5 保持操作和设置不变。`return_status` 为 released 时，本次请求后已收到新的对端归属报告。实际音源另看 `current_audio_source`。`route_history` 是最多 24 条脱敏状态变化组成的字符串数组，断开、换代或关闭实验时清空，界面只在用户点击时复制。0.7.1 候选服务增加 `ordered_idle_release`，0.7.0 使用原让出操作。

测试版 4 新增 prepare_dual。仅在用户明确点击断开并重连按钮时发出一次。通过 lease_ready、preparing_dual、pods.connecting、did_applied、last_link_did 和 connected_devices 分开判断临时授权、重连进度、兼容处理和实际连接数量。

测试版 2 起可单独发送 configure 的 `settings={"pause_other":true}` 开启新播放优先，前提是已启用智能流转。读取 `pause_status` 和 `peer_streaming`。对端停止音频流不代表播放器已暂停。测试版 3 增加 `return_status`，区分电脑停止播放后的让出请求和已确认让出。

[完整字段、默认值、调用代码和错误处理](SMART_SWITCH.md) · [实机验收与回退](SMART_SWITCH_VALIDATION.md)。前端不得把控制通道 ready、归属已确认、端点就绪或实听成功合并为一个结果。
