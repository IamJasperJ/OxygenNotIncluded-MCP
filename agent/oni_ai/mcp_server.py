"""Lazy, reconnecting stdio MCP tools with a persistent bounded event buffer."""

import argparse
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from .protocol import Overlay
from . import map_query, observation, planning, order_report
from .mcp_guide import OPERATING_GUIDE
from .management_tools import register_management_tools
from .mcp_session import McpSession
from .planning import BuildSite, PlanStep
from .render import render_observation, render_orders, render_view

session = McpSession(
    os.environ.get("ONI_BRIDGE_HOST", "127.0.0.1"),
    int(os.environ.get("ONI_BRIDGE_PORT", "8765")),
    connect_timeout=float(os.environ.get("ONI_CONNECT_TIMEOUT", "5")),
    request_timeout=float(os.environ.get("ONI_REQUEST_TIMEOUT", "15")),
)
client = session.client


@asynccontextmanager
async def lifespan(server: MCPServer) -> AsyncIterator[None]:
    try:
        yield None
    finally:
        await session.close()


mcp = MCPServer("oni", instructions=OPERATING_GUIDE, lifespan=lifespan)

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, open_world_hint=False,
)
CHANGE_STATE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False,
)


@mcp.resource(
    "oni://guide/operations", name="oni_operations", title="缺氧操作手册",
    description="坐标、单位、信息范围、建造流程、等待和断线恢复。", mime_type="text/plain",
)
def operations_guide() -> str:
    return OPERATING_GUIDE


@mcp.tool(annotations=READ_ONLY, description="查询已连接桥接的实际版本、游戏是否已载入、能力和事件；列出缺少的 v0 方法。")
async def get_capabilities() -> Any:
    return await session.run(session.capabilities)


@mcp.tool(annotations=READ_ONLY, description=(
    "在矩形内统计地图字符并搜索选定字符的连续水平区段，按 y/x 排序、全局坐标。"
    "rect 为 x/y/w/h；最多 65536 格，内部自动分成最多 4096 格的查询。"
    "symbols 如 '#x'、'?' 或 oxygen 的 '012'；空字符串仅统计。"
    "limit 控制返回区段数（默认100，最大1000），next_offset 可继续分页；游戏变化时分页可能变化。"
))
async def scan_map(
    rect: dict[str, int], symbols: str = "", overlay: Overlay = "base",
    limit: int = 100, offset: int = 0,
) -> Any:
    return await session.run(lambda: map_query.scan_map(
        client, rect, symbols, overlay=overlay, limit=limit, offset=offset,
    ))


@mcp.tool(annotations=READ_ONLY, description=(
    "获取结构化殖民地概览快照。首次不传 since，返回完整数据及 snapshot_id。"
    "随后传旧 snapshot_id，仅返回变化的摘要字段、地图行和待办；同一区域自动复用。"
    "存档、连接或星体变化时重建基线，最多保留最近8份。"
))
async def observe_changes(
    since: str | None = None, w: int = 41, h: int = 25,
    overlay: Overlay = "base", order_limit: int = 20,
) -> Any:
    return await session.run(lambda: session.history.capture(
        client, since, w=w, h=h, overlay=overlay, order_limit=order_limit,
    ))


@mcp.tool(annotations=READ_ONLY, description=(
    "预检多个单建筑位置。sites 每项为 building、x、y，可选 orientation/materials；最多32项。"
    "返回每项 dry_run 结果、占地相交的索引对和合计材料需求与观测库存。"
    "占地相交不一定冲突；库存未扣除其他待办，正式建造仍需重新校验。"
))
async def preview_builds(sites: list[BuildSite]) -> Any:
    return await session.run(lambda: planning.preview_builds(client, sites))


@mcp.tool(annotations=CHANGE_STATE, description=(
    "按顺序执行最多32个操作，steps 每项包含 action 与 params：支持挖建拆、取消、待办优先级，以及建筑设置、研究、复制人技能/工作优先级、清洁与日程管理。"
    "params 与对应单独工具一致，cancel 对应 cancel_orders。先检查所有参数结构，随后每步实际调用游戏。"
    "stop_on_error 默认 true；stop_on_skipped 可在部分跳过时停止。"
    "可选 expected_world_id 在每步前核对当前星体。返回每步结果、未执行索引与停止原因；completed_with_issues 表示执行完但有跳过或错误。"
    "操作逐步生效，失败不回滚；响应丢失或主线程超时停止并报告 uncertain。"
))
async def execute_plan(
    steps: list[PlanStep], stop_on_error: bool = True, stop_on_skipped: bool = False,
    expected_world_id: int | None = None,
) -> Any:
    return await session.run(lambda: planning.execute_plan(
        client, steps, stop_on_error=stop_on_error, stop_on_skipped=stop_on_skipped,
        expected_world_id=expected_world_id,
    ), mutation=True)


@mcp.tool(annotations=READ_ONLY, description=(
    "一次读取殖民地摘要、带坐标地图和待办。默认自动定位当前星体打印舱，其次复制人，再其次星体中心。"
    "w/h 默认 41×25，自动裁剪到当前星体；可同时给 x/y 指定左下角。"
    "overlay 为 base/oxygen/temperature，order_limit 默认 20。M2 同次主线程调度，旧版可能跨帧。"
))
async def observe(
    w: int = 41, h: int = 25, x: int | None = None, y: int | None = None,
    overlay: Overlay = "base", order_limit: int = 20,
) -> Any:
    result = await session.run(lambda: observation.observe(
        client, w=w, h=h, x=x, y=y, overlay=overlay, order_limit=order_limit,
    ))
    if not isinstance(result, dict):
        return result
    return render_observation(result)


@mcp.tool(annotations=READ_ONLY, description=(
    '批量检查格子，area 为 {"rect":{"x":23,"y":20,"w":2,"h":2}} 或 {"cells":[[23,20],[24,20]]}。'
    "全局坐标、左下角原点，最多 64 个不同格子。返回每格完整 inspect 信息，含元素、质量、温度、建筑和待办。"
    "重复格去重，保留输入顺序，未探索格只显示 explored=false；M2 批量读取，旧版逐格读取可能跨帧。"
))
async def inspect_area(area: dict[str, Any]) -> Any:
    return await session.run(lambda: observation.inspect_area(client, area))


@mcp.tool(annotations=READ_ONLY, description=(
    '搜索建筑可放位置。area 为 {"rect":{"x":28,"y":22,"w":5,"h":1}} 或 {"cells":[[29,22],[30,22]]}。'
    "最多检查 64 个候选左下角。每个位置独立 dry_run，1×1 建筑合并预检请求，返回可放候选及拒绝原因。"
    "orientation 默认 Neutral，materials 可省略，limit 默认最多找到 10 个后停止，remaining 为尚未检查数。"
    "候选可能重叠、会随游戏变化；正式 build 重新校验，材料不足仍可能允许放置。"
))
async def find_build_locations(
    building: str, area: dict[str, Any], orientation: str = "Neutral",
    materials: list[str] | None = None, limit: int = 10,
) -> Any:
    return await session.run(lambda: observation.find_build_locations(
        client, building, area, orientation=orientation, materials=materials, limit=limit,
    ))


@mcp.tool(annotations=READ_ONLY, description=(
    "读取殖民地摘要：周期、暂停与速度、全局网格 world、当前星体矩形 active_world、复制人、资源、当前星体诊断和全局通知警报（含来源及合并数量）。"
    "坐标原点在左下角，x 向右、y 向上。热量为千卡，压力、呼吸、生命值为百分比。"
))
async def get_summary() -> Any:
    return await session.invoke("game.get_summary")


@mcp.tool(annotations=CHANGE_STATE, description="暂停游戏，返回操作后的 paused 和 speed。")
async def pause() -> Any:
    return await session.invoke("time.pause")


@mcp.tool(annotations=CHANGE_STATE, description="恢复游戏，返回操作后的 paused 和 speed。")
async def resume() -> Any:
    return await session.invoke("time.resume")


@mcp.tool(annotations=CHANGE_STATE, description="设置游戏界面速度档位。speed 只能是整数 1、2、3；不改变暂停状态。")
async def set_speed(speed: int) -> Any:
    return await session.invoke("time.set_speed", {"speed": speed})


@mcp.tool(annotations=READ_ONLY, description=(
    "查看字符地图。x、y 是矩形左下角整数坐标，原点在世界左下角，x 向右、y 向上；"
    "w、h 为正整数宽高，面积最多 4096 且须在世界内。overlay 为 base（地形与结构，不画管线或背景墙）、"
    "oxygen（氧气质量 0–9）或 temperature（摄氏温度 0–9）。首行是最高 y，附坐标尺和图例。"
))
async def view_area(x: int, y: int, w: int, h: int, overlay: str = "base") -> str:
    result = await session.invoke("world.view_area", dict(x=x, y=y, w=w, h=h, overlay=overlay))
    return render_view(result) if isinstance(result, dict) else result


@mcp.tool(annotations=READ_ONLY, description=(
    "检查单格。x、y 是整数坐标，原点在世界左下角，x 向右、y 向上。"
    "返回元素、质量 kg、温度 °C、建筑、复制人持久编号及 orders 待办；未探索格只显示 explored=false。"
))
async def inspect(x: int, y: int) -> Any:
    return await session.invoke("world.inspect", dict(x=x, y=y))


@mcp.tool(annotations=CHANGE_STATE, description=(
    "取走缓冲中全部匹配事件，按接收时间排序；已有匹配时立即返回，否则等待首个匹配或超时。"
    "events 为 event.cycle_started、event.alert、event.pause_changed、event.game_loaded、"
    "event.game_unloaded、event.orders_drained、event.world_changed、event.research_changed、event.printing_ready 的子集，或 ['*']。未匹配事件保留。timeout_seconds 为 0 到 300 秒。"
    "返回对象含 events、dropped（自上次取事件后溢出丢弃数）、timed_out。"
    "缓冲上限 500，溢出丢最旧事件；首次工具调用连接后持续订阅全部事件，重连自动恢复订阅。"
))
async def wait_for_event(events: list[str], timeout_seconds: float = 30) -> Any:
    return await session.wait_for_event(events, timeout_seconds)

AREA_HELP = (
    '坐标为全局格子，原点左下角，x 向右、y 向上。area 二选一：'
    '{"rect":{"x":23,"y":20,"w":1,"h":2}}（左下角和正整数宽高），'
    '或 {"cells":[[23,20],[23,21]]}；重复格只算一个，最多 4096 格，必须在 world 内。'
)


@mcp.tool(annotations=CHANGE_STATE, description=(AREA_HELP +
    "标记挖掘，复制人稍后执行，不是立即挖掉。priority 为 1–9，默认 5。"
    "affected 为新增格数；skipped_total/reasons 为全部跳过计数，skipped 最多 50 条。"
    "跳过原因：unexplored、not_diggable、is_building、already_marked。用 list_orders 看进展。"
))
async def dig(area: dict[str, Any], priority: int = 5) -> Any:
    return await session.invoke("orders.dig", {"area": area, "priority": priority})


@mcp.tool(annotations=READ_ONLY, description=(
    "查询建筑目录。only_available 默认仅列可用建筑；query 可按建筑 ID 或中文名称搜索。"
))
async def list_buildings(only_available: bool = True, query: str = "") -> Any:
    return await session.invoke("db.list_buildings", {"only_available": only_available, "query": query})


@mcp.tool(annotations=READ_ONLY, description="按建筑 ID 查询占地、放置规则、旋转、可用材料及库存、功耗和发电量。")
async def get_building(id: str) -> Any:
    return await session.invoke("db.get_building", {"id": id})


@mcp.tool(annotations=CHANGE_STATE, description=(AREA_HELP +
    "下建造指令。单个建筑传 x/y（旋转后占地左下角），1×1 批量放置传 area。"
    "materials 按建筑详情中的槽位顺序给材料 ID，省略时每槽选择库存最多的材料。"
    "dry_run=true 只检查。返回 placed、materials、单个建筑的 footprint 和跳过原因。"
))
async def build(
    building: str, x: int | None = None, y: int | None = None,
    area: dict[str, Any] | None = None, orientation: str = "Neutral",
    materials: list[str] | None = None, priority: int = 5, dry_run: bool = False,
) -> Any:
    params: dict[str, Any] = {
        "building": building, "orientation": orientation, "priority": priority, "dry_run": dry_run,
    }
    for key, value in (("x", x), ("y", y), ("area", area), ("materials", materials)):
        if value is not None:
            params[key] = value
    return await session.invoke("orders.build", params)


@mcp.tool(annotations=CHANGE_STATE, description=(AREA_HELP +
    "标记已建成建筑供复制人拆除。默认仅处理结构，include_utilities=true 也处理管线、背景墙和轨道。"
    "affected 按建筑计数，多格建筑算一个；skipped 列出没有新增标记的格子及原因。"
))
async def deconstruct(area: dict[str, Any], include_utilities: bool = False) -> Any:
    return await session.invoke("orders.deconstruct", {"area": area, "include_utilities": include_utilities})


@mcp.tool(annotations=CHANGE_STATE, description=(AREA_HELP +
    "取消待办，types 省略表示 dig/build/deconstruct 全部；可给子集或空数组。"
    "返回 cancelled 各类型数量，挖掘按格、建造拆除按建筑计数。"
))
async def cancel_orders(area: dict[str, Any], types: list[str] | None = None) -> Any:
    params: dict[str, Any] = {"area": area}
    if types is not None:
        params["types"] = types
    return await session.invoke("orders.cancel", params)


@mcp.tool(annotations=CHANGE_STATE, description=(AREA_HELP +
    "修改待办优先级，priority 必填整数 1–9。返回 affected 指令数；不改已建成建筑的日常优先级。"
))
async def set_priority(area: dict[str, Any], priority: int) -> Any:
    return await session.invoke("orders.set_priority", {"area": area, "priority": priority})


@mcp.tool(annotations=READ_ONLY, description=(
    "汇总当前星体待办，按类型统计已列出、零进度、有进度及游戏状态文字数量。"
    "返回不可达挖掘数、按原始状态文字分组和少量坐标示例；sample_limit 默认1000，group_limit 默认20。"
    "counts 为完整待办数量，其他统计只涵盖本次采样；零进度不等于卡住。"
))
async def summarize_orders(
    types: list[str] | None = None, sample_limit: int = 1000, group_limit: int = 20, examples: int = 3,
) -> Any:
    return await session.run(lambda: order_report.order_report(
        client, types, sample_limit=sample_limit, group_limit=group_limit, examples=examples,
    ))


@mcp.tool(annotations=READ_ONLY, description=(
    "列出 active_world 的待办。全局坐标原点左下角，x 向右、y 向上。"
    "types 为 dig/build/deconstruct 子集，省略表示全部；limit 默认 200，范围 1–1000。"
    "统计 counts 不受筛选与 limit 影响，truncated 表示列表被截断。"
    "按优先级降序，同级 build/deconstruct/dig，再按 y、x 排序。"
    "每项含坐标、priority、progress_pct、status，挖掘另含 reachable；false 表示够不着。"
))
async def list_orders(types: list[str] | None = None, limit: int = 200) -> str:
    params: dict[str, Any] = {"limit": limit}
    if types is not None:
        params["types"] = types
    result = await session.invoke("orders.list", params)
    return render_orders(result) if isinstance(result, dict) else result


@mcp.tool(annotations=CHANGE_STATE, description=(
    "读取服务端主线程处理器耗时，排除排队、网络与序列化。"
    "uptime_s 为运行秒数；methods 含 count、avg_ms、max_ms、last_ms。reset=true 返回后清零。主菜单也可调用。"
))
async def stats(reset: bool = False) -> Any:
    return await session.invoke("bridge.stats", {"reset": reset})


@mcp.tool(annotations=CHANGE_STATE, description=(
    "下指令后等待结果，不会恢复暂停的游戏。game_seconds 为游戏秒上限，默认 60；"
    "until_orders_done=true 在当前星体待办清空时返回；stop_on_alert 默认 true，新 warning/critical 即返回。"
    "real_timeout_seconds 默认 120，最大 300。轮询间隔至少 1 秒。"
    "返回 reason（time/orders_done/alert/paused/timeout/disconnected）、elapsed_game_seconds、events、counts、counts_known 和 world_id。"
    "暂停立即返回说明；无关事件仍留给 wait_for_event。断线时计数为最近成功读取值，无快照时为零。"
))
async def wait(
    game_seconds: float = 60, until_orders_done: bool = False,
    stop_on_alert: bool = True, real_timeout_seconds: float = 120,
) -> Any:
    return await session.wait(
        game_seconds, until_orders_done=until_orders_done, stop_on_alert=stop_on_alert,
        real_timeout_seconds=real_timeout_seconds,
    )

register_management_tools(mcp, session, READ_ONLY, CHANGE_STATE)


def main() -> None:
    parser = argparse.ArgumentParser(description="Oxygen Not Included MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=os.environ.get("ONI_MCP_TRANSPORT", "stdio"),
    )
    parser.add_argument("--host", default=os.environ.get("ONI_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ONI_MCP_PORT", "8766")))
    parser.add_argument("--path", default=os.environ.get("ONI_MCP_PATH", "/mcp"))
    parser.add_argument("--allowed-hosts", default=os.environ.get("ONI_MCP_ALLOWED_HOSTS", ""))
    args = parser.parse_args()
    if args.transport == "streamable-http":
        allowed = ["127.0.0.1:*", "localhost:*", f"{args.host}:*"]
        for item in args.allowed_hosts.split(","):
            host_entry = item.strip()
            if host_entry and host_entry not in allowed:
                allowed.append(host_entry)
        mcp.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            streamable_http_path=args.path,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=allowed,
            ),
        )
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
