"""M4 end-to-end tests: batch preview_many, planting/auto-harvest, generic building controls, duplicant move_to, camera focus, and P0/P1 sync."""

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.map_query import scan_map
from oni_ai.mcp_guide import OPERATING_GUIDE
from oni_ai.mcp_server import mcp
from oni_ai.mcp_session import CHANGE_METHODS, bridge_error_text
from oni_ai.mock_buildings import Structure
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.observation import find_build_locations, observe
from oni_ai.planning import execute_plan
from oni_ai.protocol import (
    INVALID_PARAMS,
    STATE_UNAVAILABLE,
    UNKNOWN_ENTITY,
    UNSUPPORTED_BUILDING,
    BridgeError,
)


async def test_batch_preview_many_accelerates_multi_cell_find_build_locations():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.stats(reset=True)
        found = await find_build_locations(
            client, "Outhouse", {"rect": {"x": 28, "y": 22, "w": 8, "h": 1}}, limit=5,
        )
        assert found["batched"] is True
        assert len(found["candidates"]) >= 1
        stats = await client.stats()
        # Non-1x1 building search used a single orders.preview_many call instead of N orders.build calls.
        assert stats["methods"]["orders.preview_many"]["count"] == 1
        assert "orders.build" not in stats["methods"]


async def test_planting_and_auto_harvest_and_controls():
    game = MockGame()
    game.paused = True
    game.completed_structures.update({
        Structure("PlanterBox", 28, 22, 1, 1),
        Structure("BatterySmart", 29, 22, 2, 2),
        Structure("LogicTemperatureSensor", 31, 23, 1, 1),
        Structure("StorageLocker", 32, 22, 1, 2),
        Structure("GasValve", 33, 22, 1, 2),
        Structure("LogicSwitch", 34, 23, 1, 1),
        Structure("Cot", 35, 22, 2, 1),
    })
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        items = {row["id"]: row["instance_id"] for row in (await m.list_building_instances())["items"]}

        # Planting
        p_info = await m.inspect_building_instance(items["PlanterBox"])
        assert p_info["plantable"]["available_seeds"][0]["id"] == "BasicSingleHarvestPlantSeed"
        planted = await m.set_planting(items["PlanterBox"], "BasicSingleHarvestPlantSeed")
        assert planted["requested_seed_id"] == "BasicSingleHarvestPlantSeed"
        with pytest.raises(BridgeError) as exc:
            await m.set_planting(items["PlanterBox"], "UnknownSeed")
        assert exc.value.code == UNKNOWN_ENTITY
        with pytest.raises(BridgeError) as exc:
            await m.set_planting(items["Cot"], "BasicSingleHarvestPlantSeed")
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "not_plantable"}
        cleared = await m.set_planting(items["PlanterBox"], None)
        assert cleared["requested_seed_id"] is None

        # Cleanup harvest auto_harvest toggle
        harvest_item = await m.set_cleanup("harvest", 3002, False, auto_harvest=False)
        assert harvest_item["auto_harvest"] is False
        with pytest.raises(BridgeError) as exc:
            await m.set_cleanup("sweep", 3001, False, auto_harvest=False)
        assert exc.value.code == INVALID_PARAMS

        # Generic controls
        r_batt = await m.set_building_control(items["BatterySmart"], "activation_range", activate=15, deactivate=90)
        assert r_batt["controls"]["activation_range"]["activate"] == 15.0
        assert r_batt["controls"]["activation_range"]["deactivate"] == 90.0

        r_temp = await m.set_building_control(
            items["LogicTemperatureSensor"], "threshold", threshold=30.5, activate_above=False,
        )
        assert r_temp["controls"]["threshold"]["threshold"] == 30.5
        assert r_temp["controls"]["threshold"]["activate_above"] is False

        r_cap = await m.set_building_control(items["StorageLocker"], "capacity", max_capacity=5000)
        assert r_cap["controls"]["capacity"]["max_capacity"] == 5000.0

        r_valve = await m.set_building_control(items["GasValve"], "valve", flow_kg_s=0.25)
        assert r_valve["controls"]["valve"]["desired_flow_kg_s"] == 0.25

        r_sw = await m.set_building_control(items["LogicSwitch"], "switch", on=True)
        assert r_sw["controls"]["switch_on"] is True

        with pytest.raises(BridgeError) as exc:
            await m.set_building_control(items["Cot"], "switch", on=True)
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "control_unavailable"}


async def test_move_to_camera_compact_attributes_and_new_overlays():
    game = MockGame()
    game.paused = True
    game.cell_diseases[(28, 22)] = ("FoodPoisoning", 1000)
    game.cell_radiation[(29, 22)] = 80.0
    game.completed_structures.add(Structure("PlanterBox", 30, 22, 1, 1))
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        m = client.management
        # Duplicant compact vs full attributes
        compact = await m.inspect_duplicant(1001)
        full = await m.inspect_duplicant(1001, include_internal_attributes=True)
        assert len(full["attributes"]) > len(compact["attributes"])

        # Move duplicant
        moved = await m.move_duplicant_to(1001, 26, 22)
        assert moved == {"duplicant_id": 1001, "x": 26, "y": 22}
        with pytest.raises(BridgeError) as exc:
            await m.move_duplicant_to(1001, 0, 0)
        assert exc.value.code == STATE_UNAVAILABLE and exc.value.data == {"reason": "unreachable"}

        # Camera focus
        cam = await m.focus_camera(30, 24, zoom=12.0)
        assert cam == {"x": 30, "y": 24, "world_id": 0, "orthographic_size": 12.0}

        # Observe & scan_map with disease/radiation overlays
        obs_d = await observe(client, overlay="disease", w=10, h=5)
        assert obs_d["map"]["overlay"] == "disease"
        scan_r = await scan_map(client, {"x": 27, "y": 22, "w": 4, "h": 1}, symbols="2", overlay="radiation")
        assert scan_r["matched_cells"] == 1

        # execute_plan with M4 steps
        pbox_id = (await m.list_building_instances(query="PlanterBox"))["items"][0]["instance_id"]
        plan = await execute_plan(client, [
            {"action": "set_planting", "params": {"instance_id": pbox_id, "seed_id": "BasicSingleHarvestPlantSeed"}},
            {"action": "move_duplicant_to", "params": {"duplicant_id": 1001, "x": 27, "y": 22}},
        ])
        assert plan["reason"] == "completed" and len(plan["results"]) == 2

    # P0 guide and session checks
    assert "set_planting" in OPERATING_GUIDE and "set_building_control" in OPERATING_GUIDE
    assert "build_utility_path" in bridge_error_text(BridgeError(UNSUPPORTED_BUILDING, "暂不支持管线"))
    assert {"buildings.set_planting", "buildings.set_control", "duplicants.move_to", "camera.focus"} <= CHANGE_METHODS
    tools = {tool.name for tool in await mcp.list_tools()}
    assert {"set_planting", "set_building_control", "move_duplicant_to", "focus_camera"} <= tools
