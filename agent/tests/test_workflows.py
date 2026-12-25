"""Regression coverage for composed queries, plans and snapshots over the mock bridge."""

import asyncio
from copy import deepcopy

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.map_query import scan_map
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.planning import execute_plan, preview_builds
from oni_ai.snapshots import ObservationHistory


async def test_scan_map_reconstructs_matches_and_paginates():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        rect = {"x": 22, "y": 16, "w": 21, "h": 17}
        raw = await client.view_area(**rect)
        result = await scan_map(client, rect, "#?", limit=1000)
        expected = {(rect["x"] + dx, rect["y"] + rect["h"] - 1 - row)
                    for row, line in enumerate(raw["rows"]) for dx, ch in enumerate(line) if ch in "#?"}
        matches = {(run["x"] + dx, run["y"]) for run in result["matches"] for dx in range(run["w"])}
        assert matches == expected
        assert result["matched_cells"] == len(expected)
        assert sum(result["counts"].values()) == rect["w"] * rect["h"]
        first = await scan_map(client, rect, "#?", limit=1)
        second = await scan_map(client, rect, "#?", limit=1, offset=first["next_offset"])
        assert first["matches"] + second["matches"] == result["matches"][:2]
        assert game.paused


async def test_scan_map_tiles_beyond_wire_limit():
    # Override global dimensions without changing the protocol or introducing a game dependency.
    game = MockGame()
    game.width, game.height = 128, 64
    game.active_world = {"id": 0, "x": 0, "y": 0, "w": 128, "h": 64}
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.stats(reset=True)
        result = await scan_map(client, {"x": 0, "y": 0, "w": 128, "h": 64}, "?")
        assert sum(result["counts"].values()) == 8192
        assert (await client.stats())["methods"]["world.view_area"]["count"] == 2
        assert result["matched_cells"] == 8192 - len(game.explored_cells)


async def test_snapshot_delta_tracks_map_summary_and_orders():
    game = MockGame()
    game.paused = True
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.subscribe(["*"])
        history = ObservationHistory(capacity=2)
        initial = await history.capture(client)
        await client.dig({"cells": [[23, 20]]})
        delta = await history.capture(client, initial["snapshot_id"])
        assert delta["mode"] == "delta"
        changed = delta["changes"]
        assert changed["summary"] == {}
        assert [row["y"] for row in changed["map"]["rows"]] == [20]
        assert changed["orders_changed"] and changed["orders"]["counts"]["dig"] == 1
        unchanged = await history.capture(client, delta["snapshot_id"])
        assert not unchanged["changes"]["orders_changed"] and not unchanged["changes"]["map"]["rows"]
        expired = await history.capture(client, initial["snapshot_id"])
        assert expired["mode"] == "full" and expired["reason"] == "baseline_unavailable"
        game.set_loaded(False)
        game.set_loaded(True)
        await asyncio.sleep(0.01)
        reset = await history.capture(client, expired["snapshot_id"])
        assert reset["mode"] == "full" and reset["reason"] == "baseline_unavailable"


async def test_snapshot_world_change_does_not_reuse_old_coordinates():
    game = MockGame()
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        history = ObservationHistory()
        initial = await history.capture(client)
        game.active_world = {"id": 1, "x": 0, "y": 0, "w": 10, "h": 8}
        reset = await history.capture(client, initial["snapshot_id"])
        assert reset["mode"] == "full" and reset["reason"] == "world_changed"
        assert reset["observation"]["map"]["w"] == 10


async def test_preview_builds_totals_and_overlap_without_mutating():
    game = MockGame()
    game.paused = True
    game.material_stock[0]["SandStone"] = 250
    sites = [{"building": "Outhouse", "x": 29, "y": 22, "materials": ["SandStone"]}] * 2
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        before = deepcopy(game.material_stock)
        result = await preview_builds(client, sites)
        assert result["overlapping_sites"] == [[0, 1]]
        assert result["material_budget"] == [
            {"material": "SandStone", "required_kg": 400.0, "observed_kg": 250, "shortfall_kg": 150.0}
        ]
        assert (await client.stats())["methods"]["db.get_building"]["count"] == 1
        assert game.material_stock == before and not game.building_orders


async def test_plan_validation_prevents_partial_syntax_failure():
    game = MockGame()
    first = {"action": "dig", "params": {"area": {"cells": [[23, 20]]}}}
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        with pytest.raises(ValueError):
            await execute_plan(client, [first, {"action": "set_priority", "params": {"area": {"cells": [[23, 20]]}}}])
        assert not game.dig_orders
        result = await execute_plan(client, [first, {
            "action": "set_priority", "params": {"area": {"cells": [[23, 20]]}, "priority": 9}
        }], expected_world_id=0)
        assert result["reason"] == "completed" and not result["remaining"]
        assert game.dig_orders[(23, 20)]["priority"] == 9
        invalid = await execute_plan(client, [first], expected_world_id=1)
        assert invalid["reason"] == "session_changed" and invalid["remaining"] == [0]


async def test_plan_partial_progress_and_uncertain_failure():
    steps = [
        {"action": "dig", "params": {"area": {"cells": [[23, 20]]}}},
        {"action": "build", "params": {"building": "Unknown", "x": 29, "y": 22}},
        {"action": "dig", "params": {"area": {"cells": [[23, 21]]}}},
    ]
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        result = await execute_plan(client, steps)
        assert result["reason"] == "error" and result["remaining"] == [2]
        assert result["results"][1]["error"]["code"] == -32004
        assert set(server.game.dig_orders) == {(23, 20)}

        def fail(method, params):
            if method == "orders.build":
                raise RuntimeError("injected")

        server.before_handle = fail
        uncertain = await execute_plan(client, steps, stop_on_error=False)
        assert uncertain["reason"] == "uncertain" and uncertain["remaining"] == [2]
        assert uncertain["results"][1]["status"] == "uncertain"
        assert (23, 21) not in server.game.dig_orders


async def test_plan_continue_after_known_error_and_stop_after_partial():
    steps = [
        {"action": "build", "params": {"building": "Unknown", "x": 29, "y": 22}},
        {"action": "dig", "params": {"area": {"cells": [[23, 20], [0, 0]]}}},
        {"action": "dig", "params": {"area": {"cells": [[23, 21]]}}},
    ]
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        result = await execute_plan(client, steps, stop_on_error=False, stop_on_skipped=True)
        assert result["reason"] == "skipped" and result["remaining"] == [2]
        assert result["step_counts"]["partial"] == result["step_counts"]["error"] == 1
        result = await execute_plan(client, steps, stop_on_error=False)
        assert result["reason"] == "completed_with_issues" and not result["remaining"]


async def test_session_serializes_plan_with_other_mutations():
    from oni_ai.mcp_session import McpSession

    async with MockBridgeServer(port=0) as server:
        session = McpSession("127.0.0.1", server.port)
        calls = []
        server.before_handle = lambda method, params: calls.append(method)
        try:
            steps = [
                {"action": "dig", "params": {"area": {"cells": [[23, 20]]}}},
                {"action": "set_priority", "params": {"area": {"cells": [[23, 20]]}, "priority": 9}},
            ]
            plan = asyncio.create_task(session.run(lambda: execute_plan(session.client, steps), mutation=True))
            async with asyncio.timeout(1):
                while "orders.dig" not in calls:
                    await asyncio.sleep(0)
            other = asyncio.create_task(session.invoke("orders.cancel", {"area": {"cells": [[23, 20]]}}))
            await asyncio.gather(plan, other)
            assert calls.index("orders.dig") < calls.index("orders.set_priority") < calls.index("orders.cancel")
            assert not server.game.dig_orders
        finally:
            await session.close()


async def test_plan_response_loss_after_action_stops_remaining_steps():
    steps = [
        {"action": "dig", "params": {"area": {"cells": [[23, 20]]}}},
        {"action": "dig", "params": {"area": {"cells": [[23, 21]]}}},
    ]
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        def disconnect_during_action(method, params):
            if method == "orders.dig":
                for writer in tuple(server._clients):
                    writer.close()

        server.before_handle = disconnect_during_action
        result = await execute_plan(client, steps, stop_on_error=False)
        assert result["reason"] == "uncertain" and result["remaining"] == [1]
        assert set(server.game.dig_orders) == {(23, 20)}
