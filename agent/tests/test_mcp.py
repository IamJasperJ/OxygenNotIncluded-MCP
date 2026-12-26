import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters
from oni_ai.mock_game import MockBridgeServer

ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def session(port):
    params = StdioServerParameters(command=sys.executable, args=["-m", "oni_ai.mcp_server"],
        cwd=str(ROOT), env={"PYTHONPATH": str(ROOT / "agent"), "ONI_BRIDGE_PORT": str(port)})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            yield client


def text(result):
    assert not result.is_error
    return "\n".join(c.text for c in result.content if c.type == "text")


async def test_mcp_stdio_end_to_end():
    async with MockBridgeServer(port=0) as server:
        async with session(server.port) as client:
            tools = await client.list_tools()
            assert {t.name for t in tools.tools} == {
                "get_summary", "pause", "resume", "set_speed", "view_area", "inspect", "wait_for_event",
                "dig", "cancel_orders", "set_priority", "list_orders", "stats", "wait",
                "list_buildings", "get_building", "build", "deconstruct",
                "observe", "inspect_area", "find_build_locations", "get_capabilities",
                "scan_map", "observe_changes", "preview_builds", "execute_plan", "summarize_orders",
                "list_worlds", "select_world", "read_snapshot", "inspect_many", "list_resources", "list_building_instances", "inspect_building_instance", "set_building_priority", "assign_building", "set_building_enabled", "set_recipe_queue", "set_storage_filter", "set_element_filter", "set_planting", "set_building_control", "list_research", "select_research", "cancel_research", "list_duplicants", "inspect_duplicant", "set_work_priority", "learn_skill", "set_food_permission", "move_duplicant_to", "list_rooms", "list_power", "list_power_circuits", "inspect_utilities", "list_cleanup", "set_cleanup", "mop", "list_schedules", "assign_schedule", "duplicate_schedule", "set_schedule_blocks", "printing_status", "choose_duplicant", "choose_care_package", "reject_printing", "focus_camera", "set_storage_policy", "inspect_mop", "open_printing", "build_utility_path", "duplicant_reachability"
            }
            assert "模拟殖民地" in text(await client.call_tool("get_summary"))
            assert "true" in text(await client.call_tool("pause"))
            assert "3" in text(await client.call_tool("set_speed", {"speed": 3}))
            assert "false" in text(await client.call_tool("resume"))
            assert "图例" in text(await client.call_tool("view_area", dict(x=22, y=16, w=21, h=17)))
            assert "Headquarters" in text(await client.call_tool("inspect", dict(x=32, y=22)))
            timeout = json.loads(text(await client.call_tool(
                "wait_for_event", dict(events=["event.alert"], timeout_seconds=0.01)
            )))
            assert timeout == {"events": [], "dropped": 0, "timed_out": True}
            waiting = asyncio.create_task(client.call_tool(
                "wait_for_event", dict(events=["event.cycle_started"], timeout_seconds=2)
            ))
            async with asyncio.timeout(2):
                while not any("event.cycle_started" in s for s in server._clients.values()):
                    await asyncio.sleep(0.01)
            server.game.advance(200)
            assert "event.cycle_started" in text(await waiting)
            server.game.set_loaded(False)
            assert "载入存档" in text(await client.call_tool("get_summary"))
            server.game.set_loaded(True)
            for writer in tuple(server._clients):
                writer.close()
            await asyncio.sleep(0.02)
            assert "模拟殖民地" in text(await client.call_tool("get_summary"))


async def test_mcp_game_not_running_and_recovery():
    server = await MockBridgeServer(port=0).start()
    port = server.port
    await server.close()
    async with session(port) as client:
        result = text(await client.call_tool("get_summary"))
        assert "启动游戏并载入存档" in result and "oni_ai.mock_game" in result
        assert "Traceback" not in result
        async with MockBridgeServer(port=port):
            assert "模拟殖民地" in text(await client.call_tool("get_summary"))


async def test_mcp_m1a_tools_and_wait():
    async with MockBridgeServer(port=0) as server:
        async with session(server.port) as client:
            area = {"cells": [[23, 20], [23, 20], [23, 21]]}
            result = json.loads(text(await client.call_tool("dig", {"area": area, "priority": 7})))
            assert result["affected"] == 2
            result = json.loads(text(await client.call_tool("set_priority", {"area": area, "priority": 9})))
            assert result == {"affected": 2}
            server.game.set_unreachable(23, 20)
            listed = text(await client.call_tool("list_orders", {"limit": 1}))
            assert "dig=2" in listed and "truncated=true" in listed
            assert "(23,20) priority=9" in listed and "reachable=false" in listed and "够不着" in listed
            assert "dig (" not in text(await client.call_tool("list_orders", {"types": ["build", "deconstruct"]}))
            assert "-32602" in text(await client.call_tool("dig", {"area": area, "priority": 10}))
            assert "orders.dig" in text(await client.call_tool("stats", {"reset": True}))
            assert json.loads(text(await client.call_tool("stats")))["methods"] == {}
            cancelled = json.loads(text(await client.call_tool("cancel_orders", {
                "area": {"rect": {"x": 23, "y": 20, "w": 1, "h": 2}}, "types": ["dig"],
            })))
            assert cancelled == {"cancelled": {"dig": 2, "build": 0, "deconstruct": 0}}
            await client.call_tool("pause")
            paused = json.loads(text(await client.call_tool("wait")))
            assert paused["reason"] == "paused" and "游戏已暂停" in paused["message"]
            await client.call_tool("resume")
            assert "参数非法" in text(await client.call_tool("wait", {"real_timeout_seconds": 301}))
            assert json.loads(text(await client.call_tool("wait", {"until_orders_done": True})))["reason"] == "orders_done"
            await client.call_tool("dig", {"area": {"cells": [[23, 21]]}})
            await client.call_tool("stats", {"reset": True})
            waiting = asyncio.create_task(client.call_tool("wait", {"until_orders_done": True}))
            async with asyncio.timeout(2):
                while "orders.list" not in server.game._method_stats:
                    await asyncio.sleep(0.01)
            server.game.emit("event.cycle_started")
            server.game.advance(2)
            done = json.loads(text(await asyncio.wait_for(waiting, 3)))
            assert done["reason"] == "orders_done" and done["counts"]["dig"] == 0
            assert done["elapsed_game_seconds"] == 2
            buffered = json.loads(text(await client.call_tool("wait_for_event", {
                "events": ["event.cycle_started"], "timeout_seconds": 0,
            })))
            assert len(buffered["events"]) == 1


async def test_mcp_building_tools():
    async with MockBridgeServer(port=0) as server, session(server.port) as client:
        assert "Outhouse" in text(await client.call_tool("list_buildings", {"query": "厕所"}))
        assert "mass_kg" in text(await client.call_tool("get_building", {"id": "Outhouse"}))
        args = {"building": "Ladder", "area": {"cells": [[24, 20], [25, 20]]}}
        dry = json.loads(text(await client.call_tool("build", {**args, "dry_run": True})))
        assert dry["placed"] == 2 and dry["dry_run"]
        assert json.loads(text(await client.call_tool("build", args)))["placed"] == 2
        assert "build Ladder (24,20)" in text(await client.call_tool("list_orders"))
        area = {"cells": [[26, 24]]}
        removal = await client.call_tool("deconstruct", {"area": area, "include_utilities": True})
        assert json.loads(text(removal))["affected"] == 2


async def test_observation_workflows_stdio():
    async with MockBridgeServer(port=0) as server, session(server.port) as client:
        await client.call_tool("pause")
        overview = text(await client.call_tool("observe"))
        assert "模拟殖民地" in overview and "图例" in overview and "待办统计" in overview
        inspected = json.loads(text(await client.call_tool("inspect_area", {
            "area": {"cells": [[32, 22], [32, 22], [0, 0]]},
        })))
        assert inspected["count"] == 2
        assert inspected["cells"][1] == {"x": 0, "y": 0, "explored": False}
        search = json.loads(text(await client.call_tool("find_build_locations", {
            "building": "Outhouse", "area": {"cells": [[29, 22]]},
        })))
        assert search["candidates"][0]["result"]["placed"] == 1
        assert server.game.paused and not server.game.building_orders
        assert "参数非法" in text(await client.call_tool("observe", {"x": 0}))
        assert "参数非法" in text(await client.call_tool("inspect_area", {
            "area": {"rect": {"x": 0, "y": 0, "w": 65, "h": 1}},
        }))


async def test_tool_annotations_and_operating_guide_without_game():
    async with session(0) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        read_only = {
            "observe", "inspect_area", "find_build_locations", "get_summary",
            "view_area", "inspect", "list_buildings", "get_building", "list_orders",
            "get_capabilities", "scan_map", "observe_changes", "preview_builds", "summarize_orders",
            "list_worlds", "read_snapshot", "inspect_many", "list_resources", "list_building_instances", "inspect_building_instance", "list_research", "list_duplicants", "inspect_duplicant", "list_rooms", "list_power", "list_power_circuits", "inspect_utilities", "list_cleanup", "list_schedules", "printing_status", "inspect_mop", "duplicant_reachability",
        }
        for name, tool in tools.items():
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint == (name in read_only)
            assert tool.annotations.open_world_hint is False
        for name in ("dig", "build", "deconstruct", "cancel_orders", "wait_for_event", "stats"):
            assert tools[name].annotations.destructive_hint is True
            assert tools[name].annotations.idempotent_hint is False
        resources = await client.list_resources()
        assert "oni://guide/operations" in {str(resource.uri) for resource in resources.resources}
        guide = await client.read_resource("oni://guide/operations")
        content = "\n".join(item.text for item in guide.contents if hasattr(item, "text"))
        assert "600 游戏秒" in content and "跨帧" in content and "响应未收到" in content


async def test_observe_highlights_scope_and_incomplete_orders():
    async with MockBridgeServer(port=0) as server, session(server.port) as client:
        await client.call_tool("pause")
        await client.call_tool("dig", {"area": {"cells": [[23, 20], [23, 21]]}})
        server.game.set_unreachable(23, 20)
        overview = text(await client.call_tool("observe", {"order_limit": 1}))
        assert "游戏已暂停" in overview and "当前警报" in overview
        assert "当前星体 id=0" in overview and "复制人状态" in overview
        assert "挖掘不可达 1 项" in overview and "待办列表已截断" in overview
        assert "够不着" in overview
        failure = text(await client.call_tool("get_building", {"id": "does_not_exist"}))
        assert "-32004" in failure and "list_buildings" in failure


async def test_advanced_workflows_stdio():
    async with MockBridgeServer(port=0) as server, session(server.port) as client:
        async def call(name, args=None):
            return json.loads(text(await client.call_tool(name, args or {})))

        capability = await call("get_capabilities")
        assert capability["bridge"]["in_game"] and capability["missing_methods"] == []
        await client.call_tool("pause")
        initial = await call("observe_changes")
        assert initial["mode"] == "full"
        scan = await call("scan_map", {"rect": {"x": 23, "y": 20, "w": 1, "h": 2}, "symbols": "#"})
        assert scan["matched_cells"] == 2
        preview = await call("preview_builds", {"sites": [{"building": "Outhouse", "x": 29, "y": 22}]})
        assert preview["sites"][0]["result"]["placed"] == 1
        plan = await call("execute_plan", {"steps": [
            {"action": "dig", "params": {"area": {"cells": [[23, 20], [23, 21]]}}},
            {"action": "set_priority", "params": {"area": {"cells": [[23, 20]]}, "priority": 9}},
        ], "expected_world_id": 0})
        assert plan["reason"] == "completed" and len(plan["results"]) == 2
        server.game.set_unreachable(23, 20)
        report = await call("summarize_orders", {"sample_limit": 1})
        assert report["counts"]["dig"] == 2 and report["sample_truncated"]
        assert report["unreachable_dig_count"] == 1
        assert report["status_groups"][0]["examples"][0]["priority"] == 9
        delta = await call("observe_changes", {"since": initial["snapshot_id"]})
        assert delta["mode"] == "delta" and delta["changes"]["orders_changed"]
        server.game.set_loaded(False)
        assert not (await call("get_capabilities"))["bridge"]["in_game"]



async def test_mcp_management_tools_end_to_end():
    async with MockBridgeServer(port=0) as server, session(server.port) as client:
        async def call(name, args=None):
            return json.loads(text(await client.call_tool(name, args or {})))

        assert (await call("get_capabilities"))["bridge"]["server_version"] == "0.4.0"
        assert (await call("list_worlds"))["active_world_id"] == 0
        stock = await call("list_resources", {"tags": ["SandStone"]})
        assert stock["items"][0]["total_kg"] > 0
        dupes = await call("list_duplicants")
        dupe = await call("inspect_duplicant", {"duplicant_id": dupes["items"][0]["id"]})
        assert dupe["work_priorities"]
        result = await call("execute_plan", {"steps": [
            {"action": "set_work_priority", "params": {"duplicant_id": dupe["id"], "chore_group_id": "Digging", "priority": 5}},
            {"action": "select_research", "params": {"tech_id": "BasicResearch"}},
            {"action": "build_utility_path", "params": {"building": "GasConduit", "cells": [[24,25],[25,25]]}},
        ]})
        assert result["reason"] == "completed"
        assert (await call("list_research"))["active"] == "BasicResearch"
        assert (await call("inspect_duplicant", {"duplicant_id": dupe["id"]}))["work_priorities"]
        snap = await call("read_snapshot", {"rect": {"x": 24, "y": 25, "w": 2, "h": 2}, "overlays": ["base", "oxygen"]})
        assert len(snap["maps"]) == 2 and snap["orders"]["counts"]["build"] == 2
        assert (await call("inspect_many", {"area": {"cells": [[24,25],[25,25]]}}))["count"] == 2
        assert (await call("list_cleanup"))["total"] > 0
        assert (await call("list_schedules"))["schedules"]
        assert not (await call("printing_status"))["available"]
