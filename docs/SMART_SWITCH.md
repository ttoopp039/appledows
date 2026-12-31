# 前端接入 AirPods 智能流转

实验功能。兼容耳机会话就绪后，桌面端会自动启用流转和暂停另一端，自动接管、让出及重连保持关闭。使用桌面后端的 dispatch 和 render(view)。仅有新服务时可以读能力，只有真实已配对、选中、控制已就绪的耳机会话可启动。演示、附近广播、外部只读模式和旧服务不启动实验。无需账号、手机应用或网络服务。关闭窗口到托盘后继续，退出、换耳机或关闭模块清理授权。蓝牙服务不会保存开关。

0.7.1 的[实机测试版](SWITCH_DEMO.md)通过独立入口 switch_demo.py 启动。frontend/smart_switch.py 在首次 configure 时显式选择手动模式，覆盖下面的自动策略默认值。0.8.0 正式入口也已接入流转面板。

## 交互和完整调用

```python
def send_switch(dispatch, view, action, **settings):
    p = view["pods"]
    selected = next(d for d in p["devices"]
                    if d["kind"] == "paired" and d.get("selected"))
    cmd = dict(op="smart_switch", action=action,
               device=selected["key"], epoch=p["epoch"])
    if settings:
        cmd["settings"] = settings.copy()
    dispatch(cmd)

# 读取最新全量快照。没有选中项时先在耳机列表选中，再等 ready 回报。
p = view["pods"]
route = p["smart_switch"]
# dispatch({"op": "ear_select", "device": row["key"]})
# dispatch({"op": "attach", "device": row["key"]})  # 明确点连接才用

# 每行示例对应一次独立操作，用当次 render 提供的最新 view。
send_switch(dispatch, view, "configure", smart_switch_enabled=True,
            auto_claim=False, auto_release=False, release_when_idle=False)
# 仅有本机连接、空闲佩戴时，用户明确点一次准备按钮才调用
send_switch(dispatch, view, "prepare_dual")
send_switch(dispatch, view, "configure", pause_other=True)
send_switch(dispatch, view, "claim")
send_switch(dispatch, view, "release")
send_switch(dispatch, view, "configure", auto_claim=True, auto_release=True,
            ignore_notifications=True, release_when_idle=True, idle_release_timeout=90)
send_switch(dispatch, view, "disconnect")
send_switch(dispatch, view, "configure", smart_switch_enabled=False)
```

只读查询直接访问 `view["pods"]["smart_switch"]`，无需额外命令。首次开启按 `service_capabilities` 中是否有 `smart_routing_v1` 判断。不要用 supported 阻止初次开启，否则尚未协商双连接时将无法启用。保留 settings 的原类型。不要跨会话缓存 key 或 epoch。关闭可携带断开后最新空 epoch 和原选中项的临时 key。重复读取快照不能触发写操作。

| 操作 | 语义及完成条件 |
| --- | --- |
| configure | settings 非空，按键局部更新。首次必须显式传 smart_switch_enabled=true。关闭重置设置和监听，结束 SDP 授权，原 AAP 控制继续。 |
| prepare_dual | 实验开启后由用户显式请求。只允许已授权的单机链路、佩戴且音源空闲时断开一次。要求电脑无音频或通话，确认断开成功后等待 1 秒，再次核对选择及授权，尝试重连同一副耳机一次。关闭或换目标会取消尚未派发的重连。不等同于双连接成功。 |
| claim | 请求归属并向已确认的唯一对端或当前播放对端交接。需要佩戴、已知身份和音源、无通话。已经拥有时可直接核验输出。只在明确手动请求或另行选择的空闲重连路径中设置立体声默认输出，保留通信角色。 |
| release | 优先尝试暂停，发出让出归属请求，保留物理连接。以 ownership=other 确认。不能保证手机开始播放。 |
| disconnect | 请求 Windows KS 音频断开，音频或通话活动时拒绝。以同一个 paired 行 connected=false 为准。手动断开不会触发自动重连，恢复用 attach。 |

## settings

| 字段 | 类型、默认值 | 行为 |
| --- | --- | --- |
| smart_switch_enabled | bool，false | 控制本次选择的实验授权 |
| pause_other | bool，false | 新播放优先，独立开关。双连接时根据手机新音源或媒体开始声明暂停当前 Windows 播放器并按需让出。电脑新起播通过现有 Smart Routing 请求对端让出，不能直接控制 iOS 播放器。可单独开启，无需勾选 auto_claim 或 auto_release |
| auto_claim | bool，true | 只对新起播请求接管，常规自动路径要求默认立体声输出已匹配 |
| auto_release | bool，true | 对端起播、接管或本地空闲时让出。检测到手机通话时优先让出，Windows 通信活动优先保护 |
| ignore_notifications | bool，true | 非 GSMTC 播放的持续活动门槛为 2.2 秒，关闭时 1.2 秒。始终排除系统声音会话 |
| release_when_idle | bool，true | 长空闲时独立释放物理连接。仅想手动控制时和 auto_release 一同关闭 |
| idle_release_timeout | 整数秒，90 | 30 至 1800。按最近一次操作后重新观测的本地连续空闲计时 |
| auto_reconnect | bool，false | 仅程序空闲释放前目标为默认输出且 auto_claim 开启时可用。等 5 秒、静默至少 1.5 秒、媒体和音频同时起播至少 0.8 秒后尝试一次。用户新选输出、手动断开、意外掉线均不触发。断线期间无法得知对端通话，故单独选择，默认禁用 |

通话保护固定开启。没有可关闭的 protect_calls 设置。布尔不接受 0/1，超范围、未知键及非 configure 操作携带 settings 都拒绝。授权作用于一副耳机。关闭后若设备已缓存兼容标识，需在空闲时正常重连，程序不会为清缓存强制掉线。

## smart_switch 全量快照

| 字段 | 类型与值 | 含义 |
| --- | --- | --- |
| enabled | bool | 本次实验已请求开启，等待管道确认时可为 true |
| supported | bool | 新服务、本机在活动列表中、音源和归属均有有效报告。仍需核对对端、通话、佩戴等条件 |
| state | string | 见下方状态说明 |
| current_audio_source | local / remote / idle / unknown | 耳机音源报告。单连接无归属也可能报告 idle |
| local_playing | bool | 最近的 Windows 应用会话活动，未监听时 false |
| remote_playing | bool 或 null | 当前音源或对端媒体声明，未知时 null，通话也可占用音源 |
| call_active | bool 或 null | Windows 活跃采集、SCO、音源通话或麦克风位。未知不授权接管 |
| connected_devices | string[] | 当前活动项，每项为 local 或 remote，顺序不固定，可能有多个 remote。无身份和地址 |
| ownership | local / other / unknown | AAP 归属确认，other 不表明具体哪台设备在播放 |
| cooldown_remaining | 非负整数秒 | 向上取整的剩余冷却时间 |
| last_error | string | 无错误为空串，错误码见下文 |
| service_capabilities | string[] | 0.7.0 可返回 smart_routing_v1、scoped_did。0.7.1 候选版增加 ordered_idle_release，0.7.2 候选版再增加 avdtp_route_hold（支持有序空闲释放 + A2DP/AVDTP 路由暂停与恢复）。未协商时为空列表 |
| service_version | string 或 null | 当前支持 0.7.0、0.7.1 和 0.7.2。没有有效报告时为 null |
| lease_ready | bool | 服务已接受这副耳机的临时兼容授权。授权到退出或关闭为止，服务重启需要重新开启 |
| preparing_dual | bool | 正在按用户请求断开或等待一次重连。派发后看 pods.connecting 和最新设备行 |
| last_link_did | bool 或 null | 意外断线前最后一次受监测的链路是否已生成兼容应答。未知或新会话就绪后为 null |
| did_applied | bool | 当前物理链路的代理已生成过兼容 SDP 响应。不能证明耳机接受或缓存了它 |
| endpoint_verified | bool | 监听期间目标容器的唯一双声道端点同时是控制台和多媒体默认输出 |
| playback_verified | bool | 本地实际活动、输出、归属和耳机本地音源报告一致且无通话。最终出声仍需人耳确认 |
| peer_streaming | bool 或 null | 双连接下对端最近一次明确的媒体流声明，不等同于手机播放器状态 |
| return_status | string | 电脑停止或静音后主动让出的最近 12 秒反馈。空串为无反馈，requested 等待归属报告，released 表示请求后新收到归属为其他设备的报告。是否已恢复手机音源另看 current_audio_source |
| route_history | string[] | 最多 24 条脱敏状态变化，行首为本次监听开始后的相对秒数，后续为动作、状态、应用音频活动、系统媒体播放、客户端占用、静音、目标匹配、通话、连接数、音源、归属、对端流声明及反馈。只供展示和手动复制，不解析为业务事件。关闭、断开或换代清空 |
| pause_status | string | 最近 12 秒的暂停反馈。空串为无反馈。local_requested、local_paused、local_unconfirmed 分别为已请求、同一播放器回报暂停、未确认。peer_requested、peer_stream_stopped、peer_unconfirmed 分别为已请求让出、对端报告停止流式播放、4 秒内未确认 |
| settings | object | 上表完整配置 |

新播放优先要求佩戴、立体声默认输出匹配、仅一个对端、可信音源和归属且无通话。打开或重连时仅记录当前状态。电脑媒体会话从非播放变为播放并持续检测到应用音频至少 0.55 秒才发出交接请求。冷却期间新意图最多保留 6 秒，停止播放、手动操作或对端重新起播会取消。持续播放中换曲或播放器没有系统媒体控制时可能无法识别。手机端使用耳机上报的媒体音源变化或媒体开始声明，重复报告合并。手机实际暂停需核对手机进度条，无法强制或证明 iOS 播放器暂停。原有两个自动选项独立工作，关闭新规则不撤销它们。

状态集合为 disabled、disconnected、connecting、connected_idle、playing_local、playing_remote、claiming、releasing、call_protected、cooldown、error。没有音源报告时查看 unknown，不由 connected_idle 推断允许接管。断线看 paired 行，通话和错误优先显示。控制命令只入队，界面等待新快照，禁止乐观显示成功。

- 手机播放时，电脑先静默至少 1.2 秒，再出现持续应用音频。有媒体播放证据时门槛 0.55 秒。正常顺序为 playing_remote → claiming → cooldown → playing_local。归属等待 4 秒，若仍有本地活动，再给音源核验 5 秒。
- 另一端起播或请求接管时，电脑尝试暂停当前媒体，进入 releasing 或直接收到归属变化。失去归属后不因同一段持续音频反抢。5 秒冷却期间手动操作可优先，安全检查保留。
- 测试版 6 在 pause_other 或 auto_release 开启时，若电脑持有归属或本轮播放已确认电脑音源、单一对端仍在线、佩戴和输出正常且无通话，电脑有过实际媒体播放再暂停、系统静音或所有活动应用会话显式静音，连续约 1.2 秒无应用声音后即请求让出。无系统媒体信息（非 GSMTC）的播放器在持续播放后停止时，即使仍保持 WASAPI 句柄，也在约 2.5 秒后让出（仅当存在活动 GSMTC 媒体播放且未静音时保留静音片段保护）。电脑暂停后收到手机起播或接管请求也可直接让出。主动让出确认后冷却时间缩短至 1 秒，方便反复双向切换。若未收到任何新归属报告，仍是原对端且静默和安全条件持续满足，约 1.5 秒后最多补发一次，4 秒总超时不延长。搭配候选服务 `PodDeskBluetooth 0.7.2` 时，释放同时执行 `MediaInfo(NO, 100)` → `NearbyScore(10, 0)` → `OWNS_CONNECTION=0` 并发送 `AVDTP SUSPEND` 暂停 Windows A2DP 活动流。iOS 是否恢复原应用音频仍需实听。
- 其他情况下 auto_release 开启且电脑连续空闲 6 秒可让出归属。长空闲断开后为 disconnected，等待用户连接、Windows 自行连接或明确选择的空闲重连。物理连接和控制通道独立。
- 应用默认不把声音切到外放设备。GSMTC 暂停失败、独占音频、Windows 自行回退输出、断线后新起播均有外放风险。自动恢复仅限成功暂停、仍为当前且仍暂停的同一媒体会话，限 15 秒并须先核验输出。

## 出错时如何展示

控制器拒绝通过 view.notice 提示，耳机工作线程拒绝通过 pods.issue 提示。异步错误读 last_error。旧服务保留电量、佩戴、模式和手动连接。切换目标或控制代次后取消旧操作，不自动重复派发。

| 错误码 | 建议提示 |
| --- | --- |
| lease_failed、service_changed、service_unavailable、service_rejected | 服务不支持、已变化或拒绝操作。检查版本和当前控制端，等 ready 后重新开启 |
| inventory_failed、device_changed、peer_link_lost | 设备列表变化或对端加入后连接丢失。保留对端播放，等待手动连接 |
| local_call、remote_call、audio_busy、not_ready、interrupted | 正在通信、仍有活动或缺少可信报告。检查佩戴与通话，暂不切换 |
| command_timeout、ownership_timeout、playback_unconfirmed | 命令、归属或实际音源未确认。显示最后一次真实状态 |
| audio_unavailable、output_failed、output_timeout、output_changed | 检查系统媒体权限、默认输出和立体声端点。尊重用户新选择 |
| pause_failed、pause_timeout | 暂停未确认，请先手动暂停并注意外放 |
| disconnect_failed、disconnect_timeout、reconnect_failed、reconnect_timeout、reconnect_blocked | Windows 连接操作未完成或条件变化。在系统蓝牙中核实，避免连续重试 |

[验收、升级与回退](SMART_SWITCH_VALIDATION.md)
