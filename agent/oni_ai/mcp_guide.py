"""Operating guidance exposed through MCP initialization and resources."""

OPERATING_GUIDE = """通过 MCP 操控《缺氧》，按用户目标规划和执行。
开始用 get_capabilities 确认已加载版本，再用 observe 读取概览和地图。observe_changes 可用快照 ID 增量读取。优先检查现有警报、复制人 flags 和带状态文字的待办，再选择行动。
坐标是全局格子，原点在左下角，x 向右、y 向上，地图首行是最高 y。
world 是全局网格，active_world 是当前星体矩形。摘要复制人和食物总量可能包含其他星体；
警报中的 notification 是全局通知，diagnostic 是当前星体诊断。
温度为摄氏度，质量为千克，食物为千卡，stress/breath/health 为 0..100；
每周期 600 游戏秒，速度为界面档位 1/2/3。
M2 可先用 list_resources、list_building_instances、list_research、list_duplicants 检查库存、设施、科技和复制人。
inspect_duplicant 提供技能和工作优先级，必须使用游戏真实 ID；个人优先级 0–5 与建筑主优先级 1–9 不同。
地图用于定位；scan_map 可统计并搜索选定字符的连续格子。需要精确元素、质量、温度或重叠建筑时用 inspect/inspect_area。
氧气和温度图的数字是分档。未探索格的信息未知，摘要氧气比例可能使用最多 5 秒缓存。
建造先用 list_buildings 查真实 ID，再用 get_building 查尺寸、朝向和材料。
find_build_locations 逐个预检左下角候选；候选可能互相重叠。build 单个建筑坐标是旋转后占地左下角。
preview_builds 可一次预检多个候选并汇总材料需求；execute_plan 可提交多步指令并保留逐步结果。
area 仅用于 1×1 建筑批量建造。dry_run 可预检，材料不足仍可能下单。
affected/placed 表示标记成功数，完成情况看 list_orders、wait 和新的 observe。
summarize_orders 按游戏原文汇总状态和不可达数量，可快速查找待办问题。
counts 是完整待办数，orders 可能截断；status 是游戏原文，dig.reachable=false 表示当前够不着。
下指令后按需要显式 resume，再用 wait 等待。研究、星体和打印舱变化可用 wait_for_event 对应的新事件。wait 返回 paused 时游戏时间没有推进；
alert 时重新观察，timeout 时检查待办状态。警报和超时本身不会自动暂停。
M2 的 read_snapshot 和 inspect_many 在同次主线程调度读取；其他复合查询或旧版 mod 可能跨帧。执行前使用最近观测。重连或读档后重新观察并核对待办；
断线可能发生在指令已执行而响应未收到时，先查现状再决定重试。
能力以桥接 hello.capabilities 为准。当前提供观测、时间控制、挖建拆和待办管理，
M2 支持星体、资源、建筑实例、研究、复制人及技能、房间和管线观测、清洁、日程和打印舱；先用 get_capabilities 确认是否已加载。
电线、气管和液管用 build_utility_path 下单，路径必须正交相邻且可见；实际蓝图以返回值为准。自动化和运输轨道建造、设备专用配置仍待实现。操作手册也可从 oni://guide/operations 读取。
"""

