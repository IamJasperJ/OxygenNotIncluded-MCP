"""M3 end-to-end tests: automation/solid conduits, device controls, circuits/flow, disease/radiation overlays, schedule blocks, care packages."""

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mcp_server import mcp
from oni_ai.mock_buildings import Structure
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.planning import execute_plan
from oni_ai.protocol import (
    INVALID_PARAMS,
    STATE_UNAVAILABLE,
    UNKNOWN_ENTITY,
    BridgeError,
)


async def test_automation_and_solid_conduit_paths_and_flow():
    game = MockGame()
    game.paused = True
    game.completed_structures.update({
        Structure("GasConduit", 28, 23),
        Structure("SolidConduit", 29, 23),
        Structure("LogicWire", 30, 23),
    })
    game.management.conduit_contents[("gas", 28, 23)] = {
        "element": "Oxygen", "mass_kg": 0.5, "temperature_c": 22.0, "disease_id": None, "disease_count": 0,
    }
    game.management.conduit_contents[("solid", 29, 23)] = {
        "id": "SandStone", "mass_kg": 20.0, "temperature_c": 25.0,
    }
    game.management.logic_signals[(30, 23)] = 1
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        logic_path = await m.build_utility_path("LogicWire", [[25, 24], [26, 24]])
        assert logic_path["placed"] == 2
        solid_path = await m.build_utility_path("SolidConduit", [[25, 25], [26, 25]])
        assert solid_path["placed"] == 2

        inspected = await m.inspect_utilities({"cells": [[28, 23], [29, 23], [30, 23]]})
        gas_u = inspected["cells"][0]["utilities"][0]
        solid_u = inspected["cells"][1]["utilities"][0]
        logic_u = inspected["cells"][2]["utilities"][0]
        assert gas_u["kind"] == "gas" and gas_u["contents"]["element"] == "Oxygen"
        assert solid_u["kind"] == "solid" and solid_u["contents"]["id"] == "SandStone"
        assert logic_u["kind"] == "logic" and logic_u["signal"] == 1


async def test_building_toggle_recipes_filters_and_circuits():
    game = MockGame()
    game.paused = True
    game.completed_structures.update({
        Structure("Wire", 25, 22),
        Structure("ManualGenerator", 26, 22, 2, 2),
        Structure("Battery", 28, 22, 1, 2),
        Structure("MicrobeMusher", 29, 22, 2, 3),
        Structure("StorageLocker", 31, 22, 1, 2),
        Structure("GasFilter", 34, 24, 3, 1),
        Structure("Cot", 35, 22, 2, 1),
    })
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        musher_id = (await m.list_building_instances(query="MicrobeMusher"))["items"][0]["instance_id"]
        locker_id = (await m.list_building_instances(query="StorageLocker"))["items"][0]["instance_id"]
        gfilter_id = (await m.list_building_instances(query="GasFilter"))["items"][0]["instance_id"]
        cot_id = (await m.list_building_instances(query="Cot"))["items"][0]["instance_id"]

        musher = await m.inspect_building_instance(musher_id)
        assert musher["enabled"] is True and musher["operational"] is True
        assert any(r["id"] == "MushBarRecipe" for r in musher["recipes"])

        assert (await m.set_building_enabled(musher_id, False))["enabled"] is False
        assert (await m.inspect_building_instance(musher_id))["enabled"] is False

        with pytest.raises(BridgeError) as exc:
            await m.set_building_enabled(cot_id, False)
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "not_toggleable"}

        assert (await m.set_recipe_queue(musher_id, "MushBarRecipe", 5))["queue_count"] == 5
        assert (await m.set_recipe_queue(musher_id, "MushBarRecipe", -1))["queue_count"] == -1
        with pytest.raises(BridgeError) as exc:
            await m.set_recipe_queue(musher_id, "LockedRecipe", 1)
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "recipe_locked"}
        with pytest.raises(BridgeError) as exc:
            await m.set_recipe_queue(musher_id, "NoSuchRecipe", 1)
        assert exc.value.code == UNKNOWN_ENTITY
        with pytest.raises(BridgeError) as exc:
            await m.set_recipe_queue(cot_id, "MushBarRecipe", 1)
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "no_recipes"}

        assert (await m.set_storage_filter(locker_id, ["SandStone", "Granite"]))["accepted_tags"] == ["Granite", "SandStone"]
        with pytest.raises(BridgeError) as exc:
            await m.set_storage_filter(cot_id, ["SandStone"])
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "no_filter"}

        assert (await m.set_element_filter(gfilter_id, "Oxygen"))["selected_tag"] == "Oxygen"
        with pytest.raises(BridgeError) as exc:
            await m.set_element_filter(gfilter_id, "NoSuchGas")
        assert exc.value.code == UNKNOWN_ENTITY

        circuits = await m.list_power_circuits()
        assert len(circuits["circuits"]) == 1
        c = circuits["circuits"][0]
        assert c["watts_generated"] == 400.0
        assert c["watts_used"] == 120.0  # musher disabled, GasFilter enabled
        assert c["watts_needed_when_active"] == 360.0
        assert c["battery_count"] == 1 and c["battery_min_pct"] == 100.0
        assert c["overloaded"] is False


async def test_disease_and_radiation_overlays_and_inspect():
    game = MockGame()
    game.paused = True
    game.cell_diseases[(28, 22)] = ("FoodPoisoning", 5000)
    game.cell_radiation[(29, 22)] = 125.0
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        c_dis = await client.inspect(28, 22)
        assert c_dis["disease_id"] == "FoodPoisoning" and c_dis["disease_count"] == 5000
        c_rad = await client.inspect(29, 22)
        assert c_rad["radiation_rads"] == 125.0

        disease_map = await client.view_area(27, 22, 4, 1, overlay="disease")
        assert disease_map["rows"] == [".4.."]
        rad_map = await client.view_area(27, 22, 4, 1, overlay="radiation")
        assert rad_map["rows"] == ["..3."]

        snap = await client.management.read_snapshot(
            {"x": 27, "y": 22, "w": 4, "h": 1},
            overlays=["base", "oxygen", "temperature", "disease", "radiation"],
        )
        assert [m["overlay"] for m in snap["maps"]] == ["base", "oxygen", "temperature", "disease", "radiation"]


async def test_schedule_blocks_and_care_package_and_plan():
    game = MockGame()
    game.paused = True
    game.completed_structures.add(Structure("MicrobeMusher", 29, 22, 2, 3))
    game.management.printing_remaining = 0.0
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        sched = (await m.list_schedules())["schedules"][0]
        new_blocks = ["Worktime"] * 16 + ["Hygene"] * 2 + ["Recreation"] * 3 + ["Sleep"] * 3
        updated = await m.set_schedule_blocks(0, sched["name"], new_blocks)
        assert updated["blocks"] == new_blocks
        with pytest.raises(BridgeError) as exc:
            await m.set_schedule_blocks(0, sched["name"], ["BadGroup"] * 24)
        assert exc.value.code == INVALID_PARAMS

        opened = await m.open_printing()
        assert len(opened["care_packages"]) == 1
        pkg = opened["care_packages"][0]
        before_stock = game.material_stock[0]["SandStone"]
        chosen = await m.choose_care_package(pkg["option_id"])
        assert chosen["accepted"] is True
        assert game.material_stock[0]["SandStone"] == before_stock + pkg["quantity"]

        musher_id = (await m.list_building_instances(query="MicrobeMusher"))["items"][0]["instance_id"]
        plan_res = await execute_plan(client, [
            {"action": "set_building_enabled", "params": {"instance_id": musher_id, "enabled": False}},
            {"action": "set_recipe_queue", "params": {"instance_id": musher_id, "recipe_id": "MushBarRecipe", "count": 2}},
            {"action": "set_schedule_blocks", "params": {
                "schedule_index": 0, "expected_name": sched["name"], "blocks": ["Worktime"] * 20 + ["Sleep"] * 4,
            }},
        ])
        assert plan_res["reason"] == "completed" and len(plan_res["results"]) == 3


async def test_mcp_exposes_m3_tools():
    tools = {tool.name for tool in await mcp.list_tools()}
    expected = {
        "set_building_enabled", "set_recipe_queue", "set_storage_filter",
        "set_element_filter", "list_power_circuits", "set_schedule_blocks",
        "choose_care_package",
    }
    assert expected <= tools
