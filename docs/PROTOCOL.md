# 桥接协议（v0）

游戏内 mod（服务端）与外部智能体进程（客户端）之间的唯一契约。
`mod/`、`agent/` 以及模拟游戏服务都必须按本文件实现；要改行为先改本文件。

## 1. 传输

- TCP，默认监听 `127.0.0.1:8765`，只绑定回环地址。
- 每条消息是一行 UTF-8 JSON，以 `\n` 结尾（NDJSON），消息体内不得出现换行。
- 消息格式为 JSON-RPC 2.0。
  - 客户端 → 服务端：请求（带 `id`）。
  - 服务端 → 客户端：响应（同 `id`），以及事件通知（无 `id`，`method` 以 `event.` 开头）。
- 允许多个客户端同时连接；事件只发给订阅了的连接。
- 单行上限 1 MiB。请求超出时服务端回 `-32600` 并断开；正常响应超出时回 `-32002` 并保留连接（缩小分页 limit、区域或字段范围后重试）。事件若异常超长则断开连接。

## 2. 约定

- **坐标**：格子坐标 `(x, y)`，原点在世界左下角，`x` 向右、`y` 向上，与游戏 `Grid.XYToCell` 一致。
- **矩形**：`{x, y, w, h}`，`(x, y)` 是左下角。
- **时间**：`cycle` 从 1 开始；`time_in_cycle` 是当前周期已过去的游戏秒数，范围 `[0, 600)`。
- **温度**：摄氏度；**质量**：千克。
- **命名**：方法 `域.动作`，字段 `snake_case`。
- 所有读取游戏状态和修改游戏的操作都必须在游戏主线程执行（mod 内部通过主线程队列调度）。

## 3. 错误码

| 码 | 含义 |
|---|---|
| -32700 | JSON 解析失败 |
| -32600 | 非法请求 |
| -32601 | 方法不存在 |
| -32602 | 参数非法（`data.field` 指出字段） |
| -32603 | 内部错误（`message` 带异常类型和信息；连接保持不断） |
| -32000 | 当前没有载入存档（在主菜单） |
| -32001 | 坐标或区域越界 |
| -32002 | 请求的区域或响应过大 |
| -32003 | 主线程执行超时（5 秒） |
| -32004 | 未知的建筑 ID（`data.building` 给出传入的 ID） |
| -32005 | 暂不支持的建筑类型（电线、管道、自动化线等管线类，见 4.13） |
| -32006 | 建筑尚未解锁（未研究，或当前 DLC 组合下不可用） |
| -32007 | 指定星体、实例或其他 ID 不存在或不可见（data.field 和 data.value） |
| -32008 | 当前游戏状态不允许操作（data.reason 为原因标识） |

一个请求同时命中多种错误时，按这个顺序只报第一个：
`-32601` → `-32000` → `-32602` → `-32002` → `-32001` → `-32004` → `-32005` → `-32006` → `-32007` → `-32008`。
`bridge.hello`、`bridge.stats` 和 `events.subscribe` 不需要载入存档，不会返回 `-32000`。

处理请求时出现任何未预期的异常（例如游戏更新后某个内部成员找不到了），
服务端必须回 `-32603` 并保持连接，不得静默断开。

## 4. 方法

### 4.1 `bridge.hello`

握手，客户端连接后第一条请求。

- 参数：`{ "client": string, "protocol": 0 }`
- 结果：

```json
{
  "protocol": 0,
  "server": "oni-ai-bridge",
  "server_version": "0.4.0",
  "game_build": 652372,
  "in_game": true,
  "capabilities": ["game.get_summary", "time.pause", "..."],
  "events": ["event.cycle_started", "event.pause_changed", "..."]
}
```

- `capabilities` 列出本服务端实现的全部方法名。
- `events` 列出本服务端**实际会发出**的事件名；还没接入的事件不得列入。
- 协议号不一致时回 `-32600`。

### 4.2 `game.get_summary`

殖民地摘要，每次决策都会带上，必须精简（目标 1000 token 以内）。

- 参数：`{}`
- 结果：

```json
{
  "colony_name": "测试殖民地",
  "cycle": 12,
  "time_in_cycle": 231.5,
  "paused": false,
  "speed": 1,
  "world": { "width": 256, "height": 384 },
  "active_world": { "id": 0, "x": 0, "y": 0, "w": 256, "h": 384 },
  "printing_pod": { "x": 128, "y": 190 },
  "duplicants": [
    {
      "id": 1001,
      "name": "Meep",
      "x": 130, "y": 190,
      "current_chore": "Dig",
      "stress": 12.0,
      "calories": 3200.0,
      "breath": 100.0,
      "health": 100.0,
      "flags": ["idle"]
    }
  ],
  "resources": { "calories_kcal": 16000.0, "oxygen_breathable_pct": 78.0 },
  "alerts": [
    { "source": "diagnostic", "severity": "warning", "kind": "BreathabilityDiagnostic", "text": "氧气不足", "count": 1 }
  ],
  "research": { "active": "FarmingTech", "progress_pct": 40.0 }
}
```

- `world`：整个坐标空间的尺寸。带"眼冒金星"DLC 的存档里，所有星体共用一张大网格，
  所以它可能远大于单个星体（例如 736×304）。
- `active_world`：玩家当前查看的星体，`id` 是游戏内的世界编号，`{x, y, w, h}` 是它在坐标空间里的矩形。
  没有 DLC 时它等于整个 `world`。智能体看地图应先以它为范围。
- `printing_pod`：`active_world` 里的打印舱位置；该星体没有打印舱时为 `null`。
- `alerts`：当前需要注意的事项，有两个来源，用 `source` 区分。每条都有 `source`、`severity`、`kind`、`text`、`count`。
  - `source: "diagnostic"`：`active_world` 的殖民地诊断里不正常的条目（游戏界面右侧的诊断面板）。
    - `kind`：诊断的标识符，例如 `BreathabilityDiagnostic`、`FoodDiagnostic`，是稳定的英文 ID。
    - `severity`：由游戏的诊断评级映射而来：
      `DuplicantThreatening`、`Bad` → `critical`；`Warning` → `warning`；`Concern`、`Suggestion` → `info`；
      其余评级（正常、良好、教程、未设置）不算警报，不出现在列表里。
    - `text`：诊断给出的说明文字。`count` 恒为 1。
  - `source: "notification"`：游戏界面左上角的通知（例如"未建造氧气生产设备"、某个复制人窒息）。
    - `kind`：`Notification:` 加通知类型名，例如 `Notification:Bad`。通知没有稳定的 ID。
    - `severity`：`DuplicantThreatening` → `critical`；`Bad` → `warning`；`BadMinor`、`Tutorial` → `info`；
      其余类型（好消息、中性、消息、事件、自定义）不算警报。
    - `text`：通知的标题。类型和标题都相同的通知合并成一条，`count` 是合并的数量。
    - 通知不分星体，全部上报。
  - 排序：先 `critical` 再 `warning` 再 `info`；同级内诊断在前。
- **纯文本**：协议里所有给人读的字符串（名称、说明文字）都必须是干净的一行文字：
  - 去掉游戏的富文本标记（`<link=...>`、`<color=...>`、`<b>` 等），只留文字。
  - 去掉首尾空白，以及游戏界面排版用的行首项目符号（`•`、`-`、`*` 及其后的空白）。
  - 多行合并成一行，行与行之间用 `；` 连接；连续空白压成一个空格。
  - 这是服务端的责任。客户端不得替服务端清洗，否则会掩盖服务端的问题。
- **摘要必须便宜**：`game.get_summary` 每次决策都会调用，服务端不得在每次请求里做全图扫描之类的重活。
  `resources.oxygen_breathable_pct` 允许是最多 5 秒前的缓存值。
- `speed`：`1 | 2 | 3`，对应游戏界面上的三档速度按钮，不规定实际倍率。
- `duplicants[].id`：复制人的持久编号，同一个复制人在存读档前后不变（不是运行时的对象编号）。
  协议里所有引用复制人的地方都用它。
- `duplicants[].calories`：千卡（游戏内部以卡为单位，mod 负责换算）。
- `duplicants[].stress`、`breath`、`health`：百分比，范围 `[0, 100]`。
- `duplicants[].current_chore`：差事类型的标识符；没有差事时为 `null`。
- `duplicants[].flags`：下面这些的子集，按协议里的数值判定：
  - `idle`：`current_chore` 为 `null` 或是空闲差事。
  - `suffocating`：`breath < 50`。
  - `starving`：`calories < 1000`。
  - `stressed`：`stress >= 60`。
  - `incapacitated`：`health <= 0`。
- `resources.calories_kcal`：殖民地全部可食用食物的总热量，千卡。
- `resources.oxygen_breathable_pct`：在 `active_world` 范围内全部**已探索且非固体**的格子里，
  可呼吸格子（定义见 4.4）所占的百分比。这是个粗指标，只用来看趋势。
- `alerts[].severity`：`info | warning | critical`。
- `research.active` 可为 `null`；`printing_pod` 可为 `null`。

### 4.3 `time.pause` / `time.resume` / `time.set_speed`

- `time.pause` 参数 `{}`；`time.resume` 参数 `{}`；`time.set_speed` 参数 `{ "speed": 1 | 2 | 3 }`。
- 结果统一为 `{ "paused": bool, "speed": 1 | 2 | 3 }`（操作后的状态）。
- `time.set_speed` 不改变暂停状态。

### 4.4 `world.view_area`

返回一块区域的字符网格，供大模型做空间理解。

- 参数：`{ "x": int, "y": int, "w": int, "h": int, "overlay": "base" | "oxygen" | "temperature" | "disease" | "radiation" }`，`overlay` 默认 `base`。
- 限制：`w * h <= 4096`，否则 `-32002`；区域必须完全在世界内，否则 `-32001`。
- 结果：

```json
{
  "x": 120, "y": 180, "w": 16, "h": 8,
  "overlay": "base",
  "rows": ["################", "#......P.......#"],
  "legend": { "#": "固体（未细分）", ".": "可呼吸气体", "P": "打印舱" }
}
```

- `rows[0]` 是**最上面**一行（`y = y + h - 1`），每行长度为 `w`，行内从左到右 `x` 递增。
- `legend` 只包含本次结果里实际出现的字符。
- `base` 图层的字符（优先级从高到低，一个格子只取第一个命中的）：

| 字符 | 含义 |
|---|---|
| `?` | 未探索 |
| `@` | 复制人 |
| `P` | 打印舱（它占的每一格，不只是锚点格） |
| `B` | 其他建筑（只看建筑主层） |
| `=` | 人造砖块 |
| `H` | 梯子 |
| `+` | 待建造（已下建造指令、尚未建成的建筑、砖块或梯子所占的格子） |
| `x` | 已标记挖掘（有挖掘指令的格子） |
| `#` | 天然固体 |
| `~` | 液体 |
| `.` | 可呼吸格子 |
| `,` | 不可呼吸的气体格子 |
| ` `（空格） | 真空 |

- **`base` 图层只画结构**：建筑主层、砖块、梯子。电线、管道、自动化线、背景墙、运输轨道这些与结构重叠的东西
  不在 `base` 里画（否则一条电线会把整个房间涂成 `B`），以后由专门的图层提供。
  `world.inspect` 不受此限制，仍然列出该格所有层上的建筑。
- **未探索**：指被战争迷雾盖住、玩家在游戏画面上看不到的格子。玩家看得到的格子都算已探索，
  包括从未有复制人到过、但已被揭开的区域（例如开局时打印舱周围的一大片）。
- **可呼吸格子**：元素是氧气或污染氧，且质量 ≥ 0.05 kg（游戏里复制人无法呼吸的阈值）。
  质量不足的氧气格子按 `,` 处理。
- `oxygen` 图层：未探索 `?`，固体 `#`，其余取 `floor(可呼吸气体质量 / 0.2)` 并截断到 `0`–`9`
  （非可呼吸元素按质量 0 算）。
- `temperature` 图层：未探索 `?`，真空空格，其余取 `floor((温度 + 20) × 9 / 120)` 并截断到 `0`–`9`
  （`0` 表示低于 -6.7 °C，`9` 表示 ≥ 100 °C）。
- `disease` 图层：未探索 `?`，无病菌（`disease_count <= 0`）为 `.`，有病菌取 `floor(log10(disease_count)) + 1` 并截断到 `1`–`9`（`1` 表示 1–9，`2` 表示 10–99，`6` 表示 100k–999k，`9` 表示 ≥ 100M）。
- `radiation` 图层：未探索 `?`，辐射低于 1 rad/cycle 为 `.`，其余取 `floor(radiation_rads / 50) + 1` 并截断到 `1`–`9`（`1` 表示 1–49，`9` 表示 ≥ 400 rad/cycle）。

### 4.5 `world.inspect`

查看单个格子的详细信息。

- 参数：`{ "x": int, "y": int }`
- 结果：

```json
{
  "x": 128, "y": 190,
  "explored": true,
  "element": "Oxygen",
  "state": "gas",
  "mass_kg": 1.82,
  "temperature_c": 24.5,
  "disease_id": null,
  "disease_count": 0,
  "radiation_rads": 0.0,
  "buildings": [ { "id": "Headquarters", "name": "打印舱" } ],
  "duplicants": [ 1001 ],
  "orders": [ { "type": "dig", "priority": 5 } ]
}
```

- `state`：`solid | liquid | gas | vacuum`。
- `buildings` 只列已建成的建筑。
- `orders`：这一格上的待办指令，没有时为空数组。每条有 `type`（`dig | build | deconstruct`）和 `priority`；
  `build` 和 `deconstruct` 另有 `building`（建筑 ID）。
- `disease_id`：该格病菌的稳定 ID（来自 `Db.Diseases`，无病菌时为 `null`）；`disease_count` 为病菌数量（非负整数）；`radiation_rads` 为辐射强度（rad/cycle）。
- 未探索的格子只返回 `x`、`y`、`explored: false`。

### 4.6 `events.subscribe`

- 参数：`{ "events": [string] }`，取值为下面事件名的子集，或 `["*"]` 表示全部。重复调用以最后一次为准。
- 结果：`{ "subscribed": [string] }`（展开后的事件名列表）。
- 订阅本协议定义了、但该服务端尚未实现的事件不报错（只是永远收不到）；
  服务端实际会发哪些事件看 `bridge.hello` 的 `events`。协议里没有的事件名回 `-32602`。

### 4.7 `bridge.stats`

服务端在游戏主线程上处理各方法的耗时统计。客户端测到的耗时包含网络往返和等待下一帧的时间，判断服务端性能以这里为准。

- 参数：`{ "reset": bool }`，默认 `false`；为 `true` 时返回当前统计后清零。
- 结果：

```json
{
  "uptime_s": 1234.5,
  "methods": {
    "game.get_summary": { "count": 120, "avg_ms": 1.8, "max_ms": 9.4, "last_ms": 1.2 }
  }
}
```

- 只统计主线程上执行处理器的时间，不含排队、序列化和网络。
- `methods` 只包含至少被调用过一次的方法。

### 4.8 指令的通用约定

4.9 到 4.13 的方法会改变游戏：它们下的是玩家指令，由复制人去执行，方法本身立即返回。

- **区域参数 `area`**：两种写法二选一。
  - `{ "rect": { "x": int, "y": int, "w": int, "h": int } }`
  - `{ "cells": [[x, y], ...] }`（重复的格子按一个算）
  - 格子总数不超过 4096，否则 `-32002`；任何一个格子在 `world` 之外则 `-32001`。
- **优先级 `priority`**：整数 1 到 9，对应游戏里的优先级数字，默认 5。
- **批量结果**：对区域下指令的方法返回

```json
{
  "affected": 37,
  "skipped_total": 3,
  "reasons": { "unexplored": 2, "not_diggable": 1 },
  "skipped": [ { "x": 70, "y": 120, "reason": "unexplored" } ]
}
```

  - `affected`：实际受影响的数量（格子数或建筑数，各方法里说明）。
  - `reasons`：每种跳过原因的数量；`skipped` 最多列 50 条，`skipped_total` 是总数。
  - 一部分格子被跳过不算错误。整个请求不合法才回错误码。
- 指令是否真的被执行取决于游戏（够不够得着、材料够不够）。用 `orders.list` 看进展和卡住的原因。

### 4.9 `orders.dig`

标记挖掘。

- 参数：`{ "area": ..., "priority": int }`
- 结果：批量结果，`affected` 是新标记的格子数。
- 跳过原因：
  - `unexplored`：未探索的格子不能下指令。
  - `not_diggable`：不是固体，或者是挖不动的东西（例如中子物质）。
  - `is_building`：这一格是人造砖块之类的建筑，要用 `orders.deconstruct`。
  - `already_marked`：已经有挖掘指令。

### 4.10 `orders.cancel`

取消区域里的待办指令（挖掘、待建造、待拆除）。

- 参数：`{ "area": ..., "types": ["dig", "build", "deconstruct"] }`，`types` 省略时三种都取消。
- 结果：`{ "cancelled": { "dig": int, "build": int, "deconstruct": int } }`。
  建造和拆除按建筑计数（一个多格建筑算一个），挖掘按格子计数。
- 区域里没有可取消的东西不算错误，各项为 0。

### 4.11 `orders.set_priority`

修改区域里待办指令的优先级。

- 参数：`{ "area": ..., "priority": int }`
- 结果：`{ "affected": int }`，按指令计数（多格建筑算一个）。
- 只改待办指令（挖掘、待建造、待拆除）的优先级，不改已建成建筑的日常差事优先级。

### 4.12 `orders.deconstruct`

标记拆除已建成的建筑。

- 参数：`{ "area": ..., "include_utilities": bool }`，`include_utilities` 默认 `false`。
  为 `false` 时只拆 `base` 图层里画的那些结构（建筑主层、砖块、梯子）；
  为 `true` 时连同电线、管道、自动化线、背景墙、运输轨道一起拆。
- 结果：批量结果，`affected` 是新标记的建筑数（多格建筑算一个）。
- 跳过原因（按格子报告，只报没有任何建筑被标记的格子）：
  - `unexplored`
  - `no_building`：这一格没有符合条件的已建成建筑。
  - `not_deconstructable`：这一格的建筑不允许拆（例如打印舱、地图自带的不可拆遗迹）。
  - `already_marked`

### 4.13 建筑数据库和 `orders.build`

#### `db.list_buildings`

- 参数：`{ "only_available": bool, "query": string }`。`only_available` 默认 `true`，只列当前已解锁、能在建造菜单里看到的建筑；
  `query` 可省略，给出时按 ID 或名称做不区分大小写的子串匹配。
- 结果：`{ "buildings": [ { "id": "Outhouse", "name": "户外厕所", "w": 2, "h": 3, "available": true } ] }`，按 `id` 排序。

#### `db.get_building`

- 参数：`{ "id": string }`。未知 ID 回 `-32004`。
- 结果：

```json
{
  "id": "Outhouse",
  "name": "户外厕所",
  "description": "……",
  "w": 2, "h": 3,
  "available": true,
  "placement": "OnFloor",
  "rotations": "Unrotatable",
  "is_utility": false,
  "materials": [
    {
      "mass_kg": 200.0,
      "options": [ { "id": "SandStone", "name": "砂岩", "available_kg": 5230.0 } ]
    }
  ],
  "power_w": { "consumes": 0.0, "generates": 0.0 }
}
```

- `description`：纯文本，超过 300 个字符时截断并以 `…` 结尾。
- `placement`：游戏的放置规则名（例如 `OnFloor`、`Anywhere`、`OnCeiling`、`Tile`），原样给出。
- `rotations`：游戏的允许旋转规则名（例如 `Unrotatable`、`R90`、`R360`、`FlipH`、`FlipV`），原样给出。
- `is_utility`：管线类建筑为 `true`，`orders.build` 暂不支持它们（`-32005`）。
- `materials`：每种所需材料一项，顺序与游戏一致。`options` 是玩家已发现的、可用于这一项的材料，
  `available_kg` 是 `active_world` 里的现有量，按现有量从多到少排序。

#### `orders.build`

下建造指令。两种用法：

1. 放一个建筑：`{ "building": "Outhouse", "x": 80, "y": 122, "orientation": "Neutral", "materials": ["SandStone"], "priority": 5, "dry_run": false }`
2. 批量铺 1×1 的建筑（砖块、梯子）：`{ "building": "Tile", "area": ..., "materials": [...], "priority": 5, "dry_run": false }`

- `x`、`y`：建筑**占地矩形的左下角**（旋转之后的占地）。不是游戏内部的锚点格，换算由服务端负责。
- `area` 只能用于占地 1×1 的建筑；用在更大的建筑上回 `-32602`（`data.field` 为 `area`）。`x`/`y` 与 `area` 必须且只能给一种。
- `orientation`：`Neutral | R90 | R180 | R270 | FlipH | FlipV`，默认 `Neutral`。该建筑不允许的朝向回 `-32602`。
- `materials`：每种所需材料选一个材料 ID，顺序与 `db.get_building` 的 `materials` 一致。
  省略时每项自动选 `active_world` 里现有量最多的可用材料。不合法的材料 ID 回 `-32602`。
  材料不够不拦截（和游戏一样，指令会等材料）。
- `dry_run` 为 `true` 时只检查不下指令，结果格式相同。
- 整个请求级别的错误：未知建筑 `-32004`；管线类 `-32005`；未解锁 `-32006`。
- 结果：

```json
{
  "placed": 1,
  "dry_run": false,
  "materials": ["SandStone"],
  "footprint": { "x": 80, "y": 122, "w": 2, "h": 3 },
  "skipped_total": 0,
  "reasons": {},
  "skipped": []
}
```

  - `placed`：成功下指令的数量（`dry_run` 时是"可以放"的数量）。
  - `materials`：实际采用的材料。
  - `footprint`：只在放单个建筑时给出，是它将占的矩形。
  - 跳过原因：`unexplored`（占地里有未探索的格子）；`invalid_location`（游戏判定此处不能放，
    `skipped` 的该条里附 `detail`，是游戏给出的原因，纯文本）。

#### `orders.preview_many`

在同一次主线程调度内，批量预检同一个建筑在最多 64 个不同候选左下角坐标的可放置性（用于高速选址，消除逐点跨帧往返）。

- 参数：`{ "building": string, "points": [[x, y], ...], "orientation"?: string, "materials"?: [string] }`。`points` 去重后 1..64 个；越界回 `-32001`，超过 64 个回 `-32002`；建筑、朝向与材料校验同 `orders.build`（管线类回 `-32005`，未解锁回 `-32006`）。
- 结果：`{ "building": string, "orientation": string, "materials": [string], "results": [ { "x": int, "y": int, "placed": 0 | 1, "footprint": { "x": int, "y": int, "w": int, "h": int }, "reason"?: "unexplored" | "invalid_location", "detail"?: string } ] }`，顺序与输入去重顺序一致。

### 4.14 `orders.list`

`active_world` 里当前的待办指令，用来看进展和卡在哪。

- 参数：`{ "types": ["dig", "build", "deconstruct"], "limit": int }`，`types` 省略表示全部，`limit` 默认 200、最大 1000。
- 结果：

```json
{
  "counts": { "dig": 12, "build": 1, "deconstruct": 0 },
  "orders": [
    { "type": "build", "building": "Outhouse", "x": 80, "y": 122, "w": 2, "h": 3,
      "priority": 5, "progress_pct": 0.0, "status": ["缺少材料：砂岩 200 千克"] },
    { "type": "dig", "x": 70, "y": 120, "priority": 5, "progress_pct": 40.0, "reachable": false, "status": [] }
  ],
  "truncated": false
}
```

- `counts` 是完整数量，不受 `limit` 和 `types` 影响。
- `orders` 按 `priority` 从高到低排；同优先级内 `build`、`deconstruct`、`dig` 依次排；再按 `y`、`x`。超过 `limit` 时截断并置 `truncated`。
- `x`、`y`（以及 `build`、`deconstruct` 的 `w`、`h`）是占地矩形，约定同 `orders.build`。
- `progress_pct`：0 到 100。
- `reachable`：只有 `dig` 有，表示当前是否有复制人能走到。
- `status`：游戏在这个对象上显示的状态文字（例如够不着、缺材料、等待中），纯文本，没有时为空数组。
  智能体靠它判断指令为什么没动。

### 4.15 M2 管理接口通用约定

现有 M0/M1 方法与字段保持兼容。ID 来自游戏实际数据，名称和说明遵循纯文本约定。新增方法仅在 hello.capabilities 声明后可调用。所有读写均在主线程执行。

- world_id 为整数，省略表示当前星体。其他星体必须已发现；查询不会切换当前星体。
- instance_id 是当前存档内 KPrefabID 编号，加载后重新查询；复制人继续用持久 ID。
- 列表默认 limit=100、最大 500，offset 默认 0、非负。列表结果含 total（筛选后完整数）、offset、truncated、items。默认按 ID 升序；未明确要求分页的列表返回完整数据。
- query 默认空字符串，按 ID 或名称不区分大小写做子串查询。
- 未知或不可见 ID 回 -32007，data={field,value}；设备或状态不支持回 -32008，data={reason}。参数结构、范围、面积和坐标校验先于 ID/状态错误。实例查询不能揭示未探索格中的对象。
- 同一请求只包含一种动作。写入返回游戏读回的实际状态，不直接完成差事、生成资源或增加研究点。null 表示无法取得/不适用。
- 未声明字段忽略。列表排序按 ID 的 ordinal 顺序（整数按数值）；同请求内执行，可能读取游戏已有缓存。

#### 4.16 星体与批量观察

- world.list({}) → {active_world_id, worlds:[{id,name,x,y,w,h,is_module_interior}]}。只列已发现星体及当前星体。
- world.select({world_id}) → {active_world_id}。通过游戏切换当前星体。
- world.snapshot({rect:{x,y,w,h}, overlays:[...], orders_limit:20}) → {summary,maps:[world.view_area结果],orders:orders.list结果}。rect 必填，最大 4096 格，必须在全局网格；overlays 默认 ["base"]，可选不重复的 base/oxygen/temperature/disease/radiation，最多五个，orders_limit 1..1000。所有部分在同一次主线程调度获取，已有诊断/氧气缓存仍生效。
- world.inspect_many({area}) → {cells:[world.inspect结果],count}。area 同 4.8，去重后最多 128 格，按输入去重顺序（矩形按 y/x 递增），全局边界；未探索格不泄露信息。

#### 4.17 库存与建筑实例

- resources.list({world_id?,query?,tags?:[string],limit?,offset?}) → 分页结果并带 world_id、inventory_ready、food_calories_kcal。items 为 {id,name,total_kg,accessible_kg}。只列已发现或已有可达库存的材料；tags 若给出则筛选对应 ID。库存未就绪时两个质量字段为 null。食物热量为目标星体中可食用食物总量。
- buildings.list({world_id?,query?,limit?,offset?}) → 分页结果并带 world_id。只列已建成且至少一格已探索的建筑。每项 {instance_id,id,name,x,y,w,h,priority,status,can_assign,power_consumption_w}；priority 无组件为 null，status 为 UI 状态文字，功耗是定义额定值。
- buildings.inspect({instance_id}) → 同上并带 world_id、storages、assigned_duplicant_id、enabled、waiting_for_disable、operational、recipes、storage_filter、element_filter、plantable、controls。storages 为 [{index,capacity_kg,mass_kg,filter_tags,only_fetch_marked,can_set_only_fetch_marked,items:[{id,mass_kg}]}]，index 为当前建筑内存储组件下标，filter_tags 是组件声明的存储类别，同一存储内按物品 prefab ID 汇总 PrimaryElement 质量；没有组件则空数组。assigned_duplicant_id 未分配或无法与活复制人匹配为 null。enabled 与 waiting_for_disable 来自 BuildingEnabledButton（无此组件为 null）；operational 来自 Operational.IsOperational（无此组件为 null）。recipes 在存在 ComplexFabricator 时为 [{id,name,queue_count,unlocked,time_s,ingredients:[{id,amount}],results:[{id,amount}]}]，queue_count 为 -1 表示无限队列（ComplexFabricator.QUEUE_INFINITE），无此组件为 null。storage_filter 在存在 TreeFilterable 时为 {accepted_tags:[id]}，否则 null。element_filter 在存在 Filterable 时为 {selected_tag:id|null,options:[id]}，否则 null。plantable 在存在 PlantablePlot 时为 {occupant_id:id|null,auto_harvest:bool|null,requested_seed_id:id|null,available_seeds:[{id,name,plant_id,available_units}]}，否则 null。controls 在存在自动化阈值/滑块/容量/阀门/开关组件时为包含对应子项的对象（activation_range、threshold、capacity、valve、switch_on、slider），否则 null。
- buildings.set_priority({instance_id,priority}) → {instance_id,priority}。1..9，设置已建成建筑的日常主优先级；不存在 Prioritizable 回 -32008 reason=no_priority。
- buildings.set_storage_policy({instance_id,storage_index,only_fetch_marked}) → {instance_id,storage_index,only_fetch_marked}。只修改支持此设置的储存组件是否仅收取清扫标记物品；组件下标不存在回 -32007，不支持回 -32008 reason=storage_policy_unavailable。
- buildings.assign({instance_id,duplicant_id:int|null}) → {instance_id,assigned_duplicant_id}。null 解除分配；使用游戏 CanAssignTo 和 Assign/Unassign，设备不可分配或复制人不符合条件回 -32008 reason=cannot_assign。
- buildings.set_enabled({instance_id,enabled:bool}) → {instance_id,enabled,waiting_for_disable}。通过 BuildingEnabledButton 开关设备；无此组件回 -32008 reason=not_toggleable。
- buildings.set_recipe_queue({instance_id,recipe_id,count}) → {instance_id,recipe_id,queue_count}。通过 ComplexFabricator.SetRecipeQueueCount 设置配方队列数；count 为 0..MAX_QUEUE_SIZE 或 -1（无限），非法回 -32602 field=count；无 ComplexFabricator 回 -32008 reason=no_recipes，未知配方回 -32007 field=recipe_id，未解锁回 -32008 reason=recipe_locked。
- buildings.set_storage_filter({instance_id,tags:[id]}) → {instance_id,accepted_tags:[id]}。通过 TreeFilterable.UpdateFilters 设置存储箱等设备的允许物品 Tag 集合；无 TreeFilterable 回 -32008 reason=no_filter。
- buildings.set_element_filter({instance_id,tag:id}) → {instance_id,selected_tag:id}。通过 Filterable.SelectedTag 设置气体/液体/固体过滤器的目标 Tag；无 Filterable 回 -32008 reason=no_filter，tag 不在该过滤器可选集合内回 -32007 field=tag。
- buildings.set_planting({instance_id,seed_id:string|null,auto_harvest?:bool}) → {instance_id,occupant_id,requested_seed_id,auto_harvest}。针对种植箱/农耕砖（PlantablePlot）：seed_id 为种子 prefab ID 时校验与该种植位方向/标签兼容后调用 CreateOrder 下达种植请求（已有不同植物时先 OrderRemoveOccupant）；seed_id 为 null 时取消待种请求或拔除现有植物；若给出 auto_harvest 且当前存在已种植物则同步设置成熟自动收获。无 PlantablePlot 回 -32008 reason=not_plantable，不兼容或未知种子回 -32007 field=seed_id。
- buildings.set_control({instance_id,kind,activate?,deactivate?,threshold?,activate_above?,max_capacity?,flow_kg_s?,on?,value?}) → {instance_id,kind,controls}。通用配置自动化/阈值/容量/阀门/开关/滑块：kind 取 activation_range | threshold | capacity | valve | switch | slider，数值超出组件允许的 [min,max] 回 -32602，建筑缺少对应控制组件回 -32008 reason=control_unavailable。

#### 4.18 研究

- research.list({query?,only_available:false,limit?,offset?}) → 分页结果并带 active、target、queue（科技 ID 数组）。items 为 {id,name,description,completed,available,progress_pct,prerequisites:[id],unlocks:[id],costs:{research_type:points}}。available 表示未完成、未禁用且前置科技完成。
- research.select({tech_id,clear_queue:false}) → {active,target,queue}。选择游戏中的科技，前置科技由游戏排队，clear_queue=true 清除既有队列；已完成/禁用回 -32008 reason=research_unavailable。
- research.cancel({tech_id}) → {active,target,queue}。取消队列中的科技，不在队列则返回现状。

#### 4.19 复制人

- duplicants.list({world_id?,limit?,offset?}) → 分页结果并带 world_id。省略 world_id 时列全殖民地活复制人（world_id=null）；每项为摘要 duplicants 结构加 world_id（未知为 null）。
- duplicants.inspect({duplicant_id,include_internal_attributes?:false}) → 同上并带 model、traits:[{id,name}], attributes:[{id,name,value}], needs:{bladder_pct,stamina_pct,immune_pct,radiation_pct}, body:{temperature_c,disease_idx,disease_count}|null, available_skill_points:int|null, skills:[{id,name,description,tier,prerequisites,mastered,learnable}], work_priorities:[{id,name,priority,disabled}], forbidden_foods:[id]。needs 中不适用为 null；attributes 为游戏当前总属性值（默认过滤 *Min/*Max/*Delta 等内部状态机边界属性，include_internal_attributes=true 返回全部）；技能只列未弃用且 DLC 兼容项。
- duplicants.reachability({duplicant_id,area}) → {duplicant_id,cells:[{x,y,explored,reachable,navigation_cost}],count}。area 最多128格。用该复制人的游戏 Navigator 查询当前能否到达及游戏路径代价（原始游戏代价，非秒）；不可达为 false 且 cost=null，未探索格只返回坐标与 explored=false。没有 Navigator 回 -32008 reason=no_navigator。
- duplicants.set_work_priority({duplicant_id,chore_group_id,priority}) → {duplicant_id,chore_group_id,priority}。个人优先级 0..5；禁用工作组不能设为非零，回 -32008 reason=work_disabled。
- duplicants.learn_skill({duplicant_id,skill_id}) → {duplicant_id,skill_id,mastered,available_skill_points}。必须满足游戏的技能学习判定；不满足回 -32008 reason=skill_unavailable；已经掌握时返回现状。
- duplicants.set_food_permission({duplicant_id,food_id,allowed}) → {duplicant_id,food_id,allowed}。food_id 为真实食物 prefab ID；复制人没有 ConsumableConsumer 时回 -32008 reason=no_food_rules。
- duplicants.move_to({duplicant_id,x,y}) → {duplicant_id,x,y}。下达游戏强制移动指令（MoveToLocationMonitor）；目标格必须已探索且复制人当前可达，否则回 -32008 reason=unreachable（缺少移动状态机回 reason=move_unavailable）。

#### 4.20 房间、电力与管线观测

- rooms.list({world_id?,limit?,offset?}) → 分页结果并带 world_id。items 为 {room_type,name,x,y,w,h,explored_cells,partial,building_ids:[instance_id],environment:{breathable_pct,avg_temperature_c,liquid_cells,gas_mass_kg}}。范围与数量只根据已探索房间格；partial 表示仍有未探索格；只返回可见建筑实例；按 y/x/room_type 排序。environment 只统计可见非固体格，breathable_pct 与 M0 氧气比例规则一致，avg_temperature_c 为格子平均摄氏度；没有非固体格时两个比率/平均值为 null。
- power.list({world_id?,limit?,offset?}) → 分页结果并带 world_id。items 为 {instance_id,id,x,y,wire:null|{network_id,connected,rated_w,connections},generator:null|{circuit_id,rated_w,stored_j,capacity_j}}。只列有 Wire 或 Generator 组件的可见已建成建筑。connections 为四方向位掩码 Left=1、Right=2、Up=4、Down=8。额定功率和储能量不等于实时负载。
- power.circuits({world_id?}) → {world_id, circuits:[{circuit_id,watts_used,watts_needed_when_active,watts_generated,potential_watts_generated,max_safe_w,overloaded,joules_available,battery_min_pct,wire_count,generator_count,consumer_count,battery_count}]}。基于目标星体可见电线/发电机所属的真实 CircuitManager 电路 ID 汇总实时发电、用电、潜在负载、额定安全功率、过载状态与电池储能，按 circuit_id 升序。电路尚未采样时 watts_used 为 null；无电池时 battery_min_pct 为 null。
- utilities.inspect({area}) → {cells:[{x,y,explored,utilities:[{instance_id,id,kind,connected,connections,contents?,signal?}]}],count}。area 最多 128 格。kind=wire/logic/gas/liquid/solid；气液和运输轨道使用游戏网络显示连接位掩码；gas/liquid 带 contents（空管为 null，非空为 {element,mass_kg,temperature_c,disease_id,disease_count}）；solid 带 contents（空轨为 null，非空为 {id,mass_kg,temperature_c}）；logic 带 signal（LogicCircuitNetwork.OutputValue，无网络为 null）；未探索格只返回 x/y/explored=false。

- utilities.build_path({building,cells:[[x,y],...],materials?:[id],priority:5}) → {placed,already_present,materials,skipped_total,reasons,skipped,unexpected:[{x,y}]}。使用游戏路径建造逻辑，支持 1×1 电线、气体管、液体管、自动化线（LogicWire）和运输轨道（SolidConduit）；cells 为 2..128 个不重复的正交相邻格子，顺序有意义，非法路径回 -32602 field=cells。全局越界回 -32001，面积/路径长度过大回 -32002。每格必须位于当前星体且已探索，否则整条路径不提交，回 -32008 reason=path_unavailable。调试立即建造及玩家正在拖动时不可提交。建筑、解锁、材料错误同 4.13；路径先检查结构、长度和坐标，再查询建筑定义和材料合法性。placed 为请求内实际新产生的对应建筑蓝图占格数，already_present 为请求内已存在相同完成建筑或蓝图的格数；其余报告 skipped reason=invalid_location。unexpected 列游戏工具实际新生成但不在请求路径内的对应蓝图格，工具可能按游戏规则重算路径。priority 应赋给所有本次新蓝图；不会改已有建筑。此接口不提供 dry_run 的可放保证。

#### 4.21 清洁与收获

- cleanup.list({world_id?,limit?,offset?}) → 分页结果并带 world_id。items 为 {instance_id,id,name,x,y,kind,marked,priority,available,auto_harvest?}；kind=sweep/harvest，清扫只列可见未入库物品，收获列可见植物（带 auto_harvest 表示成熟自动收获开关）；available 表示当前可标记。按 kind/instance_id 排序。
- cleanup.set({kind,instance_id,marked,priority?:int,auto_harvest?:bool}) → 同一 item。使用游戏标记/取消入口，priority 若给出为 1..9，harvest 另可通过 auto_harvest 修改成熟自动收获开关（sweep 传 auto_harvest 回 -32602）；不支持标记回 -32008 reason=cleanup_unavailable；不支持优先级回 reason=no_priority。该类待办独立于 M1 三类 counts，现有 event.orders_drained 仍只针对挖建拆。
- cleanup.mop({area,marked:true,priority:5}) → M1 批量结果，affected 是成功设置/取消的格子数；skip reason 为 unexplored、already_marked、not_marked、invalid_location。调用游戏拖地工具的格子标记入口或取消回调，创建成功以标记层为准，取消成功表示调用游戏取消回调（对象可能等待清理）。调试立即建造时禁止标记，回 -32008 reason=cleanup_unavailable。
- cleanup.inspect_mop({area}) → {cells:[{x,y,explored,marked,priority}],count}。area 最多128格。未探索格只返回坐标及 explored=false；无标记时 marked=false、priority=null。

#### 4.22 日程与打印舱

- schedules.list({}) → {schedules:[{index,name,blocks:[group_id],current_block,duplicant_ids:[int]}]}。index 为此时列表下标，非持久 ID；修改前重新查询，传 expected_name 防止旧索引误操作。
- schedules.assign({schedule_index,expected_name,duplicant_id}) → {schedule_index,duplicant_id}。游戏分配；索引不存在回 -32007，名称不符回 -32008 reason=schedule_changed；复制人缺少日程组件回 reason=schedule_unavailable。
- schedules.duplicate({schedule_index,expected_name,name?:string}) → {schedule_index,name}。依照游戏复制日程入口，新日程名称可显式指定。
- schedules.set_blocks({schedule_index,expected_name,blocks:[group_id]}) → {schedule_index,name,blocks:[group_id]}。blocks 长度必须等于该日程当前块数（通常 24），每项必须是游戏 Db.ScheduleGroups 中存在的合法 group_id（如 Worktime/Hygene/Recreation/Sleep），否则回 -32602 field=blocks；通过 Schedule.SetBlockGroup 逐格更新并读回。
- printing.status({}) → {available,time_remaining_s,total_wait_s,world_id,options:[{option_id,name,traits:[{id,name}],attributes:{id:level}}],care_packages:[{option_id,item_id,name,quantity}],unavailable_option_count}。冷却为游戏秒；当前星体有打印舱且已就绪时 available=true。已打开当前打印舱选人界面时分别列实际复制人候选（options）和物资包候选（care_packages）；无法识别的候选数量单独报告。option_id 仅当前界面当前候选有效，关闭/刷新后失效。
- printing.open({}) → 与 printing.status 相同。当前星体打印舱就绪时通过游戏界面初始化入口打开选项，已打开则直接读取；候选可能下一帧才出现。
- printing.choose_duplicant({option_id}) → {accepted,option_id}。仅当前已打开的打印舱选人界面里的实际候选，走游戏的选择/确认入口；界面未就绪回 -32008 reason=printing_not_ready，候选已变化回 -32007。
- printing.choose_care_package({option_id}) → {accepted,option_id}。仅当前已打开的打印舱界面里的实际物资包候选，走 CarePackageContainer.SelectDeliverable 与界面确认入口；界面未就绪回 -32008 reason=printing_not_ready，候选已变化回 -32007。
- printing.reject({}) → {available,time_remaining_s,total_wait_s,world_id,options,care_packages,unavailable_option_count}。当前星体打印舱已就绪时通过游戏拒绝本次选项；否则回 -32008 reason=printing_not_ready。
- camera.focus({x,y,zoom?:float}) → {x,y,world_id,orthographic_size}。将玩家画面平滑移动到全局坐标 (x,y)（若该格属于另一已发现星体则先切换至该星体），zoom 可选范围 2.0..20.0；无 CameraController 回 -32008 reason=camera_unavailable。

## 5. 事件

事件是无 `id` 的 JSON-RPC 通知，`params` 里总是带 `cycle` 和 `time_in_cycle`。

| 事件 | 额外字段 | 触发时机 |
|---|---|---|
| `event.cycle_started` | 无 | 新周期开始 |
| `event.alert` | `source`、`severity`、`kind`、`text`、`count`、`world_id` | 某条警报新出现，或严重程度升高（降低和解除不发事件）。诊断按 `kind` 识别，通知按 `kind` 加 `text` 识别；通知的 `count` 增加不发事件。"升高"按映射后的 `severity` 比较，游戏评级在同一 `severity` 内变化不算；解除后再次出现算新出现。`world_id` 是发出时的 `active_world.id` |
| `event.pause_changed` | `paused`、`speed` | 暂停状态或速度变化（包括玩家手动操作） |
| `event.game_loaded` | `colony_name` | 存档载入完成 |
| `event.game_unloaded` | 无（此事件不带 `cycle`、`time_in_cycle`） | 回到主菜单 |
| `event.orders_drained` | `world_id` | `active_world` 的待办指令总数（挖掘、待建造、待拆除）从大于 0 变成 0。约每秒检查一次；切换星体或载入存档后的第一次检查只建立基线 |
| event.world_changed | previous_world_id、world_id | 当前星体切换，含玩家 UI 操作；加载存档只建立基线 |
| event.research_changed | active、target、queue、completed_id | 研究队列或当前目标发生变化；completed_id 为原正在研究且已完成的科技 ID，否则 null。加载只建立基线；约每秒采样 |
| event.printing_ready | 无 | 全局打印舱冷却由不可用变为可用；加载只建立基线 |


## 6. 版本

本文件是 v0。后续新增方法只加不改；不兼容的变更要提升 `protocol` 号。

- M0：4.1 到 4.6，观测、时间控制、事件、警报。
- M1：4.7 到 4.14，服务端耗时统计、挖掘、取消、优先级、拆除、建筑数据库、建造、指令列表；
  以及地图上的 `+` 和 `x`、`world.inspect` 的 `orders`、复制人的持久编号、`event.orders_drained`。
- M2：4.15–4.22，星体、批量观测、资源、建筑实例、研究、复制人、房间、网络观测、清洁收获、日程与打印舱。
- M3：在 M2 基础上扩展自动化线与运输轨道建造、设备精细开关/配方队列/存储与元素过滤器、实时电路负载与气/液/固管内介质与逻辑信号、病菌与辐射图层及单格检查、日程时间块编辑、打印舱物资包选择。
- M4：新增同帧多点建造预检、种植箱/农耕砖选种与成熟自动收获、通用自动化阈值/范围/容量/阀门/信号开关/滑块读写、复制人紧急强制移动、观战镜头定位，以及属性精简与冷态数值规范化。
- 尚未支持：小动物牧场精细配置、太空火箭航行控制、历史趋势报表、复制人差事改写。
