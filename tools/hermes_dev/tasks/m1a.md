你是 ai_oni 项目的实现者。先完整读当前目录的 `AGENTS.md`（包括末尾"本开发环境的差异"一节）和 `docs/PROTOCOL.md`，它们是硬约束。再读 `mod/README.md`，并浏览 `mod/src/`、`agent/oni_ai/`、`agent/tests/` 了解现有实现的结构和风格。

## 现状

M0 已完成并在真实游戏上验证：握手、摘要、时间控制、地图、单格检查、事件、诊断和通知警报。三端（游戏内 C# mod、Python 模拟服务、Python 客户端与 MCP 服务）都按 `docs/PROTOCOL.md` 的 4.1 到 4.6 实现，91 个测试通过，C# 上一次编译 0 警告 0 错误。

协议刚加入 M1（4.7 到 4.14）。本次任务是 **M1 的第一阶段**，只做下面列的部分；建造、拆除、建筑数据库留到第二阶段，不要提前做。

## 本阶段范围

协议章节：4.7 `bridge.stats`、4.8 通用约定、4.9 `orders.dig`、4.10 `orders.cancel`、4.11 `orders.set_priority`、4.14 `orders.list`，以及：

- `duplicants[].id` 改为持久编号（协议 4.2）。`world.inspect` 的 `duplicants` 用同一种编号。
- `world.view_area` 的 `base` 图层新增字符 `x`（已标记挖掘），注意它在优先级表里的位置。
- `world.inspect` 新增 `orders`。
- 事件 `event.orders_drained`。
- `bridge.hello` 的 `capabilities` 和 `events` 如实更新。

本阶段里 `orders.cancel`、`orders.set_priority`、`orders.list`、`inspect.orders` 只需要处理挖掘指令；但参数校验要按协议完整实现（例如 `types` 里出现 `build`、`deconstruct` 是合法的，只是目前数量恒为 0），数据结构要为第二阶段加入建造和拆除留好位置。

## 三端都要做

### 一、C# mod

1. `bridge.stats`：在主线程调度处统一计时，不要在每个处理器里各写一遍。计时代码不得引用游戏类型。
2. 持久编号：我查过 `KPrefabID.txt` 有 `public System.Int32 InstanceID`，你核实它是不是存读档前后不变的那个编号（看 `KPrefabID.txt` 里相关成员和序列化标记，以及 `MinionIdentity.txt`），不确定就标 `// RUNTIME:`。
3. 挖掘：我查到的线索，全部自己对照签名核实后再用：
   - `DigTool.txt`：`public static UnityEngine.GameObject PlaceDig(System.Int32 cell, System.Int32 animationDelay = 0)`。
   - `Diggable.txt`：`public static Diggable GetDiggable(System.Int32 cell)`、`public System.Boolean Reachable { get; }`、`GetPercentComplete()`。
   - `ObjectLayer.txt`：`DigPlacer = 7`。
   - `Prioritizable.txt`：`SetMasterPriority(PrioritySetting)`、`GetMasterPriority()`；`PrioritySetting.txt` 的构造函数；`PriorityScreen+PriorityClass.txt` 里 `basic = 0`。
   - 取消：看 `CancelTool.txt` 以及你需要补充导出的类型（例如事件哈希的枚举），弄清游戏自己的取消工具是怎么取消一个挖掘标记的，照那个机制做，不要直接销毁对象。
   - 状态文字：`KSelectable.txt` 的 `GetStatusItemGroup()`，`StatusItemGroup.txt`、`StatusItemGroup+Entry.txt` 已导出。取每个状态项给人看的名称，过纯文本处理。
   - "挖不动"的判定：从 `Element.txt`、`Grid.txt`、`DigTool.txt` 里找游戏自己的判定依据；人造砖块那种情况按协议报 `is_building`。
   - 枚举当前星体的全部挖掘指令：从 `Components.txt` 等找现成的集合；没有的话说明你选的办法和它的开销。`orders.list` 和每秒一次的待办计数都不得每次扫描整个星体的格子。
4. 调试模式的影响：用户的存档开着调试模式和别的 mod。如果游戏的挖掘工具在调试的"立即建造"模式下会直接把格子挖掉，而你调用的入口不会（或者相反），在代码注释和汇报里写明你调用的入口在这种模式下的行为，标 `// RUNTIME:`。
5. 所有游戏访问仍然只放在 `mod/src/GameApi/`。给人读的字符串统一走现有的纯文本处理。
6. 每写完一批就跑 `tools/win_build.sh`，直到 0 个错误。

### 二、Python 模拟服务（`agent/oni_ai/mock_game.py` 等）

严格按协议实现上面全部内容，行为要和真实 mod 一致，包括跳过原因、计数口径、排序、错误码和优先级顺序。模拟逻辑：

- 挖掘指令随游戏时间被完成：每个复制人每 2 游戏秒完成一个可达的挖掘指令，优先级高的先做；完成后该格变成可呼吸气体并标为已探索，相邻的未探索格子被揭开。
- 可达性用一个简单且确定的规则（例如与某个非固体已探索格相邻即可达），并提供让测试把某些格子强制设为不可达的开关，用来测 `reachable: false` 和 `status`。
- 待办清空时发 `event.orders_drained`，基线规则按协议。
- 世界里放一格挖不动的东西和已有的人造砖块，用来测 `not_diggable` 和 `is_building`。

### 三、Python 客户端和 MCP 服务

- 客户端加带类型的便捷方法。客户端不得清洗或改写服务端返回的内容。
- MCP 工具：`dig`、`cancel_orders`、`set_priority`、`list_orders`、`stats`。工具描述写给大模型看，说清坐标约定、`area` 的两种写法、返回结果怎么读。`list_orders` 的返回要适合模型阅读（可以整理成紧凑文本，但不能丢信息）。
- 新增 MCP 工具 `wait`，这是智能体"下完指令等结果"用的，逻辑在客户端：
  - 参数：`game_seconds`（最多等这么多游戏秒，默认 60）、`until_orders_done`（待办清空就返回，默认 `false`）、`stop_on_alert`（出现新的 `warning` 或 `critical` 警报就返回，默认 `true`）、`real_timeout_seconds`（真实时间上限，默认 120，最大 300）。
  - 游戏处于暂停时立即返回并说明"游戏已暂停，时间不会前进"，不要自作主张恢复游戏。
  - 返回：结束原因（`time`、`orders_done`、`alert`、`paused`、`timeout`、`disconnected` 之一）、经过的游戏秒数、期间收到的事件、结束时的待办计数。
  - 基于已有的事件缓冲和轮询实现，轮询间隔不低于 1 秒。等待期间收到的不相关事件不能丢，留在缓冲里给 `wait_for_event`。

### 四、测试

每个新方法的正常路径、每种跳过原因、每个错误码和优先级顺序、`area` 两种写法及重复格子、4096 上限、`x` 字符的优先级、`inspect.orders`、持久编号在模拟器"重新载入"前后不变、`orders_drained` 的触发和基线、`bridge.stats` 的计数和清零、`wait` 的每种结束原因、MCP 端到端。原有测试必须继续通过。

## 完成标准

- `tools/win_build.sh` 的最后输出：0 个错误。
- `agent/.venv/bin/python -m pytest agent/tests -q` 全部通过。
- `mod/README.md` 的运行时待验证清单加上本阶段新增的条目（每条写明假设、涉及的协议字段、在游戏里怎么确认）。根 `README.md` 的功能说明同步。

## 最终汇报

1. 改了和新增了哪些文件。
2. 编译和测试的最后输出，原样贴出。
3. 每个新增游戏调用依据的签名文件（按文件分组，简洁）；你补充导出了哪些类型。
4. 保留或新增了哪些非公开访问（反射、Harmony），原因。
5. 你认为运行时最可能出问题的地方。
6. 协议里你认为含糊或不合理的地方（不要自己改协议）。
7. 没做完或没验证的东西。
