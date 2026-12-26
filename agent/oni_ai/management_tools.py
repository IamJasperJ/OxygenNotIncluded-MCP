"""M2 MCP tool registration, separate from the transport and core tools."""

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .mcp_session import McpSession
from .protocol import Overlay


def register_management_tools(
    mcp: MCPServer, session: McpSession,
    read_only: ToolAnnotations, change_state: ToolAnnotations,
) -> None:
    @mcp.tool(annotations=read_only, description="列出已发现星体及全局矩形、当前星体 ID。")
    async def list_worlds() -> Any:
        return await session.run(lambda: session.client.management.list_worlds())

    @mcp.tool(annotations=change_state, description="切换当前星体，返回实际 ID。后续查询和下单注意全局坐标。")
    async def select_world(world_id: int) -> Any:
        return await session.run(lambda: session.client.management.select_world(world_id), mutation=True)

    @mcp.tool(annotations=read_only, description="一次主线程调度读取摘要、指定全球坐标矩形内的多个地图图层和当前星体待办。最多 4096 格。")
    async def read_snapshot(rect: dict[str, int], overlays: list[Overlay] | None = None, orders_limit: int = 20) -> Any:
        return await session.run(lambda: session.client.management.read_snapshot(rect, overlays, orders_limit))

    @mcp.tool(annotations=read_only, description="同一主线程调度批量读取最多128个不同格子的完整单格信息。area 支持 rect 或 cells，按去重顺序返回。")
    async def inspect_many(area: dict[str, Any]) -> Any:
        return await session.run(lambda: session.client.management.inspect_many(area))

    @mcp.tool(annotations=read_only, description="查询目标星体（省略为当前）材料总库存、可达库存（kg）及食物热量（kcal）。按 tag 或名称搜索，库存未就绪是 null。")
    async def list_resources(world_id: int | None = None, query: str = "", tags: list[str] | None = None, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_resources(world_id, query, tags, limit, offset))

    @mcp.tool(annotations=read_only, description="列出目标星体已完成的可见建筑，含 instance_id、建筑ID、占地、状态、主优先级和额定用电。分页。")
    async def list_building_instances(world_id: int | None = None, query: str = "", limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_building_instances(world_id, query, limit, offset))

    @mcp.tool(annotations=read_only, description="查看已建成建筑实例的状态、启停开关、运行状态、配方队列、存储/元素过滤器、存储内容及分配的复制人。")
    async def inspect_building_instance(instance_id: int) -> Any:
        return await session.run(lambda: session.client.management.inspect_building_instance(instance_id))

    @mcp.tool(annotations=change_state, description="修改该已建成建筑的日常主优先级 1..9（区别于待办优先级）。")
    async def set_building_priority(instance_id: int, priority: int) -> Any:
        return await session.run(lambda: session.client.management.set_building_priority(instance_id, priority), mutation=True)

    @mcp.tool(annotations=change_state, description="分配可指定复制人的建筑，例如床位。duplicant_id=null 解除分配；由游戏确认资格。")
    async def assign_building(instance_id: int, duplicant_id: int | None) -> Any:
        return await session.run(lambda: session.client.management.assign_building(instance_id, duplicant_id), mutation=True)

    @mcp.tool(annotations=read_only, description="读取科技、前置、研究成本、进度、解锁内容及队列。only_available=true 仅未完成且前置齐全。")
    async def list_research(query: str = "", only_available: bool = False, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_research(query, only_available, limit, offset))

    @mcp.tool(annotations=change_state, description="选择科技，游戏负责排入前置研究；clear_queue=true 才清除旧队列。")
    async def select_research(tech_id: str, clear_queue: bool = False) -> Any:
        return await session.run(lambda: session.client.management.select_research(tech_id, clear_queue), mutation=True)

    @mcp.tool(annotations=change_state, description="取消队列中的研究，返回实际队列。")
    async def cancel_research(tech_id: str) -> Any:
        return await session.run(lambda: session.client.management.cancel_research(tech_id), mutation=True)

    @mcp.tool(annotations=read_only, description="列活复制人及所在星体、坐标、生命、饥饿、压力与当前差事。省略 world_id 列全殖民地。")
    async def list_duplicants(world_id: int | None = None, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_duplicants(world_id, limit, offset))

    @mcp.tool(annotations=read_only, description="读取复制人核心属性（默认过滤内部 Min/Max/Delta 衍生属性）、特性、额外需求、技能点、可学习技能、工作组个人优先级和禁止食物。")
    async def inspect_duplicant(duplicant_id: int, include_internal_attributes: bool = False) -> Any:
        return await session.run(lambda: session.client.management.inspect_duplicant(duplicant_id, include_internal_attributes))

    @mcp.tool(annotations=change_state, description="设置复制人工作组个人优先级 0..5，0 表示禁用。工作组ID先查 inspect_duplicant。")
    async def set_work_priority(duplicant_id: int, chore_group_id: str, priority: int) -> Any:
        return await session.run(lambda: session.client.management.set_work_priority(duplicant_id, chore_group_id, priority), mutation=True)

    @mcp.tool(annotations=change_state, description="按游戏条件消耗技能点学习技能。先查技能 learnable；已掌握重复调用不消耗点。")
    async def learn_skill(duplicant_id: int, skill_id: str) -> Any:
        return await session.run(lambda: session.client.management.learn_skill(duplicant_id, skill_id), mutation=True)

    @mcp.tool(annotations=change_state, description="修改复制人对指定真实食物 prefab ID 的食用许可。")
    async def set_food_permission(duplicant_id: int, food_id: str, allowed: bool) -> Any:
        return await session.run(lambda: session.client.management.set_food_permission(duplicant_id, food_id, allowed), mutation=True)

    @mcp.tool(annotations=read_only, description="列目标星体房间类型、可见范围、探索格数、部分未探索标志和房内可见建筑实例。")
    async def list_rooms(world_id: int | None = None, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_rooms(world_id, limit, offset))

    @mcp.tool(annotations=read_only, description="列可见电线及发电机、电路ID、连接方向、额定功率 W 和发电机储能 J。额定值不表示实时负载。")
    async def list_power(world_id: int | None = None, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_power(world_id, limit, offset))

    @mcp.tool(annotations=read_only, description="按格查看已探索区域的电线、自动化线、气/液管线与运输轨道实例、连接位掩码及管内介质/逻辑信号。最多128格。")
    async def inspect_utilities(area: dict[str, Any]) -> Any:
        return await session.run(lambda: session.client.management.inspect_utilities(area))

    @mcp.tool(annotations=read_only, description="列可见清扫物品/收获植物及实例ID、标记状态、是否可标记、优先级。")
    async def list_cleanup(world_id: int | None = None, limit: int = 100, offset: int = 0) -> Any:
        return await session.run(lambda: session.client.management.list_cleanup(world_id, limit, offset))

    @mcp.tool(annotations=change_state, description="标记或取消清扫(sweep)/收获(harvest)，可指定1..9优先级；harvest另可传 auto_harvest 修改植物成熟自动收获开关。")
    async def set_cleanup(kind: str, instance_id: int, marked: bool, priority: int | None = None, auto_harvest: bool | None = None) -> Any:
        return await session.run(lambda: session.client.management.set_cleanup(kind, instance_id, marked, priority, auto_harvest), mutation=True)

    @mcp.tool(annotations=change_state, description="按格下达拖地或取消标记，优先级1..9。返回实际标记数量和逐格跳过原因。")
    async def mop(area: dict[str, Any], marked: bool = True, priority: int = 5) -> Any:
        return await session.run(lambda: session.client.management.mop(area, marked, priority), mutation=True)

    @mcp.tool(annotations=read_only, description="列日程下标、名称、时间块组ID、当前时间块及分配的复制人。")
    async def list_schedules() -> Any:
        return await session.run(lambda: session.client.management.list_schedules())

    @mcp.tool(annotations=change_state, description="分配复制人到指定日程，expected_name 必须与刚查询的名称一致。")
    async def assign_schedule(schedule_index: int, expected_name: str, duplicant_id: int) -> Any:
        return await session.run(lambda: session.client.management.assign_schedule(schedule_index, expected_name, duplicant_id), mutation=True)

    @mcp.tool(annotations=change_state, description="复制已有日程，可为新日程指定名称，返回新下标。")
    async def duplicate_schedule(schedule_index: int, expected_name: str, name: str | None = None) -> Any:
        return await session.run(lambda: session.client.management.duplicate_schedule(schedule_index, expected_name, name), mutation=True)

    @mcp.tool(annotations=read_only, description="读取打印舱可用状态、冷却和已打开界面的实际复制人候选与物资包候选；候选ID刷新后失效。")
    async def printing_status() -> Any:
        return await session.run(lambda: session.client.management.printing_status())

    @mcp.tool(annotations=change_state, description="确认当前打开打印舱界面的实际复制人候选。必须先读取 printing_status 的 option_id。")
    async def choose_duplicant(option_id: str) -> Any:
        return await session.run(lambda: session.client.management.choose_duplicant(option_id), mutation=True)

    @mcp.tool(annotations=change_state, description="拒绝当前已就绪的打印舱选项，返回实际冷却状态。")
    async def reject_printing() -> Any:
        return await session.run(lambda: session.client.management.reject_printing(), mutation=True)

    @mcp.tool(annotations=change_state, description="设置建筑指定储存组件是否仅收取清扫标记物品。先查建筑详情的 storage index 和 can_set_only_fetch_marked。")
    async def set_storage_policy(instance_id: int, storage_index: int, only_fetch_marked: bool) -> Any:
        return await session.run(lambda: session.client.management.set_storage_policy(
            instance_id, storage_index, only_fetch_marked), mutation=True)

    @mcp.tool(annotations=read_only, description="按格检查拖地待办标记与优先级。area 最多128格，未探索格只返回坐标。")
    async def inspect_mop(area: dict[str, Any]) -> Any:
        return await session.run(lambda: session.client.management.inspect_mop(area))

    @mcp.tool(annotations=change_state, description="打开当前已就绪打印舱的实际选择界面并读取候选；若候选暂未生成，稍后用 printing_status 查询。")
    async def open_printing() -> Any:
        return await session.run(session.client.management.open_printing, mutation=True)

    @mcp.tool(annotations=change_state, description=(
        "使用游戏路径建造逻辑标记1×1电线、气管、液管、自动化线或运输轨道。cells是2到128个不重复的正交相邻全局坐标，按路径顺序；"
        "所有格必须在当前星体且已探索。materials省略选最多库存，priority为1..9。"
        "结果返回游戏实际新生成蓝图、已存在格、未成功格和工具重算导致的额外格。"
    ))
    async def build_utility_path(building: str, cells: list[list[int]], materials: list[str] | None = None, priority: int = 5) -> Any:
        return await session.run(lambda: session.client.management.build_utility_path(
            building, cells, materials, priority), mutation=True)

    @mcp.tool(annotations=read_only, description="检查指定复制人当前能否到达最多128个格子，并返回游戏路径代价（非秒）。未探索格无可达信息。")
    async def duplicant_reachability(duplicant_id: int, area: dict[str, Any]) -> Any:
        return await session.run(lambda: session.client.management.duplicant_reachability(duplicant_id, area))

    @mcp.tool(annotations=change_state, description="开启或关闭支持开关的已建成设备（如发电机、研究站等）。先查 inspect_building_instance 确认 enabled 非 null。")
    async def set_building_enabled(instance_id: int, enabled: bool) -> Any:
        return await session.run(lambda: session.client.management.set_building_enabled(instance_id, enabled), mutation=True)

    @mcp.tool(annotations=change_state, description="设置加工建筑（ComplexFabricator）的配方生产队列数量，count 为 0..MAX 或 -1（无限）。先查 inspect_building_instance 的 recipes。")
    async def set_recipe_queue(instance_id: int, recipe_id: str, count: int) -> Any:
        return await session.run(lambda: session.client.management.set_recipe_queue(instance_id, recipe_id, count), mutation=True)

    @mcp.tool(annotations=change_state, description="设置储物箱等 TreeFilterable 设备的允许存放物品 Tag 列表。")
    async def set_storage_filter(instance_id: int, tags: list[str]) -> Any:
        return await session.run(lambda: session.client.management.set_storage_filter(instance_id, tags), mutation=True)

    @mcp.tool(annotations=change_state, description="设置气体/液体/固体过滤器（Filterable）的目标元素或物品 Tag。先查 inspect_building_instance.element_filter.options。")
    async def set_element_filter(instance_id: int, tag: str) -> Any:
        return await session.run(lambda: session.client.management.set_element_filter(instance_id, tag), mutation=True)

    @mcp.tool(annotations=read_only, description="查询目标星体各电路的实时用电、发电、潜在负载、安全额定功率、是否过载及电池储能。")
    async def list_power_circuits(world_id: int | None = None) -> Any:
        return await session.run(lambda: session.client.management.list_power_circuits(world_id))

    @mcp.tool(annotations=change_state, description="编辑指定日程的全部时间块（通常24格），每格为合法日程组ID（如 Worktime/Hygene/Recreation/Sleep）。")
    async def set_schedule_blocks(schedule_index: int, expected_name: str, blocks: list[str]) -> Any:
        return await session.run(lambda: session.client.management.set_schedule_blocks(schedule_index, expected_name, blocks), mutation=True)

    @mcp.tool(annotations=change_state, description="确认领取当前打开打印舱界面的实际物资包候选。必须先读取 printing_status.care_packages 的 option_id。")
    async def choose_care_package(option_id: str) -> Any:
        return await session.run(lambda: session.client.management.choose_care_package(option_id), mutation=True)

    @mcp.tool(annotations=change_state, description="给种植箱或农耕砖（PlantablePlot）指定种植的种子 prefab ID（传 null 取消请求或拔除植物），可选 auto_harvest 设置成熟自动收获。先查 inspect_building_instance.plantable。")
    async def set_planting(instance_id: int, seed_id: str | None, auto_harvest: bool | None = None) -> Any:
        return await session.run(lambda: session.client.management.set_planting(instance_id, seed_id, auto_harvest), mutation=True)

    @mcp.tool(annotations=change_state, description=(
        "通用配置设备的自动化阈值/范围/容量/阀门/开关/滑块。先查 inspect_building_instance.controls 确认支持的 kind 与数值范围："
        "activation_range(activate/deactivate，如智能电池)、threshold(threshold/activate_above，如温压传感器)、"
        "capacity(max_capacity，如储物箱容量上限)、valve(flow_kg_s，如气液调节阀)、switch(on，如信号开关)、slider(value，通用单滑块)。"
    ))
    async def set_building_control(
        instance_id: int, kind: str,
        activate: float | None = None, deactivate: float | None = None,
        threshold: float | None = None, activate_above: bool | None = None,
        max_capacity: float | None = None, flow_kg_s: float | None = None,
        on: bool | None = None, value: float | None = None,
    ) -> Any:
        return await session.run(lambda: session.client.management.set_building_control(
            instance_id, kind, activate=activate, deactivate=deactivate,
            threshold=threshold, activate_above=activate_above,
            max_capacity=max_capacity, flow_kg_s=flow_kg_s, on=on, value=value,
        ), mutation=True)

    @mcp.tool(annotations=change_state, description="强制命令指定复制人立即移动到已探索且当前可达的目标格 (x,y)，用于被困/窒息紧急自救。")
    async def move_duplicant_to(duplicant_id: int, x: int, y: int) -> Any:
        return await session.run(lambda: session.client.management.move_duplicant_to(duplicant_id, x, y), mutation=True)

    @mcp.tool(annotations=change_state, description="将游戏画面镜头平滑定位到全局格子 (x,y)，可选 zoom(2..20) 调整视野大小，方便人类观战。")
    async def focus_camera(x: int, y: int, zoom: float | None = None) -> Any:
        return await session.run(lambda: session.client.management.focus_camera(x, y, zoom), mutation=True)
