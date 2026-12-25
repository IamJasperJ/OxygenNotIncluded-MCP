# AI 操作层与后续接口设计

本文件描述当前代码组织、AI 操作流程与未来扩展方向。游戏与 Python 之间的现行网络契约仍是 [PROTOCOL.md](PROTOCOL.md)。
M2 已按用户授权写入正式协议 4.15–4.22，并同步实现 C#、模拟服务、客户端和 MCP；其余候选接口仍需先确定协议。

## M2 当前落地状态

当前服务版本 0.2.0，协议号仍为 0。共 51 个桥接方法、60 个 MCP 工具和 9 种事件。
P0 已具备星体、资源库存、建筑实例、同帧批量观察、研究与复制人管理。
P1 已具备房间环境统计、电力额定信息、管道连接、气液管与电线路径、清洁收获拖地、日程复制分配、打印舱复制人选项等。
仍待签名：建筑启停、完整材料过滤器、复制人移动、实时电路/管内介质、自动化和运输轨道建造、危险格子图层、日程块编辑、打印舱物资包。下文候选表保留完整设计方向，具体当前方法以正式协议为准。

新增管理层按领域放置：IManagementApi、ManagementHandlers.cs，ManagementWorld/Research/Duplicants/Environment/UtilityPaths/Cleanup/Schedules/Printing.cs；
Python 管理客户端 management_client.py、MCP 注册 management_tools.py 和模拟管理模型 mock_management.py。
状态变更仍走原有主线程调度及 MCP 写操作锁。任意领域可独立扩展。

## 1. 代码职责

```mermaid
flowchart LR
    AI[AI / MCP 客户端] --> Tools[MCP 工具]
    Tools --> Session[McpSession]
    Session --> Workflows[观察、地图查询、快照、计划]
    Workflows --> Bridge[BridgeClient]
    Session --> Bridge
    Bridge --> RPC[本地 JSON-RPC]
    RPC --> Game[主线程分发]
    Game --> Api[GameApi]
    Api --> ONI[缺氧游戏]
    RPC --> Mock[模拟服务]
    Mock --> State[模拟游戏状态]
```

| 模块 | 负责 | 扩展方式 |
|---|---|---|
| `agent/oni_ai/protocol.py` | 已实现协议的名称、错误码、数据类型 | 正式协议生效后添对应类型 |
| `bridge_client.py` | 连接、请求 ID、响应匹配、超时、事件订阅与游戏等待 | 添小型强类型方法。组合逻辑放工作流模块 |
| `mcp_session.py` | 单 MCP 进程的连接、重连订阅、写操作串行化、错误提示、快照存储 | 接入其他工具时复用 run/invoke；等待事件使用独立锁 |
| `geometry.py` | 全局格子、矩形、去重、边界、分块 | 坐标约定在此复用 |
| `observation.py`、`map_query.py` | 基地概览、单格批量查询、选址、地图统计与搜索 | 组合现有协议读方法；服务端提供批量方法后可替换内部调用 |
| `snapshots.py` | 有界快照存储和差异计算 | 比较同世界同范围数据，遇重连或读档重新建立基线 |
| `order_report.py` | 待办的采样统计、状态文字分组和坐标示例 | 汇总以完整计数和实际返回条目为依据 |
| `planning.py` | 多建筑预检、材料核算、多步下单和逐步结果 | 改进预检、增加正式协议的操作类型 |
| `render.py`、`mcp_guide.py` | 面向 AI 的地图、摘要、操作指引 | 原始协议结果保留；紧凑文本与结构化结果在此选择 |
| `mock_state.py`、`mock_buildings.py` | 确定性的游戏状态和建筑模型 | 实现协议行为与错误码，方便模拟复现 |
| `mock_game.py` | 模拟服务 TCP、握手、订阅、注入故障 | 与游戏状态分离，命令行入口保持兼容 |
| `mod/src/Handlers/RequestHandlers.cs` | 方法注册、参数校验、错误优先级与地图字符转换 | 注册一个方法就同时纳入 hello.capabilities |
| `mod/src/GameApi/IGameApi.cs` | 组合会话、世界读取、建筑目录和待办接口 | 领域服务依赖所需子接口，主入口沿用组合门面 |
| `mod/src/GameApi/OniGameApi*.cs` | 公共生命周期、摘要、格子观测、挖掘待办和事件 | 每类游戏 API 调用放其对应领域文件 |
| `mod/src/GameApi/BuildingCatalog.cs`、`BuildingOrders.cs` | 建筑定义、材料、建造/拆除及待办生命周期 | 分离静态定义、动态库存和实际指令 |
| `mod/src/Net`、`MainThreadDispatcher.cs` | 网络收发、主线程排队与执行统计 | 传输与游戏功能分别维护 |

游戏内桥接负责事实和玩家指令；自动选址、建筑规划、优先级策略等放 Python。
游戏主线程只读取必要属性或提交游戏原有动作。动态对象、Unity 引用与 Harmony 补丁留在 GameApi。
观察层的输出应携带作用范围、时间、单位、是否截断等必要上下文；未知值用 null 或显式状态表示。

## 2. 当前 AI 交互流程

| 操作场景 | 入口 | 返回和效率 |
|---|---|---|
| 接手已有存档 | get_capabilities → observe 或 observe_changes | 明确已载入版本、当前星体、警报、复制人状态和待办 |
| 反复检查变化 | observe_changes(since=上次 snapshot_id) | 只返回发生变化的摘要字段、地图行与待办；首份或失效后完整返回 |
| 找地形或环境 | scan_map | 统计字符，返回连续区段坐标；大矩形自动分块，每次桥接面积不超过 4096 |
| 查具体格子 | inspect/inspect_area | 精确元素、质量、摄氏温度、建筑、待办 |
| 查和选建筑 | list_buildings、get_building、find_build_locations | 由游戏校验可放位置 |
| 多建筑规划 | preview_builds | 多位置独立预检、相交占地提示、材料需求合计与库存观测 |
| 连续下令 | execute_plan | 同一 MCP 调用内按序执行，逐步保留回执，失败时报告剩余步骤 |
| 检查工作进展 | wait、list_orders、summarize_orders、observe_changes | 事件及时唤醒，定期读当前数据，核对待办 |

### 读取与一致性

- M2 的 world.snapshot、world.inspect_many 在同次主线程调度完成。自动定位地图仍需先取得摘要，旧版桥接回退到数个请求。其他复合读取仍可能跨帧。
- 地图搜索按全局坐标 y/x 递增返回水平区段。扫描最多 65,536 格，分页只限制返回区段数。再次分页会重新读取；游戏运行时可能变化。
- 快照只存最近 8 份，使用显式 ID 选择基线。地图变化按完整行返回，包含空格。摘要变更字段为完整的新值，待办变化时返回整个新列表。连接/存档变化使历史失效。星体切换后返回新范围的完整数据。
- 地图的结构字符无法区分具体建筑 ID或重叠层，氧气/温度数字是档位。地图统计只统计字符格子数，具体物体与可达性以游戏查询为准。
- 选址是独立预检，1×1 建筑按最多 50 个格子分批，保证跳过原因不会被协议截断。多个有效位置可能相交；不同层的建筑也可能允许占地相交。材料需求汇总只针对预检通过的建造项，库存是读取时的观测值，未扣除其他预留或待办。
- 下单前校验计划所有参数结构、坐标和能力。游戏中的放置有效性等语义以逐步执行的结果为准，已经完成的步骤不会回滚。主线程超时、内部错误或断线可能发生在动作部分生效后，结果标记为 uncertain 并停止后续步骤。

### 可配置的连接

`ONI_BRIDGE_HOST`、`ONI_BRIDGE_PORT` 选择本地端口或回环转发入口。
`ONI_CONNECT_TIMEOUT` 默认 5 秒，`ONI_REQUEST_TIMEOUT` 默认 15 秒，均为正数。
底层游戏主线程执行超时仍遵循协议 5 秒。请求等待超时不等价于取消已发送给游戏的命令。
MCP 自动重连并重新订阅事件；快照基线失效。单个 MCP 进程的写操作与执行计划共用同一把锁，外部玩家或另一个连接仍可改变游戏。

## 3. 候选游戏接口

以下是未来接口设计，方法名、字段仅作拟议名称。已查看 .gameref/api 中真实导出签名；有签名只表示 API 可供调研，实际调用语义仍需游戏验证。
优先级以 AI 能独立维持和发展殖民地为目标分阶段安排。

| 优先级 | 领域 | 建议读取 | 建议操作 | 已有游戏 API 线索 |
|---|---|---|---|---|
| P0 | 星体 | 已发现的世界、全局矩形、名称、是否火箭内部、复制人归属 | 切换当前星体 | ClusterManager.WorldContainers、GetDiscoveredAsteroidIDsSorted、GetWorld、SetActiveWorld；WorldContainer.id/IsDiscovered/IsModuleInterior/WorldOffset/WorldSize |
| P0 | 资源 | 每星体已发现资源、可达/总质量、食物库存，按 tag 筛选和排序 | 管理存储过滤项 | WorldInventory.GetAccessibleAmounts、GetAmount、GetTotalAmount；DiscoveredResources.GetDiscovered；Storage.MassStored/Capacity/items |
| P0 | 建筑实例 | 实例编号、占地、状态项、所属星体、工作开关、当前材料与存储 | 开关、配置、日常优先级 | Components.BuildingCompletes；Building.Def/PlacementCells；KPrefabID.InstanceID；KSelectable 状态；Storage |
| P0 | 批量观测 | 同帧摘要、按需图层与批量格子详情、建筑与待办、分页 | — | 现有 GameApi 的 Summary/ReadArea/Inspect/ListOrders；使用同一次主线程调度 |
| P0 | 研究 | 科技树、每项进度、前置科技、解锁内容、当前队列 | 选择、清除、取消研究 | Tech.requiredTech/costsByResearchTypeID/unlockedItemIDs/IsComplete/ArePrerequisitesComplete；Research.GetResearchQueue/GetTechInstance/SetActiveResearch/CancelResearch |
| P0 | 复制人 | 技能、特性、当前差事、个人优先级、可做与禁用工作 | 每类工作优先级、学习技能、移动命令（待确认入口） | ChoreConsumer.GetPersonalPriority/SetPersonalPriority/IsChoreGroupDisabled；MinionResume.AvailableSkillpoints/HasMasteredSkill/CanMasterSkill/MasterSkill；Klei.AI.Traits/Attributes |
| P1 | 电力 | 电路、生产、消费、储能、电线额定功率、过载 | 接线、取消管线建造、开关 | Wire.NetworkID/GetWireConnections/GetMaxWattageRating；Generator.CircuitID/JoulesAvailable/BaseWattageRating；IUtilityNetworkMgr.GetConnections/GetNetworks |
| P1 | 气液管线与运输 | 端口、连接方向、每格介质、流动和网络 ID | 从路径生成游戏合法的管线路径及待办 | Conduit.GetFlowManager/GetNetworkManager；IUtilityNetworkMgr.GetDisplayConnections/CanAddConnection；BaseUtilityBuildTool/UtilityBuildTool/WireBuildTool |
| P1 | 自动化 | 端口、逻辑网络、信号、设备当前阈值 | 放置线路与配置支持的传感器 | LogicWire.GetWireConnections、GetNetworkManager；其他组件需导出 |
| P1 | 房间与环境 | 房间类型/面积、房间内设施、温度/气体质量、液体分布 | 规划房间后提交现有建造/挖掘 | RoomProber.rooms/GetCavityForCell；Room.cavity/roomType/buildings；CavityInfo.cells/NumCells；Grid.Element/Mass/Temperature |
| P1 | 健康与危险图层 | 病菌种类和数量、辐射、光照、穿戴状态、复制人需求与健康 | 管理适合的医疗/防护设施（需确认入口） | Grid.DiseaseCount/DiseaseIdx/Radiation/LightIntensity；PrimaryElement.DiseaseCount/DiseaseIdx；防护服类型需补签名 |
| P1 | 清洁与标记 | 可扫物品、液体待清理、可收获植物 | 清扫、拖地、收获、取消、优先级 | Clearable.MarkForClear/CancelClearing；HarvestDesignatable.MarkForHarvest/SetHarvestWhenReady；MopTool、Moppable（标记入口还需校验） |
| P1 | 日程与分配 | 日程、成员、时间块、床位/设施所有者、食物许可 | 复制日程、修改时间块、分配床位、食物许可 | ScheduleManager.GetSchedules；Schedule.GetBlocks/Assign/SetBlockGroup；Assignable.CanAssignTo/Assign/Unassign；ConsumableConsumer.IsPermitted/SetPermitted |
| P1 | 打印舱 | 冷却、可选复制人与物资包的真实选项、选项属性 | 按当前选项 ID 选择或拒绝 | Immigration.ImmigrantsAvailable/GetTimeRemaining；ImmigrantScreen.Telepad、CharacterSelectionController、ITelepadDeliverable；最终确认入口需验证 |
| P2 | 生产与物流 | 配方、加工队列、产量、库存、运输与存储过滤 | 排队配方、调整存储配置、调整产量 | Storage.GetMassAvailable/RemainingCapacity，配方和过滤相关类型需导出 |
| P2 | 农业和牧场 | 生长进度、收获条件、动物状态、房间与饲料 | 自动收获、种植、饲料与放养设置 | HarvestDesignatable、Harvestable、Room.creatures/plants，生长与牧场类型需导出 |
| P2 | 历史和趋势 | 每周期氧气、食物、热量、压力、电力等报表 | — | ReportManager.reports/TodaysReport/YesterdaysReport/FindReport；需要核实报表条目和单位 |
| P2 | 太空 | 已发现星体与火箭位置、舱内世界、模块、任务状态 | 高级火箭与航行操作 | ClusterManager.WorldContainers/GetWorldIDsSorted、WorldContainer.IsModuleInterior；火箭类型需导出 |
| P2 | 存档与画面定位 | 当前存档标识、可用存档列表、画面范围 | 显式保存/加载指定存档，定位目标格；保存与载入要跟踪完成事件 | SaveLoader.GetActiveSaveFilePath/GetAllColonyFiles/Save/Load；CameraController.GetWorldCamera/SetTargetPos |
| P3 | 复制人控制模式 | 合法差事候选、优先级、路径成本、失败前置条件、当前行为 | 选择或调整游戏原有差事 | ChoreConsumer.FindNextChore；Chore+Precondition+Context.IsSuccess/failedPreconditionId/cost；ChoreDriver.GetCurrentChore/SetChore；Navigator |

### 候选接口的设计形态

1. 分页列表统一使用筛选、排序和完整计数；数据来自当前指定 world_id。全局查询需要明确 scope。建筑实例、复制人和待办应区分 ID 的持久性；游戏内部 Unity 实例编号不可直接当存档持久 ID。
2. 建筑详情分成定义和实例状态。定义可按游戏构建号和 DLC 配置缓存；解锁与库存保持动态。实例配置按设备类型暴露明确的字段与允许范围，避免任意反射属性写入。
3. 批量读取优先提供领域方法，例如 `world.snapshot`、`world.inspect_many`、`world.search`。在一次主线程调度中采集相容字段，返回采样周期和 world_id、请求范围、分块/截断信息。大规模网格数据加预算和分页，避免主线程长时间阻塞。
4. 资源量和流速保留单位，区分总库存、可达库存、正在运输、预留消耗及生产/消费的时间区间。不能从缺失库存推断为零。环境查询使用质量和元素等精确信息，需要扩大范围时由服务端聚合。
5. 管线把网络拓扑、每格状态和端点拆成单独的图层/查询。布局路径需要调用游戏自己的连接验证和建造入口，方向和桥接层要单独表示。避免直接改网络物理数据。
6. 多步动作先有独立预检，正式执行返回每步结果，记录 idempotency key 和动作回执可作为后续协议扩展。预检和真实执行跨帧时必须再次验证位置；发生超时或断线时，客户端能够通过动作回执查询最终状态。
7. 游戏事件可逐步增加研究完成、星体切换、关键设备状态、资源变化阈值及待办状态；持续变动的数值以合并/限频的方式推送。引入序列号、当前存档会话 ID 与变化游标，使观察缓存可准确失效。断线期间的事件重放需要服务端保留有界日志。
8. 存档操作使用游戏提供的存储目录和列表 ID，范围限于选中的殖民地；加载前告知当前存档状态并接收完成回执。画面定位和截图可作为补充，不能代替精确格子查询。
9. 复制人控制保持游戏节奏：将候选真实差事及失败原因暴露给 AI，外部异步提交选择意图，由主线程在下一轮候选集里重新验证，适时恢复正常调度。Harmony 选择钩子不能等待网络或模型响应。训练/调试动作（直接赋值属性、瞬间完成、瞬移）与普通玩家模式分开设计。

## 4. 新接口落地和验收顺序

- 先完善 P0 信息读取：星体、资源、建筑实例和研究。它们能直接解释殖民地现状并解除现有规划盲区。
- 再做 P0 管理动作与同帧批量观察，随后 P1 管线/电路、房间、清扫、日程与打印舱，最后增加高级自动化、太空与复制人控制。
- 每个新桥接方法先确定字段、单位、错误码、权限范围及生命周期，再更新正式协议。用真实签名确认调用；非公开成员缓存反射或采用 Harmony 生命周期补丁。模拟服务需按同样的数据结构和错误优先级实现。
- 现有模拟测试覆盖网络、错误码、事件和 MCP 工作流；真实游戏的 API 语义仍需要逐项验收。建议用暂停存档检查查询一致性，另用短时运行观察差事进度及生命周期，测试保存/重载、切星体及不同 DLC。
- 性能用 bridge.stats 区分主线程处理时间和客户端总时延；另外记录读取次数、结果字节数、重复请求比例、主线程帧耗时以及长尾。只有真机测过才给出游戏影响的数据。

## 5. 待补签名

`tools/dump_game_api_types.list` 已加入下一批需要导出的真实类型名，均经 .gameref/api/types.txt 或已有签名中的引用确认。
重点是研究点库存及科技表集合、复制人工作优先级/技能判据、设备运行状态、生产配方和存储过滤、管线介质和网络、电路、报表、日程块、病菌/辐射/光照格子索引器、存档列表结构以及火箭。
在签名未导出并验证前，候选功能不加入 hello.capabilities 或 MCP 工具。


## 6. 当前协议需要评审的点

- `bridge.stats` 的已有实现只统计成功的处理器，正式契约表述可进一步明确是否也统计合法请求的错误返回、超时和重置调用。
- v0 没有存档会话 ID、世界切换事件、同帧观测标记或请求幂等键。客户端可以检查载入/卸载及连接事件，并比较读取前后的星体；两个检查之间发生切换再切回仍无法确证。
- `orders.list` 只能通过 limit 取有上限的前缀，完整 counts 可以取得，但不能按稳定游标遍历全部待办或请求某区域的待办。
- `orders.build` 的预检只保证游戏当前判定可放；协议需要进一步明确批次之间的材料预留、替换建筑与多层重叠、设备端口、跨星体约束。
- 持久复制人编号、进度单位、调用游戏工具的调试模式分支、建筑旋转语义需在 Windows 真机复测；当前不扩大这类假设。

本轮未对现行协议文件作定义修改。待正式契约确认后再实现新增游戏端方法。

## 7. 优先接口的请求与返回草案

以下为原始方案的请求/返回草案。已经实现的 M2 方法以正式协议 4.15–4.22 的最终命名、字段及错误码为准。

| 候选方法 | 请求示例（省略 JSON-RPC 外层） | 核心返回 |
|---|---|---|
| world.list | `{}` | active_world_id、已发现世界的 id/name/rect/is_module_interior |
| world.select | `{"world_id":1}` | 实际 active_world_id；只能选择当前已发现、可进入的世界 |
| world.snapshot | `{"world_id":0,"rect":{"x":22,"y":16,"w":21,"h":17},"overlays":["base","oxygen"],"orders_limit":20}` | 同一采样时点的摘要、多个地图、待办、采样时间与截断信息 |
| world.inspect_many | `{"cells":[[29,22],[30,22]],"fields":["element","mass","temperature","orders"]}` | 按输入去重顺序返回；未知格只有坐标与 explored |
| resources.list | `{"world_id":0,"tags":["SandStone"],"limit":100}` | tag/name、total_kg、accessible_kg、是否已发现、库存刷新时间 |
| buildings.list | `{"world_id":0,"rect":{"x":22,"y":16,"w":21,"h":17},"id_filter":"Outhouse"}` | 已完成实例的标识、建筑定义 ID、占地、状态、配置能力，分页 |
| buildings.inspect | `{"instance_id":123}` | 建筑运行情况、存储、连接端口、可配置属性、相关待办 |
| research.list | `{"only_available":true}` | 科技 ID/名称、前置依赖、进度、研究点需求、解锁内容、队列 |
| research.select | `{"tech_id":"...","clear_queue":false}` | 游戏接受后的实际研究目标与队列；已完成、未知或不可用科技明确报告 |
| duplicants.inspect | `{"id":1001}` | 属性、特性、技能、工作组优先级、当前差事与目标、状态、所属星体 |
| duplicants.set_work_priority | `{"id":1001,"chore_group_id":"...","priority":4}` | 个人优先级（游戏签名规定 0–5），返回修改后的值 |
| orders.receipt | `{"action_id":"..."}` | 请求是否排队、执行中、完成、被取消或已过期；执行结果与存档会话 ID |

设计要求：

- `world.snapshot` 和 `world.inspect_many` 优先复用既有 GameApi 读取方法与一次请求内的对象分类缓存。字段按需读取，避免每批读取无关对象。单次请求面积限制和最大响应字节数由正式协议定义。
- `resources.list` 的库存量明确世界边界与可达口径，对未发现资源和统计尚未就绪分别表示。资源名称复用纯文本清理，tag 不改写。
- 建筑实例的能力从可用游戏组件归纳，写操作通过对应设备服务处理。设备关闭、配方队列、过滤项等是不同动作，需要明确配置模式和返回结构。可执行操作的枚举可以让 AI 自动选择工具。
- `research.select` 由游戏判定依赖与可用性，需要明确 clear_queue 对已有研究的影响。不能直接增加研究点代替正常差事。
- `duplicants.set_work_priority` 使用游戏自己的工作组优先级范围；它与建造/挖掘指令的 1–9 主优先级是不同量。技能学习也遵从游戏的技能点与前置条件。
- action_id 如果加入协议，应在请求发出前生成，由服务端在有限时间内保留每次动作的结果，重连仍可查询。同一个 ID 与不同参数的请求需要明确报错。这是解决已执行但响应遗失问题的协议能力。

上述草案建议先确认接口范围、持久 ID 规则、错误优先级和数据模型，再按领域分批进入正式协议。
