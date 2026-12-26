# ai_oni

让大模型通过本地桥接协议观测和操控《缺氧》（Oxygen Not Included）。M0 提供殖民地摘要、时间控制、字符地图、单格检查和事件订阅。M1 增加挖掘、建造、拆除、建筑目录、待办管理、主线程耗时统计和客户端等待。M2 增加星体、库存、建筑实例、研究、复制人管理、房间、电力与管线、清洁、日程和打印舱接口。M3 扩展自动化线与运输轨道建造、设备启停/配方队列/过滤器、实时电路与管内介质、病菌与辐射图层、日程时间块编辑和打印舱物资包。M4 新增同帧批量选址预检、种植箱/农耕砖选种与自动收获、通用自动化阈值/范围/容量/阀门/信号开关/滑块读写、复制人紧急移动和观战镜头定位。

- `docs/PROTOCOL.md`：桥接协议的唯一契约。
- `agent/oni_ai/`：asyncio 客户端、确定性模拟游戏、地图渲染和 stdio MCP 服务。
- `agent/tests/`：基于模拟服务的协议和 MCP 端到端测试。
- `mod/`：.NET Framework 4.8（`net48`）游戏内 C# 薄桥接源码及安装说明；
  M0–M4 已在 Windows 实机编译通过（零警告零错误），M0–M3 已完成实机 AI 游玩验证，详见 [mod/README.md](mod/README.md)。

在仓库根目录使用已有 Python 3.14 虚拟环境，不需要安装本项目：

```sh
PYTHONPATH=agent agent/.venv/bin/python -m oni_ai.mock_game --port 8765
```

另一个终端运行测试：

```sh
agent/.venv/bin/python -m pytest agent/tests -q
```

支持项目级 `.mcp.json` 的 MCP 客户端可从仓库根目录加载已注册的 `oni` 服务（默认 `stdio`），也支持通过 `--transport streamable-http --host <IP> --port 8766 --allowed-hosts <HOST:*>` 以 Streamable HTTP 模式运行接入远端 MCP 网关（如 MCPHub）。配置使用 `agent/.venv/bin/python -m oni_ai.mcp_server`，设置 `PYTHONPATH=agent`。客户端若不以仓库为工作目录，请将命令和 `PYTHONPATH` 改成绝对路径。先启动模拟服务或安装 mod 并载入存档，再调用 `get_summary`、`view_area` 等工具；MCP 进程会在首次调用时连接。用 `ONI_BRIDGE_HOST`、`ONI_BRIDGE_PORT` 可覆盖默认 `127.0.0.1:8765`。

地图原点在左下角，x 向右、y 向上；矩形参数 x、y 表示左下角，显示时最高 y 在首行。模拟世界 64×48，起始空腔在 x=24..40、y=18..30，建议先查看 `{x:22,y:16,w:21,h:17}`。

MCP 连接后会立即订阅全部事件，持续保留最多 500 条。`wait_for_event(events, timeout_seconds)`
会取走缓冲中全部匹配事件；不匹配的继续保留，已有匹配时立即返回，否则等待首个匹配或超时。
正常结果为：

```json
{"events": [], "dropped": 0, "timed_out": true}
```

`events` 按接收顺序排列；`dropped` 是自上次 `wait_for_event` 正常返回以来，因溢出而丢弃的最旧事件数。
超时调用同样报告并清零此计数。重连会自动恢复全部事件订阅，已缓冲的历史保留；
协议没有断线期间事件的历史重放能力。可用事件以 `bridge.hello.events` 为准；
M2 源码和模拟器均声明九种事件（含 event.orders_drained、event.world_changed、event.research_changed、event.printing_ready），警报来自当前星体的殖民地诊断及全局通知。

摘要的 `world` 是全局网格，`active_world` 是当前星体的全局坐标矩形；
打印舱、诊断警报和可呼吸比例限定在该星体，地图与单格检查仍可查询全部坐标空间。
模拟器默认只有一个世界，`active_world` 等于整个 64×48 世界。
所有面向人的名称和说明由服务端清理：去标签、首尾空白和行首 •/-/*，非空多行用 `；` 合并，
压缩连续空白。客户端和 MCP 原样保留服务端返回内容，标识符保持原样。

真实 mod 约每秒读取一次游戏已计算的诊断和当前就绪通知，摘要读缓存，不主动求值。
警报包含 `source`、`count`；相同类型与标题的通知合并。按严重程度降序排列，同级诊断在前。
事件同时带 `source`、`count`、`world_id`，通知按类型与清理后的标题识别，数量变化不发事件。
氧气比例使用最多 5 个真实秒的缓存，载入或切换星体失效，避免每次摘要扫描网格。
base 地图只画结构，打印舱所有占格都标 P；管线、背景墙仅在 inspect 中列出。
同一诊断新进入警报或 severity 升高时发事件；降低、解除不发，解除后重现会重新发。
载入和切换星体后的首次读取只建立基线，不重播已有警报；玩家隐藏的诊断仍上报。
模拟器有 BreathabilityDiagnostic、FoodDiagnostic 两种自动诊断警报，由氧气和食物存量下降触发；
默认另有“未建造厕所”通知。测试可用 `MockGame.add_notification(type, text, ready=True)` 注入通知，
通过 `notifications` 列表解除或改变就绪状态，再调用 `advance` 或 `poll_diagnostics` 采样。
氧气低于 0.6/0.2 kg、食物低于 6000/3000 kcal 时分别模拟 warning/critical；
这些阈值仅用于模拟，真实 mod 完全采用游戏评级。模拟推进每真实秒采样一次，暂停时仍采样诊断。

模拟摘要的卡路里和食物总热量使用千卡，压力、呼吸、生命值使用 0..100 百分比；
可呼吸格子阈值为 0.05 kg。模拟速度采用 1/2/3 倍确定性推进，协议只规定对应游戏界面的三个档位。
模拟服务的 `before_handle` 回调可注入处理异常，验证 `-32603` 后同一连接仍可用；
`dispatch_gate` 可模拟主线程阻塞，默认超时 5 秒。测试同时覆盖错误优先级、分档和 flags 边界、
事件留存、500 条上限、溢出计数和重连后的订阅恢复。

C# 构建、安装、签名依据和运行时待验证清单见 [mod/README.md](mod/README.md)。
游戏 API 的事实依据是本地 `.gameref/api/`；公开成员使用强类型直接调用。
使用 `tools/win_build.sh` 在 Windows 专用构建目录远程编译（不安装 mod）；使用 `tools/win_deploy.sh` 一键编译并同步部署 C# Mod 与 Python MCP 服务。

## M1 玩家指令

MCP 提供 `dig`、`build`、`deconstruct`、`cancel_orders`、`set_priority`、`list_orders`、`list_buildings`、`get_building`、`stats` 和 `wait`。
area 支持 {"rect":{"x":23,"y":20,"w":1,"h":2}} 或 {"cells":[[23,20],[23,21]]}，
坐标均为全局坐标；重复格去重后最多 4096 格。优先级 1–9，挖掘默认 5。
dig 返回 affected、skipped_total、reasons 和最多 50 条 skipped；未探索、非固体/不可挖、
人造砖块和已有标记分别跳过。cancel_orders 返回各类型取消数；set_priority 只改待办。
`types` 接受 `dig`、`build` 和 `deconstruct`。建造和拆除按建筑计数，多格建筑只算一个。

先用 `list_buildings(query="厕所")` 查询 ID，再用 `get_building(id="Outhouse")` 查看尺寸、朝向和材料。
`build(building="Outhouse", x=29, y=22, dry_run=true)` 检查模拟存档的放置位置。
单个建筑的坐标是旋转后占地矩形的左下角，批量 `area` 用于 1×1 建筑。省略材料时每槽选当前星体库存最多的可用材料。
`deconstruct` 默认标记结构。设置 `include_utilities=true` 后也处理电线、管道、自动化线、运输轨道和背景墙。

list_orders 返回紧凑文本：完整 counts、truncated 及每项坐标、priority、progress_pct、reachable、status。
counts 不受类型筛选和 limit 影响；limit 默认 200、最大 1000。按优先级降序，再按类型、y、x 排序。
base 地图以 `+` 显示待建造的结构、以 `x` 显示挖掘标记，`inspect.orders` 列出该格上的挖掘、建造和拆除。
复制人 id 和 inspect.duplicants 使用同一种持久编号，不再以 Unity 运行时编号替代。
stats(reset=false) 返回服务端主线程处理耗时；reset=true 返回旧统计后清零。

wait(game_seconds=60, until_orders_done=false, stop_on_alert=true, real_timeout_seconds=120)
在游戏秒数达到上限、待办清空（启用时）、新 warning/critical（启用时）、暂停、真实超时或断线时返回。
真实时间上限必须大于 0 且不超过 300 秒，游戏秒数必须非负且有限。
轮询至少间隔 1 秒；事件可提前唤醒。暂停时明确说明时间不会前进，从不自动恢复。
返回 reason、elapsed_game_seconds、events、counts、counts_known 和 world_id；无关事件继续留给 wait_for_event。
断线/超时后无法取得最终快照时 counts 为最近成功读取值，首次快照失败或旧版 mod 不支持待办数时为零且 counts_known=false；存档卸载或等待期间切换星体返回 disconnected，world_id 保留原来的星体。
待办约每真实秒采样，从正数变零时发 orders_drained；读档和切星体后的首次检查只建基线。

模拟器每个复制人每 2 游戏秒完成一个可达挖掘，优先处理高优先级；完成后变为氧气并揭开四邻格。
可达规则是邻接非固体已探索格；测试可用 set_unreachable(x,y) 强制不可达。
(23,17) 为不可挖物，y=21、x=28..36 为人造砖块。模拟规则不代表游戏真实寻路或工作速率。

模拟器中的建造和拆除在材料可用且存在复制人时，以 10 个游戏秒完成，材料不足时保留待办和缺料状态。

## AI 观察与选址

建议每次接手殖民地先调用 `observe()`。它合并摘要、带坐标尺的地图和前 20 项待办，
默认以当前星体的打印舱为中心，缺少打印舱时定位该星体的复制人，再退到星体中心。
默认地图为 41×25，可以通过 `w`、`h` 调整，或同时提供 `x`、`y` 指定左下角。
地图自动裁剪到当前星体，`overlay` 支持 base、oxygen、temperature、disease 和 radiation。
连接到尚未提供 `orders.list` 的旧版 mod 时，概览会注明待办查询不可用。

`inspect_area(area={"rect":{"x":28,"y":21,"w":4,"h":4}})` 一次返回区域内每格的完整信息，
也支持 `{"cells":[[29,22],[30,22]]}`。去重后最多 64 格，结果保留输入顺序，
未探索的格子只返回坐标和 `explored=false`。

`find_build_locations(building="Outhouse", area={"rect":{"x":28,"y":22,"w":5,"h":1}})`
预检候选左下角（支持 `orders.preview_many` 时单次批量预检全部坐标，旧版 mod 对 1×1 建筑分批合并请求），返回可放位置、实际材料、占地及拒绝原因。最多检查 64 个不同位置，
默认找到 10 个后停止，`checked` 和 `remaining` 表示已查与未查数量。
可用 `orientation`、`materials` 指定朝向和材料。占地越过世界边界的候选会记录错误并继续检查后续位置。

这些工具在 Python 侧组合已有协议请求。查询依次执行，游戏运行时各部分可能跨帧。
选址中的候选独立预检，可能互相重叠，正式建造会重新校验。缺料仍可能允许下达建造指令。
推荐流程为 `observe → inspect_area/get_building → find_build_locations → build → wait → observe`。

## MCP 操作指引与信息提示

MCP 初始化时会提供操作指引，包含观察、查询建筑、选址、下单、等待和复查流程，
以及全局坐标、当前星体、单位、氧气缓存、跨帧读取和断线后核对待办的约定。
同一份内容可通过资源 `oni://guide/operations` 读取，读取手册无需连接游戏。

每个工具声明 MCP annotations。观察、查询和选址预检标为只读；
时间控制、下单、取消、改优先级、等待和统计标为会改变状态。
等待会消费事件缓冲，统计可清零计数，因此这两类也会改变 MCP 服务状态。
这些标注供 MCP 客户端判断工具行为，具体展示和审批方式由客户端决定。

`observe` 保留完整摘要、地图和待办，并补充暂停提示、警报级别计数、复制人状态、
当前列表中的不可达挖掘数量与带状态文字的待办数量。待办截断会明确提示继续查询。
复制人和食物的全殖民地范围、通知的全局范围、地图左下角和坐标方向会一起展示。
氧气和温度图附有分档说明，精确值通过单格查询获取。

桥接错误保留原始错误码、文字和 data，并补充对应的下一步提示。
断线或主线程超时后，应重新观察和核对已有待办，再决定重试，以处理指令已生效但响应未收到的情况。


## 高效率 AI 操作工具

M1 阶段的 26 个工具保留，以下为其中的高级组合工具。完整架构、后续游戏接口设计和验收顺序见 [ARCHITECTURE.md](docs/ARCHITECTURE.md)。

| 工具 | 示例与用途 |
|---|---|
| get_capabilities | 无参数。查询当前实际 mod 版本、in_game、capabilities、events |
| observe_changes | 首次无参数，随后传 since=上次的 snapshot_id。仅返回变化的摘要字段、地图行和待办 |
| scan_map | rect={"x":22,"y":16,"w":21,"h":17}, symbols="#?"。统计字符并给出连续区段的全局坐标 |
| preview_builds | sites=[{"building":"Outhouse","x":29,"y":22}]。多个建筑独立预检、占地相交和材料预算 |
| execute_plan | steps=[{"action":"dig","params":{"area":{"cells":[[23,20]]}}}]。按顺序执行最多 32 步 |
| summarize_orders | sample_limit=1000, group_limit=20。汇总各类待办、不可达及游戏状态文字分组，附坐标示例 |

observe_changes 同一进程保留最近 8 份快照，返回 mode=full/delta/invalidated。
full 包含完整 observation，delta 的 changes.summary 只包含变化字段；changes.map.rows 列出变化行的 y 与 row。
orders_changed=true 时 changes.orders 是新列表，false 时复用之前的列表。读档、重连、切换星体或快照过期时重建基线。

scan_map 默认 symbols="" 只给字符统计；若提供字符，返回水平连续区段 matches（x/y/w/h/symbol）。
单次扫描最多 65536 格，内部遵循协议 4096 格限制；通过 next_offset 分页，同一动态区域的再次扫描可能变化。
地图字符无法准确区分重叠结构和实际元素，需进一步查询 inspect。

preview_builds 汇总预检成功项的材料需求，按材料 ID 合并，库存是观测值，不扣除其他待办预留。
overlapping_sites 是占地矩形相交的索引对；不同建筑层可能允许重叠。
execute_plan 对参数和全局坐标预检查后按序提交，支持 stop_on_error、stop_on_skipped、expected_world_id。
结果保留每步原始回执、状态计数和 remaining 未执行索引。已生效操作不回滚。
completed_with_issues 表示所有步骤处理完但有错误或跳过；uncertain 表示无法确定当前步骤结果，应先查询游戏。
同一 MCP 进程中的写操作和 execute_plan 串行执行。

可以通过 `ONI_CONNECT_TIMEOUT`（默认 5 秒）、`ONI_REQUEST_TIMEOUT`（默认 15 秒）配置客户端超时。
服务端仍按协议处理 5 秒主线程超时。旧 mod 缺少待办接口时，wait 可等待时间或警报，counts_known=false 表示未取得待办数量。

模拟验证中，64 个 1×1 建筑候选仅需 2 次批量预检，逐格结果与 64 次独立预检一致。
暂停存档的默认完整快照为 2481 字节，未变化时的增量快照为 480 字节（以紧凑 UTF-8 JSON 序列化测量）。
这些指标反映传输请求数和 MCP 输出大小；真机延迟和主线程负载需部署后测量。


## M2 殖民地管理（协议 v0，服务版本 0.2.0）

M2 新增 34 个桥接方法，当前共 51 个方法、60 个 MCP 工具、9 种事件。
优先使用 get_capabilities 确认已加载 M2，旧 mod 的 M0/M1 方法仍可使用。
具体参数、数据格式、分页与错误码以 [协议 4.15–4.22](docs/PROTOCOL.md#415-m2-管理接口通用约定) 为准。

| 领域 | MCP 工具 | 用途 |
|---|---|---|
| 星体 / 批量读取 | list_worlds、select_world、read_snapshot、inspect_many | 发现星体，切换，同次主线程读取多个图层/格子 |
| 资源 | list_resources | 星体材料总量、可达库存、食物千卡、库存就绪状态 |
| 建筑实例 | list_building_instances、inspect_building_instance、set_building_priority、assign_building、set_storage_policy | 搜索可见已建成的建筑，查看内容及状态，修改设施优先级、分配、只收清扫标记的物品 |
| 研究 | list_research、select_research、cancel_research | 科技前置、成本、解锁、进度和队列管理 |
| 复制人 | list_duplicants、inspect_duplicant、duplicant_reachability、set_work_priority、learn_skill、set_food_permission | 健康、特性、属性、技能、技能点、个人工作组优先级、允许食物和路径检查 |
| 房间 / 电力 / 管线 | list_rooms、list_power、inspect_utilities、build_utility_path | 房间环境、电路额定值/储能、连接位掩码，电线/气管/液管路径建造 |
| 清洁 / 收获 | list_cleanup、set_cleanup、mop、inspect_mop | 查询和标记待办清扫、收获、拖地，取消或改优先级 |
| 日程 | list_schedules、duplicate_schedule、assign_schedule | 查询、复制、分配日程 |
| 打印舱 | printing_status、open_printing、choose_duplicant、reject_printing | 查询冷却、打开实际候选界面、选人、拒绝 |

### AI 操作示例

1. observe 或 read_snapshot 获取当前地图、摘要和待办。inspect_many 一次最多检查 128 格。
2. list_resources 查看材料与可达库存；list_building_instances 搜索具体设施并取得 instance_id；inspect_building_instance 查询状态及存储。
3. list_research 选择需要的科技，inspect_duplicant 查所需技能和工作组，再用 set_work_priority/learn_skill。
4. execute_plan 可以混合挖建拆、建筑设置、研究、技能、个人优先级、食物许可、清洁、拖地、日程和管线路径操作；逐步回传实际结果。
5. wait_for_event 可订阅 event.world_changed、event.research_changed、event.printing_ready，变化时重新观察。

M2 的 observe、observe_changes、inspect_area 自动使用新的同帧批量读取，较旧版本回退到已有方法。
建筑实例 ID、日程下标和打印舱候选 ID 都应在操作前按最新列表确认。
库存未就绪返回 null 而非零；查询过长的响应返回 -32002，可缩小区域或分页重试。
管线使用游戏正常的拖线入口，当前支持电线、气管和液管；游戏重算路径时 unexpected 会列出额外生成的格子。
M1 orders.build 仍不接受管线；独立使用 build_utility_path。

模拟器的 M2 状态支持跨星体库存、研究队列（建成研究站且游戏运行时进度增长）、研究解锁建筑、技能点消耗、
个人及设施优先级、分配、模拟管线连接、清洁收获与拖地、日程和候选生命周期。
这些是确定性协议测试用模型；工作速率、房间分区、路径代价、候选和科技内容均需以真实游戏为准。

未接入的高优先级能力包括小动物牧场精细配置、太空火箭航行控制、历史趋势报表与复制人个体差事改写模式。
这些功能的候选设计与真机验收项目见 [mod 说明](mod/README.md) 及 [架构文档](docs/ARCHITECTURE.md)。

## M3–M4 自动化、农业与深度控制（协议 v0，服务版本 0.4.0）

当前共 **63 个桥接方法、71 个 MCP 工具、9 种事件**（向下兼容 M0–M2）：

- **五种观测图层与高速选址**：`view_area`、`read_snapshot`、`observe`、`scan_map` 均支持 `base`、`oxygen`、`temperature`、`disease`、`radiation`；`orders.preview_many` 支持单次主线程调度预检 64 个多格候选点，`find_build_locations` 自动启用批量加速。
- **全类管线与实时网络**：`build_utility_path` 支持电线、气管、液管、自动化线（`LogicWire`）与运输轨道（`SolidConduit`）；`list_power_circuits` 查询实时电路负载与电池储能；`inspect_utilities` 查看气/液/固管内介质与逻辑信号。
- **设备精细配置与通用自动化控制**：`set_building_enabled`（启停）、`set_recipe_queue`（加工队列，`-1` 无限）、`set_storage_filter` / `set_element_filter`（存储与元素过滤）、`set_building_control`（统一配置智能电池高低范围 `activation_range`、温压传感器 `threshold`、储箱 `capacity`、调节阀 `valve`、信号开关 `switch`、通用 `slider`）。
- **农业、人员自救、日程与物资包**：`set_planting` 给种植箱/农耕砖选种或拔除并支持成熟自动收获；`move_duplicant_to` 紧急强制复制人移动自救；`set_schedule_blocks` 编辑 24 格日程时间块；`choose_care_package` 领取打印舱物资包；`focus_camera` 平滑定位玩家观战镜头。
