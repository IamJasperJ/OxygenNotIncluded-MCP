from copy import deepcopy

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.observation import find_build_locations, inspect_area, observe


async def test_observe_auto_focus_and_read_only_state():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.dig({"cells": [[23, 20]]})
        before = deepcopy(game.dig_orders)
        result = await observe(client)
        area = result["map"]
        pod = result["summary"]["printing_pod"]
        assert area["x"] <= pod["x"] < area["x"] + area["w"]
        assert area["y"] <= pod["y"] < area["y"] + area["h"]
        assert result["orders"]["counts"]["dig"] == 1
        assert game.paused and game.dig_orders == before


async def test_observe_clips_to_active_world_and_filters_dupe_focus():
    game = MockGame()
    game.active_world = {"id": 1, "x": 0, "y": 0, "w": 10, "h": 8}
    game.printing_pods = []
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        result = await observe(client)
        assert {key: result["map"][key] for key in ("x", "y", "w", "h")} == {
            "x": 0, "y": 0, "w": 10, "h": 8,
        }
        result = await observe(client, x=9, y=7)
        assert result["map"]["w"] == result["map"]["h"] == 1
        with pytest.raises(ValueError):
            await observe(client, x=11, y=7)


async def test_observe_handles_m0_capabilities():
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        client.hello["capabilities"].remove("orders.list")
        assert (await observe(client))["orders"] is None


async def test_inspect_area_order_duplicates_unexplored_and_prevalidation():
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        result = await inspect_area(client, {"cells": [[32, 22], [0, 0], [32, 22]]})
        assert result["cells"] == [await client.inspect(32, 22), await client.inspect(0, 0)]
        assert result["count"] == 2
        await client.stats(reset=True)
        with pytest.raises(ValueError):
            await inspect_area(client, {"cells": [[32, 22], [-1, 0]]})
        assert "world.inspect" not in (await client.stats())["methods"]


@pytest.mark.parametrize("area", [
    {"rect": {"x": 0, "y": 0, "w": 65, "h": 1}},
    {"rect": {"x": 0, "y": 0, "w": True, "h": 1}},
    {"cells": []}, {"cells": [[1, 2, 3]]}, {"cells": [[False, 2]]},
    {"rect": {}, "cells": [[1, 2]]},
])
async def test_invalid_inspection_area_sends_no_reads(area):
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        await client.stats(reset=True)
        with pytest.raises(ValueError):
            await inspect_area(client, area)
        assert (await client.stats())["methods"] == {}


async def test_search_dry_runs_early_stop_and_rejections():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        result = await find_build_locations(
            client, "Outhouse", {"cells": [[24, 22], [29, 22], [30, 22]]}, limit=1,
        )
        assert result["checked"] == 2 and result["remaining"] == 1
        assert len(result["rejected"]) == len(result["candidates"]) == 1
        candidate = result["candidates"][0]
        assert (candidate["x"], candidate["y"]) == (29, 22)
        assert candidate["result"]["dry_run"]
        assert not game.building_orders and game.paused


async def test_search_continues_past_footprint_bounds_error():
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        result = await find_build_locations(
            client, "Outhouse", {"cells": [[63, 47], [29, 22]]},
        )
        assert result["checked"] == 2 and len(result["candidates"]) == 1
        assert result["rejected"][0]["error"]["code"] == -32001


async def test_search_batches_single_cell_buildings():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        area = {"rect": {"x": 24, "y": 18, "w": 8, "h": 8}}
        await client.stats(reset=True)
        result = await find_build_locations(client, "Ladder", area, limit=64)
        assert result["checked"] == 64 and result["remaining"] == 0 and result["batched"]
        methods = (await client.stats())["methods"]
        assert methods["orders.preview_many"]["count"] == 1 and "orders.build" not in methods
        for entry in result["candidates"] + result["rejected"]:
            result_one = await client.build("Ladder", x=entry["x"], y=entry["y"], dry_run=True)
            assert entry["result"] == result_one
        # Legacy fallback when connecting to an older mod without orders.preview_many.
        client.hello["capabilities"].remove("orders.preview_many")
        await client.stats(reset=True)
        legacy = await find_build_locations(client, "Ladder", area, limit=64)
        assert legacy["checked"] == 64 and legacy["remaining"] == 0 and legacy["batched"]
        assert (await client.stats())["methods"]["orders.build"]["count"] == 2
        assert not game.building_orders and game.paused
