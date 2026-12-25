"""M2 integration tests through the independent mock bridge."""

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_buildings import Structure
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.protocol import BridgeError, MANAGEMENT_METHODS, UNKNOWN_ENTITY, STATE_UNAVAILABLE


async def test_world_inventory_and_native_batch_reads():
    game = MockGame()
    game.paused = True
    game.active_world = dict(id=0, x=0, y=0, w=48, h=48)
    game.management.worlds[1] = dict(id=1, name="另一星体", x=48, y=0, w=16, h=48, is_module_interior=False)
    game.material_stock[1] = {"SandStone": 80}
    game.management.accessible_stock[1] = {"SandStone": 20}
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        assert set(MANAGEMENT_METHODS) <= set(client.hello["capabilities"])
        worlds = await m.list_worlds()
        assert [w["id"] for w in worlds["worlds"]] == [0, 1]
        other = await m.list_resources(world_id=1, tags=["SandStone"])
        assert other["items"] == [{"id": "SandStone", "name": "砂岩", "total_kg": 80, "accessible_kg": 20}]
        assert (await m.list_worlds())["active_world_id"] == 0
        game.management.inventory_ready[1] = False
        assert (await m.list_resources(1, tags=["SandStone"]))["items"][0]["total_kg"] is None
        assert (await m.select_world(1))["active_world_id"] == 1
        assert (await client.get_summary())["active_world"]["id"] == 1
        assert (await m.list_duplicants(world_id=1))["total"] == 0
        await m.select_world(0)
        rect = dict(x=23, y=20, w=4, h=3)
        await client.stats(reset=True)
        snapshot = await m.read_snapshot(rect, ["base", "oxygen", "temperature"])
        assert [a["overlay"] for a in snapshot["maps"]] == ["base", "oxygen", "temperature"]
        assert snapshot["summary"] == await client.get_summary()
        for area in snapshot["maps"]:
            assert area == await client.view_area(**rect, overlay=area["overlay"])
        stat = await client.stats()
        assert stat["methods"]["world.snapshot"]["count"] == 1
        cells = await m.inspect_many({"cells": [[32, 22], [0, 0], [32, 22]]})
        assert cells["count"] == 2
        assert cells["cells"] == [await client.inspect(32, 22), await client.inspect(0, 0)]


async def test_building_instances_storage_and_assignment():
    game = MockGame()
    game.paused = True
    game.completed_structures.update({Structure("Cot", 24, 22, 2, 1), Structure("StorageLocker", 24, 25, 1, 2)})
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        cot = (await m.list_building_instances(query="Cot"))["items"][0]
        assert cot["can_assign"] and cot["w"] == 2
        id = cot["instance_id"]
        assert (await m.set_building_priority(id, 8))["priority"] == 8
        assert (await m.assign_building(id, 1001))["assigned_duplicant_id"] == 1001
        assert (await m.inspect_building_instance(id))["assigned_duplicant_id"] == 1001
        assert (await m.assign_building(id, None))["assigned_duplicant_id"] is None
        store = (await m.list_building_instances(query="StorageLocker"))["items"][0]
        detail = await m.inspect_building_instance(store["instance_id"])
        assert detail["storages"][0]["can_set_only_fetch_marked"]
        await m.set_storage_policy(store["instance_id"], 0, True)
        assert (await m.inspect_building_instance(store["instance_id"]))["storages"][0]["only_fetch_marked"]
        full = await m.list_building_instances(limit=1)
        next_page = await m.list_building_instances(limit=1, offset=1)
        assert full["truncated"] and full["total"] == next_page["total"]
        assert full["items"][0]["instance_id"] != next_page["items"][0]["instance_id"]
        assert (await m.list_building_instances(query="Cot"))["items"][0]["instance_id"] == id
        game.completed_structures.clear()
        with pytest.raises(BridgeError) as exc:
            await m.inspect_building_instance(id)
        assert exc.value.code == UNKNOWN_ENTITY


async def test_research_queue_progress_unlocks_and_cancel():
    game = MockGame()
    game.completed_structures.add(Structure("ResearchCenter", 24, 22, 2, 2))
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        availability = await m.list_research(only_available=True)
        assert "PowerRegulation" not in {row["id"] for row in availability["items"]}
        assert not (await client.get_building("HydrogenGenerator"))["available"]
        chosen = await m.select_research("PowerRegulation", clear_queue=True)
        assert chosen["queue"] == ["BasicResearch", "PowerRegulation"]
        assert (await client.get_summary())["research"]["active"] == "BasicResearch"
        await client.pause()
        game.advance(60)
        assert (await client.get_summary())["research"]["progress_pct"] == 0
        await client.resume()
        game.advance(100)
        assert (await client.get_summary())["research"]["active"] == "PowerRegulation"
        game.advance(100)
        assert (await client.get_building("HydrogenGenerator"))["available"]
        assert (await m.list_research(query="PowerRegulation"))["items"][0]["completed"]
        await m.select_research("Agriculture")
        assert (await m.cancel_research("Agriculture"))["queue"] == []


async def test_duplicants_skills_work_priorities_and_food():
    game = MockGame()
    game.management.disabled_groups[1001] = {"Cooking"}
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        listing = await m.list_duplicants()
        assert listing["world_id"] is None and listing["total"] == 3
        info = await m.inspect_duplicant(1001)
        assert info["traits"] and info["attributes"] and info["needs"]["radiation_pct"] == 0
        assert info["body"]["disease_count"] == 0
        assert await m.set_work_priority(1001, "Digging", 5) == dict(duplicant_id=1001, chore_group_id="Digging", priority=5)
        with pytest.raises(BridgeError) as exc:
            await m.set_work_priority(1001, "Cooking", 2)
        assert exc.value.data == {"reason": "work_disabled"}
        with pytest.raises(BridgeError) as exc:
            await m.learn_skill(1001, "Digging2")
        assert exc.value.data == {"reason": "skill_unavailable"}
        assert (await m.learn_skill(1001, "Digging1"))["available_skill_points"] == 1
        assert (await m.learn_skill(1001, "Digging1"))["available_skill_points"] == 1
        assert (await m.learn_skill(1001, "Digging2"))["available_skill_points"] == 0
        assert not (await m.set_food_permission(1001, "MushBar", False))["allowed"]
        assert "MushBar" in (await m.inspect_duplicant(1001))["forbidden_foods"]
        await m.set_food_permission(1001, "MushBar", True)
        assert not (await m.inspect_duplicant(1001))["forbidden_foods"]


async def test_environment_power_utilities_and_cleanup():
    game = MockGame()
    game.completed_structures.update({Structure("ManualGenerator", 24, 25, 2, 2), Structure("GasConduit", 25, 23)})
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        rooms = await m.list_rooms()
        assert rooms["items"][0]["environment"]["liquid_cells"] > 0
        power = await m.list_power()
        assert any(item["generator"] and item["generator"]["rated_w"] == 400 for item in power["items"])
        assert any(item["wire"] and item["wire"]["connections"] == 3 for item in power["items"])
        util = await m.inspect_utilities({"cells": [[26,24], [25,23], [0,0]]})
        assert util["cells"][0]["utilities"][0]["kind"] == "wire"
        assert any(u["kind"] == "gas" for u in util["cells"][1]["utilities"])
        assert util["cells"][2] == dict(x=0,y=0,explored=False)
        tasks = await m.list_cleanup()
        sweep = next(row for row in tasks["items"] if row["kind"] == "sweep")
        harvest = next(row for row in tasks["items"] if row["kind"] == "harvest")
        assert (await m.set_cleanup("sweep", sweep["instance_id"], True, 8))["priority"] == 8
        assert not (await m.set_cleanup("sweep", sweep["instance_id"], False))["marked"]
        assert (await m.set_cleanup("harvest", harvest["instance_id"], True))["marked"]
        area = {"cells": [[25,18], [26,18], [0,0], [24,20]]}
        result = await m.mop(area)
        assert result["affected"] == 2 and result["reasons"] == {"unexplored": 1, "invalid_location": 1}
        assert (await m.inspect_mop({"cells": [[25,18]]}))["cells"][0]["marked"]
        assert (await m.mop({"cells": [[25,18]]}, marked=False))["affected"] == 1
        game.advance(10)
        assert (await client.inspect(26,18))["state"] == "gas"
        assert not (await m.inspect_mop({"cells": [[26,18]]}))["cells"][0]["marked"]


async def test_schedules_and_printing_lifecycle():
    game = MockGame()
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        initial = (await m.list_schedules())["schedules"][0]
        copy = await m.duplicate_schedule(initial["index"], initial["name"], "夜班")
        assert copy["name"] == "夜班"
        assert (await m.assign_schedule(copy["schedule_index"], "夜班", 1002))["schedule_index"] == 1
        assert (await m.list_schedules())["schedules"][1]["duplicant_ids"] == [1002]
        with pytest.raises(BridgeError) as exc:
            await m.assign_schedule(1, "过时名称", 1002)
        assert exc.value.data == {"reason": "schedule_changed"}
        assert not (await m.printing_status())["available"]
        with pytest.raises(BridgeError) as exc:
            await m.open_printing()
        assert exc.value.code == STATE_UNAVAILABLE
        game.management.printing_remaining = 0
        opened = await m.open_printing()
        option = opened["options"][0]["option_id"]
        game.management.open_printing()
        with pytest.raises(BridgeError) as exc:
            await m.choose_duplicant(option)
        assert exc.value.code == UNKNOWN_ENTITY
        current = await m.printing_status()
        assert (await m.choose_duplicant(current["options"][0]["option_id"]))["accepted"]
        assert (await m.list_duplicants())["total"] == 4
        assert not (await m.printing_status())["available"]
        game.management.printing_remaining = 0
        assert not (await m.reject_printing())["available"]


@pytest.mark.parametrize(("method", "params", "code", "field"), [
    ("world.select", {"world_id": 999}, -32007, "world_id"),
    ("resources.list", {"world_id": 999, "limit": 0}, -32602, "limit"),
    ("world.snapshot", {"rect": {"x": -1,"y": 0,"w": 100,"h":100}, "overlays": ["base","base"]}, -32602, "overlays"),
    ("world.snapshot", {"rect": {"x": -1,"y": 0,"w": 100,"h":100}}, -32002, None),
    ("world.inspect_many", {"area": {"rect":{"x":0,"y":0,"w":13,"h":10}}}, -32002, None),
    ("utilities.inspect", {"area":{"cells":[[-1,0]]}}, -32001, None),
    ("buildings.assign", {"instance_id": 30}, -32602, "duplicant_id"),
    ("duplicants.set_work_priority", {"duplicant_id":999,"chore_group_id":"Digging","priority":6}, -32602, "priority"),
    ("duplicants.learn_skill", {"duplicant_id":1001,"skill_id":"missing"}, -32007, "skill_id"),
    ("research.select", {"tech_id":"missing"}, -32007, "tech_id"),
    ("cleanup.set", {"instance_id":3001,"kind":"invalid","marked":True}, -32602, "kind"),
    ("schedules.duplicate", {"schedule_index":10,"expected_name":"x"}, -32007, "schedule_index"),
])
async def test_management_error_precedence(method, params, code, field):
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        with pytest.raises(BridgeError) as exc:
            await client.call(method, params)
        assert exc.value.code == code
        if field is not None:
            assert exc.value.data["field"] == field
        assert (await client.get_summary())["colony_name"]


async def test_utility_path_creates_pending_orders_and_connections():
    game = MockGame()
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        cells = [[24,25], [25,25], [25,26]]
        result = await m.build_utility_path("GasConduit", cells, priority=8)
        assert result["placed"] == 3 and not result["unexpected"]
        assert (await client.list_orders())["counts"]["build"] == 3
        assert (await m.build_utility_path("GasConduit", cells))["already_present"] == 3
        game.advance(10)
        inspected = await m.inspect_utilities({"cells": cells})
        assert [item["utilities"][0]["connections"] for item in inspected["cells"]] == [2, 5, 8]
        with pytest.raises(BridgeError) as exc:
            await m.build_utility_path("GasConduit", [[25,25],[26,26]])
        assert exc.value.code == -32602
        with pytest.raises(BridgeError) as exc:
            await m.build_utility_path("GasConduit", [[23,17],[22,17]])
        assert exc.value.code == -32008


async def test_management_events_and_native_observation_efficiency():
    from oni_ai.observation import observe, inspect_area

    game = MockGame()
    game.paused = True
    game.active_world = dict(id=0, x=0, y=0, w=48, h=48)
    game.management.worlds[1] = dict(id=1, name="另一星体", x=48, y=0, w=16, h=48, is_module_interior=False)
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.subscribe(["event.world_changed", "event.research_changed", "event.printing_ready"])
        await client.management.select_world(1)
        event = await client.next_event(1)
        assert event["method"] == "event.world_changed"
        assert event["params"]["world_id"] == 1 and event["params"]["previous_world_id"] == 0
        await client.management.select_world(0)
        assert (await client.next_event(1))["method"] == "event.world_changed"
        await client.management.select_research("BasicResearch")
        game.poll_diagnostics()
        assert (await client.next_event(1))["params"]["active"] == "BasicResearch"
        game.management.printing_remaining = 0
        game.poll_diagnostics()
        assert (await client.next_event(1))["method"] == "event.printing_ready"
        await client.stats(reset=True)
        assert (await observe(client))["same_frame"]
        result = await inspect_area(client, {"rect": {"x": 24, "y": 20, "w": 8, "h": 8}})
        assert result["count"] == 64
        stats = await client.stats()
        assert stats["methods"]["world.snapshot"]["count"] == 1
        assert stats["methods"]["world.inspect_many"]["count"] == 1
        assert "world.inspect" not in stats["methods"]


async def test_duplicant_reachability_respects_visibility_and_forced_unreachable():
    game = MockGame()
    game.set_unreachable(24, 20)
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        rows = (await client.management.duplicant_reachability(1001, {"cells": [[24,20], [25,20], [0,0]]}))["cells"]
        assert rows[0]["reachable"] is False and rows[0]["navigation_cost"] is None
        assert rows[1]["reachable"] and rows[1]["navigation_cost"] >= 0
        assert rows[2] == dict(x=0,y=0,explored=False)


async def test_oversize_response_preserves_connection():
    game = MockGame()
    game.duplicants[0]["name"] = "A" * (1024 * 1024)
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        with pytest.raises(BridgeError) as exc:
            await client.management.list_duplicants()
        assert exc.value.code == -32002
        assert client.connected
        game.duplicants[0]["name"] = "Meep"
        assert (await client.management.list_duplicants())["total"] == 3
