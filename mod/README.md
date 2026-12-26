# 游戏内桥接 mod

通过 `127.0.0.1:8765` 提供协议 v0 的观测、时间控制、玩家指令、建筑查询、统计和事件服务。
网络线程只处理收发与排队，游戏访问和 Unity 日志都在主线程执行。

目标框架为 **.NET Framework 4.8（net48）**，与游戏自带的 `0Harmony.dll` 一致。
第四轮已在 Windows 编译通过（0 警告、0 错误），并完成构建 744825 的真实存档复测，
记录在 `.gameref/runtime_test_2.md`。
M0 后续实测见 `.gameref/runtime_test_3.md`。M1 初版已在 Windows 编译通过（0 警告、0 错误）。
M0–M4 已全部在 Windows 编译通过（0 警告、0 错误），M0–M3 已完成实机 AI 游玩验证；本机没有 dotnet 或游戏程序集，使用 `tools/win_build.sh` 或 `tools/win_deploy.sh` 远程编译部署。

## 构建与安装

在装有游戏的 Windows 机器上使用 dotnet SDK 构建。首次构建需要还原
`Microsoft.NETFramework.ReferenceAssemblies` 1.0.3，仅用于构建，不随 mod 分发。
`GameLibsDir` 必须指向实际游戏的 Managed 目录，否则工程给出构建错误。

Steam 默认安装路径通常是：

- Windows：`C:\Program Files (x86)\Steam\steamapps\common\OxygenNotIncluded\OxygenNotIncluded_Data\Managed`
- macOS：`~/Library/Application Support/Steam/steamapps/common/OxygenNotIncluded/OxygenNotIncluded.app/Contents/Resources/Data/Managed`

Steam 库可能移动，路径以实际 `Assembly-CSharp.dll` 所在目录为准。当前验证流程在 Windows 编译：

```powershell
$gameLibs = 'C:\Program Files (x86)\Steam\steamapps\common\OxygenNotIncluded\OxygenNotIncluded_Data\Managed'
dotnet build mod/OniAiBridge.csproj -c Release "-p:GameLibsDir=$gameLibs"
```

将 `mod/bin/Release/net48/OniAiBridge.dll`、`mod.yaml`、`mod_info.yaml`
放入同一个本地 mod 文件夹，例如 `mods/Local/OniAiBridge/`。
不要复制游戏、Harmony、Unity、Newtonsoft.Json 或框架引用程序集。

本地 mods 目录通常为 Windows 的 `%USERPROFILE%\Documents\Klei\OxygenNotIncluded\mods`，
macOS 的 `~/Library/Application Support/unity.Klei.Oxygen Not Included/mods`。
以实际游戏用户数据路径为准，在游戏内启用并重启。

## 实现与签名核对

- 全部游戏和 Unity 访问位于 `src/GameApi/`，通过主线程队列执行。
  `Mod.cs` 负责启动，`GameApi/ModEntry.cs` 定义 `KMod.UserMod2.OnLoad(Harmony)` 入口。
  `InGame` 检查摘要所需单例、当前星体和有效矩形，尚未就绪时返回 `-32000`。
- 公开成员强类型直接调用。私有访问共三处：Harmony 在加载时安装 `Global.Update()` 补丁；
  `DiagnosticAlerts` 缓存 `ColonyDiagnosticUtility.worldDiagnostics` 和
  `NotificationManager.notifications` 的 `FieldInfo`。两个列表都没有公开枚举入口，
  因此只反射集合，其余诊断和通知成员直接读取。没有访问 pendingNotifications，也不改变通知状态。
- `IsExplored` 改为 `Grid.IsVisible(cell)`，不再使用 `Grid.Revealed[cell]`。
  已查看 `PropertyTextures.IsFogOfWarEnabled`；当前不额外叠加渲染开关判断，调试关闭迷雾时的行为待实测。
- `world` 是全局网格。`active_world` 取 `ClusterManager.Instance.activeWorld` 的
  `id`、`WorldOffset`、`WorldSize`；打印舱用 `Grid.WorldIdx[cell] == world.id` 判断归属，无则返回 null。
  氧气比例只扫描该星体矩形，使用最长 5 个真实秒的缓存，暂停时仍到期；
  载入、卸载或切换星体时失效。首次或到期后的请求刷新一次，其余摘要请求不扫网格。
  复制人及食物总量仍为全殖民地。地图和单格查询不限制在当前星体。
- 无 DLC 时也读取游戏提供的 activeWorld。签名不能证明基础版的单例生命周期，已标 RUNTIME。
  单例或当前星体为空时视为尚未就绪，不伪造世界 ID 或以整图替代未知星体。
- 区域读取使用轻量 `CellSnapshot[]`，不逐格构造 JSON。base 每请求只采样一次复制人位置；
  只读 Building(1)、FoundationTile(9)、PlasticTile(10)、LadderTile(24)。
  两个砖块层覆盖一般砖和塑料砖，梯子层覆盖梯子变体；不读替换、预览、管线、背景墙等层。
  Building 层对象含 Telepad 组件的每一格均为 P，不再用打印舱锚点推断覆盖范围。
  非主层只允许砖块/梯子分类，不能将其中的其他对象变成 B。
  对象组件分类只在一次请求内缓存，每个对象最多分类一次，拆除后下一请求立即重新读取。
- oxygen 和 temperature 不采样复制人、不分类建筑、不读取任何对象层。
  温度图也不读质量，可呼吸图和 base 不读温度。每行只转换一次 XYToCell，再按连续索引读取。
  inspect 单格遍历 NumLayers=45 个对象层，去重并列出其中所有 BuildingComplete，保留线路和背景墙。
- 食物热量仍直接汇总 `Components.Edibles.Items` 的 `Edible.Calories`，除以 1000 输出千卡，
  包含不可达和存储物品，不使用默认按可达性过滤、逐世界库存统计的 RationTracker。
- 暂停和恢复关闭音效，重复操作幂等，调速不改变暂停状态。错误优先级、5 秒超时及内部错误保持协议行为。

### 诊断与通知警报

诊断和通知约每真实秒一起采样，暂停时仍采样。只读当前星体诊断的 `LatestResult`，从不调用 `Evaluate()`。
摘要读取最近缓存，不触发重新计算；尚无该星体采样时返回空列表，不串用其他星体缓存。

| Opinion | severity |
|---|---|
| DuplicantThreatening、Bad | critical |
| Warning | warning |
| Concern、Suggestion | info |
| Unset、Normal、Good、Tutorial | 不列入警报 |

枚举九个成员与协议完全一致。诊断的 source 为 diagnostic，count 恒为 1；
kind 为诊断 id；text 为 Message，清理后为空则回退诊断 name。
DisplaySetting 的成员是 Always、AlertOnly、Never、LENGTH，只是界面展示选择，因此 Never 项仍上报。
关闭判据的影响由游戏自身计算 LatestResult，本桥接不重新求值。

通知来自 NotificationManager.notifications，通过缓存 FieldInfo 只读；不读 pendingNotifications。
同时要求 IsReady() 为真，由游戏方法处理 Delay，不自行推断时间基准。
签名显示了当前/待处理两个列表和就绪方法，但不能证明 UI 使用细节，选择依据及实测项均标 RUNTIME。
通知不按星体过滤，标题为 titleText，按类型与清洗后的标题合并，count 为通知条数。

| NotificationType | severity |
|---|---|
| DuplicantThreatening | critical |
| Bad | warning |
| BadMinor、Tutorial | info |
| Good、Neutral、Messages、MessageImportant、Event、Custom | 不列入警报 |

所有警报先按 critical、warning、info 排序，同级 diagnostic 在 notification 前。
同来源同级再按 kind、text 的 ordinal 顺序排列，便于结果稳定，协议未要求这两个次级顺序。
比较映射后的 info < warning < critical：新出现或升级才发事件；相同等级、降低、解除不发，解除后重现再发。
诊断以 (source,kind) 识别，通知以 (source,kind,text) 识别；count 增减均不发事件。
事件带 source、count 和发出时的 active_world.id（world_id），它不表示通知所属星体。
载入、切换星体、管理器更换后首次成功读取只建立基线；诊断集合尚未就绪时，
仍读取全局通知，并单独等待诊断的首次有效基线，避免稍后接入诊断时集中发出已有警报。
`bridge.hello.events` M2 声明九种事件（含 event.orders_drained、event.world_changed、event.research_changed、event.printing_ready）。订阅协议定义但未实现的事件也成功，协议外名称返回 `-32602`；
`['*']` 展开为全部协议事件名，实际支持情况以 hello.events 为准。

### 纯文本、日志和兼容元数据

GameApi 优先调用 `STRINGS.UI.StripLinkFormatting`、`StripStyleFormatting`，再用不依赖游戏的
`PlainText.Strip()` 统一清理任意 `<...>` 标签、首尾空白和每行开头的 •/-/*；
丢弃空行，非空行用中文分号连接，连续空白压成一个空格。嵌套标签只保留文字，纯空白或纯项目符号变成空串。
网络发送统一兜底清理名称、说明、错误消息和图例，保留标识符。
复制人名、建筑名、殖民地名、诊断/通知文字和载入事件名称均经过处理。
Python 客户端和 MCP 不清洗服务端结果，脏文字会原样暴露；模拟服务在服务端自行清理。

日志通过注入委托入队，主线程写 Player.log；只记监听地址/端口、监听失败原因、连接/断开和宿主创建。
端口被占用时报告完整原因并关闭桥接监听，不让异常退出游戏 mod 加载流程；宿主仍创建以输出日志。

`mod_info.yaml` 使用 `requiredDlcIds: []`、`forbiddenDlcIds: []`，不再写 supportedContent，
表示没有必须启用或禁止启用的 DLC。该 DLC 存档已确认无弃用警告，其他 DLC 组合仍需抽测。

### 本轮新增或变更调用的签名依据

文件均位于 `.gameref/api/`，没有缺失的新增游戏类型。

| 源码 | 签名文件与成员 |
|---|---|
| DiagnosticAlerts.cs、OniGameApi.cs | NotificationManager.txt：Instance、私有 List<Notification> notifications（缓存反射） |
| DiagnosticAlerts.cs | Notification.txt：Type、titleText、IsReady()；查阅 Delay，不直接改动或计算它 |
| DiagnosticAlerts.cs | NotificationType.txt：上述全部枚举成员，MessageImportant 归入协议的其余消息类型 |
| OniGameApi.Grid.cs | ObjectLayer.txt：Building、FoundationTile、PlasticTile、LadderTile、NumLayers |
| OniGameApi.Grid.cs | Grid.txt、Grid+ObjectLayerIndexer.txt：Objects[cell,layer]、XYToCell；已有 Element/Mass/Temperature/IsVisible 读取继续使用 |
| OniGameApi.Grid.cs | BuildingComplete.txt：继承的 GetComponent<T>()；Telepad.txt：公开组件类型，识别多格打印舱 |
| OniGameApi.Grid.cs | BuildingDef.txt：IsFoundation；Ladder.txt：isPole；按结构层限制既有分类结果 |

原有诊断读取继续依据 ColonyDiagnosticUtility、ColonyDiagnostic、DiagnosticResult 和 Opinion 签名。
已查看 Notifier 的签名，但不调用；未导出 NotificationScreen，也没有依赖它。

## 已证实

来自 `.gameref/runtime_test_1.md`、`.gameref/runtime_test_2.md`（构建 744825）及用户提供的复测结论：

- 第三、四轮 Windows 编译均为 0 警告、0 错误，握手、时间控制、事件、错误码、并发和重连回归通过。
- 温度换算、质量单位、速度索引、周期内时间单位已证实；食物总热量与 UI 的 21,231 千卡一致。
- IsVisible 已修复开局大面积可见格子误判；DLC 当前星体矩形、打印舱归属和跨范围查询已确认。
- 建筑富文本标签已去除，日志和宿主创建生效，mod_info 无 supportedContent 弃用警告。
- 复测发现并由本轮修复：诊断文字仍有缩进/项目符号、缺少通知、多格打印舱只标锚点。
- 第四轮基线：summary 中位 31.3ms、20 并发 647ms；4096 格地图通常 21–70ms，最慢约 220ms。
  这些是改动前的数据，不能当成本轮性能结果。

## 运行时待验证清单

### M1 第一阶段实现与依据

bridge.stats 在 MainThreadDispatcher.Pump 统一计时，不依赖游戏类型；排队、序列化、网络不计入。
reset 返回旧统计并清零，该次 reset 本身不重新计入；当前实现只累计成功处理器调用。
挖掘通过 DigTool.PlaceDig 放置标记；取消发送 GameHashes.Cancel，不直接销毁游戏对象。
取消动画未完成时用 cancelledDiggables 集合排除旧标记；立即重下前解除残留 DigPlacer 格子引用。
列表及每秒计数枚举 Components.Diggables.Items，按星体过滤、按格去重，开销 O(当前全部挖掘标记数)，
列表排序另需 O(n log n)。

签名依据（均在 .gameref/api/）：

| 用途 | 文件及成员 |
|---|---|
| 持久编号 | KPrefabID.txt：InstanceID、ISaveLoadable、OnDeserializedMethod；MinionIdentity.txt：ISaveLoadable、GetComponent；MinionAssignablesProxy.txt：TargetInstanceID/RestoreTargetFromInstanceID |
| 下挖掘 | DigTool.txt：PlaceDig(int,int=0)；Diggable.txt：GetDiggable(int)、IsDiggable(int)、Undiggable(Element)、Reachable、GetPercentComplete() |
| 集合与格子 | Components.txt、Components+Cmps`1.txt：Diggables、Items；Grid.txt 及对象/地基索引器：Solid、Foundation、Element、WorldIdx、Objects；ObjectLayer.txt：DigPlacer=7 |
| 优先级 | Prioritizable.txt：GetMasterPriority/SetMasterPriority；PrioritySetting.txt：构造函数、priority_value；PriorityScreen+PriorityClass.txt：basic=0 |
| 状态 | KSelectable.txt：GetStatusItemGroup；StatusItemGroup.txt：GetEnumerator；StatusItemGroup+Entry.txt：item、GetName()；状态名经 GameText.Clean |
| 取消 | CancelTool.txt、CancellableDig.txt、Diggable.txt：取消入口/回调；GameHashes.txt：Cancel=2127324410；KMonoBehaviour.txt：Trigger(int,object) |
| 人造固体 | BuildingComplete.txt、BuildingDef.txt：Def.IsFoundation；SimCellOccupier.txt；Grid.txt：Foundation |
| 调试模式 | DebugHandler.txt：InstantBuildMode；DigTool.txt：PlaceDig/OnDragTool；WorldDamage.txt：DestroyCell（只用于理解，不直接调用） |

签名导出不含自定义序列化属性，也不含方法体；不能仅凭这些文本证明 InstanceID 的存档语义或取消/调试分支。
相关代码保留 RUNTIME，需按下表验收。第一阶段工作副本类型清单已有
GameHashes、Cancellable、CancellableDig、FilteredDragTool、DebugHandler、StatusItem、StatusItemCategory、
KPrefabIDTracker、Ref`1、MinionAssignablesProxy、EventExtensions、KMonoBehaviourExtensions、
KPrefabIDExtensions、DigPlacerConfig、WorldDamage 等补充类型，缺少上轮导出日志，无法追溯其各自导出时间。
第一阶段保留既有 Global.Update 补丁和两个私有警报集合的缓存 FieldInfo。

| M1 假设/风险 | 协议字段 | 游戏内确认方式 |
|---|---|---|
| KPrefabID.InstanceID 是存档持久编号，缺组件时明确报错而非退回 Unity 编号 | duplicants[].id、inspect.duplicants | 记录多个复制人编号，存档退出后重载比对；同格 inspect 与摘要必须一致 |
| PlaceDig 下达待办，不走工具拖动时的直接 DestroyCell 分支；OnSpawn 及其他 mod 影响未证实 | orders.dig、affected、x | 调试立即建造开/关各下一格，观察格子是否立即消失、是否留标记及 affected；对照鼠标挖掘工具 |
| Diggable 判定及地基/占格组件能区分天然固体、人造砖、不可挖物 | reasons、skipped | 分别点中子物质、气液、天然石、人造/网格/透气砖、门、未探索和已有标记，对照四种原因 |
| Cancel 触发正确回调且动画残留不会复活或挡住重下 | cancelled、orders、x | 取消后立即 list/inspect/再次 dig，观察动画结束后新标记仍存在；重复取消应为零 |
| basic 优先级及进度单位与 UI 一致 | priority、progress_pct | 设 1/5/9，对照 UI；复制人工作期间采样进度；黄色警报下检查返回数字 |
| Reachable 与状态项名称符合 UI | reachable、status | 下达够不着及正常标记，对照悬停状态；含多行/标签文字应为一行纯文本 |
| 组件集合覆盖鼠标和其他 mod 的标记，并正确过滤当前星体 | counts、orders、truncated | 手工批量下达、跨星体切换、限量筛选，对照 UI 总量及排序；大量标记时用 stats 看开销 |
| x 优先级低于复制人/建筑/梯子，高于天然固体 | view_area.rows、legend、inspect.orders | 标记后复制人走过、管线重叠、多层结构重叠，逐格对照 inspect；氧气/温度图不受标记影响 |
| 清空事件约每真实秒采样，首次读档/切星体仅建立基线 | event.orders_drained、world_id | 执行或取消最后一项应只发一次；暂停取消也要发；带待办读档/切星体不误发，随后清空才发 |
| 统计不含网络等待，重置边界一致 | bridge.stats | 同连接重复摘要/地图后看 count 与耗时；reset=true 后立刻读取 methods 为空；主菜单也可查 |

### M1 建造、拆除与建筑查询

建筑目录从游戏建筑定义读取，并根据建造菜单的状态与 DLC 条件标记可用性。库存不足的建筑仍可下单。
建造入口调用游戏放置校验和 `TryPlace`。它按旋转后的占格偏移换算锚点，预检只调用校验。
拆除通过 `QueueDeconstruction` 标记并通过 `CancelDeconstruction` 取消。修改拆除优先级只更新拆除差事。

建造标记通过两个 Harmony 补丁跟踪 `BuildingUnderConstruction.OnSpawn` 与 `OnCleanUp`，
从而包含玩家手动放置及读档恢复的蓝图。拆除列表和待办采样枚举游戏的已建成建筑集合检查拆除标记，开销随已建成建筑数增长。
建造与拆除的计数、区域去重、进度、状态和待办清空事件与挖掘共用协议约定。M1 新增的非公开访问是这两个生命周期补丁。

| 用途 | 签名文件与成员 |
|---|---|
| 建筑目录 | Assets.txt 的 BuildingDefs、GetBuildingDef；BuildingDef.txt 的名称、说明、尺寸、放置和旋转规则、功耗；DlcManager.txt 的 IsCorrectDlcSubscribed；PlanScreen.txt 和 PlanScreen+RequirementsState.txt 的 GetBuildableState 与状态枚举；Generator.txt 的 BaseWattageRating |
| 材料 | BuildingDef.txt 的 MaterialCategory、Mass；DiscoveredResources.txt 的分类查询；Tag.txt、ElementLoader.txt、Element.txt 的材料 ID 与名称；WorldContainer.txt、WorldInventory.txt 的星体库存 |
| 放置 | BuildingDef.txt 的 PlacementOffsets、IsValidPlaceLocation、TryPlace；Rotatable.txt、CellOffset.txt、Orientation.txt、PermittedRotations.txt、Grid.txt 的旋转与坐标转换 |
| 待办 | BuildingUnderConstruction.txt 的生命周期和 PlacementCells；Constructable.txt 与 GameHashes.txt 的取消事件；Components.txt 的 BuildingCompletes；Deconstructable.txt 的标记、取消与 chore；Chore.txt 的 masterPriority；Building.txt、Extents.txt、Workable.txt 的占地与进度 |

| M1 建筑运行时假设 | 协议字段 | 游戏内确认方式 |
|---|---|---|
| 可用性、材料分类与库存符合游戏建造菜单 | available、materials、power_w | 比较已解锁、未研究、缺料、跨星体和不同 DLC 的建筑，对照材料列表和发电说明 |
| 旋转与锚点偏移符合游戏放置规则 | footprint、skipped、dry_run | 对偶数宽和非对称建筑测试旋转、星体边缘及预检，逐格对照实际蓝图 |
| 放置入口生成待办，且调试立即建造模式下语义一致 | placed、inspect.orders、+ | 开关立即建造，分别做预检与实际下单，检查预检前后游戏状态 |
| 蓝图生命周期覆盖手工标记、完成、取消和读档恢复 | counts、orders、event.orders_drained | 用 UI 下单后保存再载入，分别完成和取消最后一项，检查列表和清空事件 |
| 拆除组件覆盖可拆结构和指定的重叠层，优先级只影响拆除差事 | affected、priority、status | 对多格建筑、打印舱、电线及背景墙标记拆除。核对差事优先级、取消、进度和计数 |

| 假设或本轮改动 | 协议字段 | 游戏内确认方式 |
|---|---|---|
| notifications + IsReady 与 UI 当前可见通知一致，Delay 不会提前显示 | alerts、count | 制造延时/待处理通知，对照出现与解除时机；重复标题检查合并；包含其他星体通知 |
| 映射、基线、重现和数量变化规则正确 | alerts、event.alert、world_id | 带警报载入/切星体；制造、升级、降低、解除、重现；只增 count 时不能发事件 |
| 隐藏诊断仍会更新 LatestResult | diagnostic alerts | 将一项设为 Never 后改变问题严重程度，对照缓存及事件 |
| 5 秒缓存按真实秒刷新，载入和切星体立即失效 | oxygen_breathable_pct | 暂停并改变可呼吸区域，每秒取摘要；记录首次、到期和 20 并发耗时及最大值 |
| 四个结构层覆盖砖/梯变体，P 覆盖全部占格，连续索引正确 | 三种地图、inspect | 抽查多格打印舱、塑料/网格/透气砖、梯子；电线和墙仅 inspect 可见；与单格逐一比对 |
| 纯文本完整规则无遗漏 | 名称、说明、图例 | 对照含多行、嵌套标签、缩进及 •/-/* 的文字；直接读 TCP 原始响应 |
| 基础版和其他 DLC 组合的单例、加载/退出生命周期有效 | active_world、-32000、载入事件 | 基础版及各 DLC 组合加载/退出并持续请求；不得空引用或产生伪警报 |
| 调试关闭迷雾、百分比与研究等剩余语义 | explored、stress/breath/health、progress_pct、cycle | 调试迷雾对照画面；状态/研究 UI 对照；跨周期检查周期号 |
| 端口冲突不影响游戏 | 日志、mod 加载 | 先占用 8765 再启动，检查原因日志和游戏仍正常运行 |

性能预期：缓存命中时移除 43,840 格扫描，常规摘要有望进入数毫秒量级，目标仍为 5ms 内；
仍实时遍历复制人和可食用食物，物品很多时不能保证该耗时。
首次、到期及星体切换会同步扫描一次，可能仍出现慢请求，不能声称所有摘要均低于 5ms。
地图对象层访问从每格 26 次减为 base 的 4 次（减少约 84.6%），两种数值图为 0 次。
坐标转换从每格一次减至每行一次，组件分类每个对象每请求最多一次；预计常见 4096 格区域接近或低于 15ms，
但帧调度、JSON 编码及 GC 的影响无法在本机量化，必须以 Windows 游戏复测为准。

## 验证流程

1. 在 Windows 上重新构建本轮源码，保留日志；本机不编译。
2. 释放 8765，依上表完成通知、缓存、结构层、纯文本及剩余语义验证。
3. 重测 4096 格地图和摘要耗时。Python 模拟测试和静态签名检查不能代替本轮游戏验收。


## 架构整理与扩展

游戏 API 按职责拆分在 `OniGameApi.cs`（公共生命周期与时间控制）、
`OniGameApi.Observation.cs`（摘要与资源）、`OniGameApi.Grid.cs`（地图与单格）、
`OniGameApi.Orders.cs`（待办管理）、`OniGameApi.Events.cs`（采样与事件）、
`BuildingCatalog.cs`（定义及材料）和 `BuildingOrders.cs`（建造/拆除）。
这些文件组成同一个 partial 类，共享既有游戏对象和方法。IGameApi 组合会话、世界读取、建筑目录和待办四类接口，新领域可按需依赖子接口。M1 的架构拆分沿用既有游戏调用；M2 管理能力在 Management*.cs 按领域新增。

RequestHandlers 通过注册表统一维护实际可调用的方法、是否需要载入存档及处理函数。
hello.capabilities 从注册表生成，保持现有顺序与错误优先级。
后续扩展候选和游戏签名调研见 [架构及接口设计](../docs/ARCHITECTURE.md)。


## M2 管理接口与签名依据

M2 新增 IManagementApi 与 ManagementHandlers，继续通过主线程调度和注册表提供方法。
管理领域的所有游戏访问在 GameApi/Management*.cs。world.snapshot 同一调度调用既有摘要、地图与待办，
world.inspect_many 复用复制人坐标和待办建造索引，不逐格重新遍历全部蓝图。

| 领域文件 | 本地签名依据 | 关键待验证语义 |
|---|---|---|
| ManagementWorld.cs | ClusterManager、WorldContainer、WorldInventory、DiscoveredResources、ElementLoader、Assets、Components、BuildingComplete、KPrefabID、KSelectable、Storage、PrimaryElement、Assignable、MinionIdentity、MinionAssignablesProxy、Ref 泛型、Prioritizable | 星体切换 UI；库存单位、相关星体排除；实例 ID；床位分配的代理；存储设置 |
| ManagementResearch.cs | Db、Database.Techs、Tech、TechInstance、Research | GetTechInstance 的空值语义、百分比、SetActiveResearch 前置与 clearQueue、CancelResearch 行为 |
| ManagementDuplicants.cs | MinionIdentity、Klei.AI.Traits/Trait/Attribute/AttributeInstance/Amount/AmountInstance、Database.Attributes/Amounts/Skills/Skill/ChoreGroups、MinionResume、ChoreConsumer、Navigator、ConsumableConsumer、DlcManager、PrimaryElement、Assets | 不同复制人模型的属性和需求、技能学习限制与点数、可达代价、饮食控制；身体温度与病菌单位 |
| ManagementEnvironment.cs | Game、RoomProber、Room、RoomType、CavityInfo、Grid、Element、Generator、Wire、LogicWire、Conduit、IUtilityNetworkMgr、UtilityConnections | 房间范围及缓存、额定功率/储能单位、网络连接方向及查询位置 |
| ManagementUtilityPaths.cs | BuildingDef、MaterialOptions 既有调用、BaseUtilityBuildTool、WireBuildTool、UtilityBuildTool、PlayerController、InterfaceTool、DragTool、SelectTool、DebugHandler、Grid、BuildingUnderConstruction | 初次/重复/拐角/已有连接路径、鼠标工具生命周期、真实蓝图和优先级、调试模式隔离 |
| ManagementCleanup.cs | Components、Pickupable、Clearable、HarvestDesignatable、Harvestable、MopTool、Moppable、DebugHandler、Grid、KSelectable | 清扫标记字段、收获取消、拖地入口/取消生命周期和正在清理的标记 |
| ManagementSchedules.cs | ScheduleManager、Schedule、ScheduleBlock、Schedulable、MinionIdentity | 日程列表下标、复制名称、分配是否解除旧日程 |
| ManagementPrinting.cs | Immigration、Telepad、ImmigrantScreen、CharacterSelectionController、CharacterContainer、MinionStartingStats、ITelepadDeliverable | 主 UI 初始化、候选刷新/选择/拒绝、计时单位、确认后实际交付 |
| OniGameApi.Events.cs | ClusterManager、Research、Tech、Immigration | 当前星体变化即时发事件，研究队列与冷却每秒采样；读档只建基线 |

本轮新增非公开访问均缓存反射结果：Clearable.isMarkedForClear、MopTool.OnDragTool、Moppable.OnCancel、
BaseUtilityBuildTool.OnDragTool、CharacterSelectionController.containers/selectedDeliverables、
ImmigrantScreen.OnProceed/OnRejectionConfirmed。它们是现有游戏工具的非公开标记或 UI 回调；
不得调用强制完成、瞬时挖掘、修改物理网格等调试功能。管线与拖地的入口在调试立即建造模式下拒绝提交。

### P0/P1 尚缺的签名与真机验证

后续导出清单已补充 BaseUtilityBuildTool+PathNode、ConduitFlow+ConduitContents、ConduitType、Wire+WattageRating、
SolidConduit、CircuitManager+CircuitInfo、EnergyConsumer、Battery、LogicCircuitManager、LogicCircuitNetwork、LogicPorts+Port、
BuildingEnabledButton、Database.ScheduleGroups、Database.Diseases、CarePackageContainer、ITelepadDeliverableContainer、
StateMachineController、StateMachineControllerExtensions、StateMachineExtensions 等。

结合之前清单中的 Filterable/TreeFilterable/Operational、ConduitFlow/SolidConduitFlow/CircuitManager、
Grid 病菌/辐射/光照索引器、ScheduleBlockType、护服类型，后续补完整设置、实时网络数据、危险图层、
日程编辑、打印舱物资包和玩家移动命令。当前未声明这些尚无实现的方法。

真机优先测试：M2–M4 所有读取在暂停时与 UI 对比，星体切换、研究队列选择/取消、技能前置、个人优先级与床位分配、种植箱选种与自动收获、智能电池与温控传感器阈值控制、复制人移动指令及镜头聚焦；
在测试存档下检查管线路径、拖地/收获、打印舱选择和拒绝的游戏状态变化，并检查 Player.log 中的异常。

## M3–M4 扩展与签名依据（服务版本 0.4.0）

- **M3（`0.3.0`）**：新增病菌与辐射图层（`Grid.DiseaseIdx`/`DiseaseCount`/`Radiation`）、自动化线与运输轨道拖线（`ManagementUtilityPaths.cs` 结合 `KAnimGraphTileVisualizer` 实时连线同步）、实时电路与管内介质（`CircuitManager`、`ConduitFlow`、`SolidConduitFlow`、`LogicCircuitManager`）、设备启停/配方队列/存储与元素过滤（`BuildingEnabledButton`、`ComplexFabricator`、`TreeFilterable`、`Filterable`）、日程 24 时段编辑（`ScheduleManager`、`Database.ScheduleGroups`）及打印舱物资包领取（`CarePackageContainer`、`CarePackageInstanceData`）。
- **M4（`0.4.0`）**：
  - `BuildingOrders.cs`：`orders.preview_many` 单次主线程实例化一个临时 `BuildingPreview` 预检最多 64 个候选坐标，并在每次校验后清理 `LogicPorts` 临时可视端口。
  - `ManagementControls.cs`：农业种植（`PlantablePlot`、`SingleEntityReceptacle`、`PlantableSeed`、`HarvestDesignatable`）、通用建筑控制（通过 `StateMachineControllerExtensions.GetInterfaceComponentOrSMI<T>` 统一读写 `IActivationRangeTarget`、`IThresholdSwitch`、`IUserControlledCapacity`、`ISingleSliderControl`，加上 `Valve` 与 `LogicSwitch`）、复制人紧急移动（`Navigator.CanReach` + `MoveToLocationMonitor.Instance.MoveToLocation`，通过缓存反射调用 `LogicSwitch.Toggle` 与 `MoveToLocationMonitor.Instance` 方法）和观战镜头聚焦（`CameraController.SetTargetPos`）。
  - 性能与稳定性：`BridgeServer.cs` 读取流启用 `BufferedStream`；`OniGameApi.Observation.cs` 对全图食物千卡总量启用 2 秒真实时间缓存；`ManagementDuplicants.cs` 默认精简内部边界属性；`ManagementEnvironment.cs` 将未采样电路的负功率映射为 `null`。
