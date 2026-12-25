import asyncio
import pytest
from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.protocol import (
    AREA_TOO_LARGE,
    EVENTS,
    INVALID_PARAMS,
    METHODS,
    METHOD_NOT_FOUND,
    NOT_IN_GAME,
    OUT_OF_BOUNDS,
    BridgeError,
)


async def test_bridge_stats_and_reset() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            stats1 = await client.call("bridge.stats")
            assert stats1["uptime_s"] >= 0
            assert stats1["methods"]["bridge.hello"]["count"] == 1
            for name in ("avg_ms", "max_ms", "last_ms"):
                assert stats1["methods"]["bridge.hello"][name] >= 0

            await client.get_summary()
            await client.get_summary()
            stats2 = await client.call("bridge.stats", {"reset": True})
            assert stats2["methods"]["game.get_summary"]["count"] == 2
            assert stats2["methods"]["bridge.stats"]["count"] == 1

            # After reset=True, methods is empty until called again.
            stats3 = await client.call("bridge.stats", {"reset": False})
            assert stats3["methods"] == {}

            # bridge.stats works even when save is not loaded (-32000 not returned).
            server.game.set_loaded(False)
            stats4 = await client.call("bridge.stats")
            assert "bridge.stats" in stats4["methods"]

            with pytest.raises(BridgeError) as err:
                await client.call("bridge.stats", {"reset": "yes"})
            assert err.value.code == INVALID_PARAMS
            assert err.value.data == {"field": "reset"}


async def test_persistent_duplicant_ids_across_reload() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            before_summary = await client.get_summary()
            before_ids = [d["id"] for d in before_summary["duplicants"]]
            assert before_ids == [1001, 1002, 1003]
            cell_before = await client.inspect(28, 22)
            assert cell_before["duplicants"] == [1001]

            server.game.set_loaded(False)
            server.game.set_loaded(True)

            after_summary = await client.get_summary()
            after_ids = [d["id"] for d in after_summary["duplicants"]]
            assert after_ids == before_ids
            cell_after = await client.inspect(28, 22)
            assert cell_after["duplicants"] == [1001]


async def test_dig_skip_reasons_area_forms_duplicates_and_skipped_cap() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            # Test cells with duplicates, unexplored, undiggable (23,17), gas (24,20), building tile (28,21), valid (23,20)
            res = await client.dig(
                {
                    "cells": [
                        [23, 20],
                        [23, 20],  # duplicate counts as one
                        [22, 20],  # unexplored
                        [23, 17],  # undiggable (Unobtanium)
                        [24, 20],  # gas (not_diggable)
                        [28, 21],  # human-built Tile (is_building)
                    ]
                },
                priority=7,
            )
            assert res == {
                "affected": 1,
                "skipped_total": 4,
                "reasons": {"unexplored": 1, "not_diggable": 2, "is_building": 1},
                "skipped": [
                    {"x": 22, "y": 20, "reason": "unexplored"},
                    {"x": 23, "y": 17, "reason": "not_diggable"},
                    {"x": 24, "y": 20, "reason": "not_diggable"},
                    {"x": 28, "y": 21, "reason": "is_building"},
                ],
            }
            # Re-marking (23,20) gives already_marked
            res2 = await client.dig({"rect": {"x": 23, "y": 20, "w": 1, "h": 2}}, priority=6)
            assert res2["affected"] == 1
            assert res2["skipped_total"] == 1
            assert res2["reasons"] == {"already_marked": 1}
            assert res2["skipped"] == [{"x": 23, "y": 20, "reason": "already_marked"}]

            # Skipped list caps at 50 while skipped_total counts all
            res3 = await client.dig({"rect": {"x": 0, "y": 0, "w": 10, "h": 6}})
            assert res3["affected"] == 0
            assert res3["skipped_total"] == 60
            assert res3["reasons"] == {"unexplored": 60}
            assert len(res3["skipped"]) == 50


async def test_inspect_orders_and_view_area_x_priority() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.dig({"rect": {"x": 23, "y": 20, "w": 1, "h": 2}}, priority=8)
            inspected = await client.inspect(23, 20)
            assert inspected["orders"] == [{"type": "dig", "priority": 8}]
            assert (await client.inspect(24, 20))["orders"] == []
            assert "orders" not in await client.inspect(0, 0)

            view = await client.view_area(22, 20, 3, 2, "base")
            assert view["rows"] == ["?x.", "?x."]
            assert view["legend"]["x"] == "已标记挖掘"

            # '@' (duplicant) has higher priority than 'x'
            server.game.duplicants[0]["x"], server.game.duplicants[0]["y"] = 23, 20
            view_with_dupe = await client.view_area(23, 20, 1, 2, "base")
            assert view_with_dupe["rows"] == ["x", "@"]


async def test_orders_list_set_priority_and_cancel() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.dig({"cells": [[23, 25], [23, 19], [41, 19]]}, priority=5)
            await client.dig({"cells": [[23, 22]]}, priority=9)
            server.game.set_unreachable(41, 19, True)

            listed = await client.list_orders()
            assert listed["counts"] == {"dig": 4, "build": 0, "deconstruct": 0}
            assert not listed["truncated"]
            assert [(o["x"], o["y"], o["priority"], o["reachable"], o["status"]) for o in listed["orders"]] == [
                (23, 22, 9, True, []),
                (23, 19, 5, True, []),
                (41, 19, 5, False, ["够不着"]),
                (23, 25, 5, True, []),
            ]

            # Filtering by types=['build'] keeps counts intact but returns 0 orders
            only_build = await client.list_orders(types=["build"])
            assert only_build["counts"] == {"dig": 4, "build": 0, "deconstruct": 0}
            assert only_build["orders"] == []
            assert not only_build["truncated"]

            # Limit and truncation
            limited = await client.list_orders(limit=2)
            assert limited["counts"] == {"dig": 4, "build": 0, "deconstruct": 0}
            assert len(limited["orders"]) == 2
            assert limited["truncated"] is True

            # set_priority updates pending orders only
            prio_res = await client.set_priority({"rect": {"x": 23, "y": 19, "w": 1, "h": 7}}, 8)
            assert prio_res == {"affected": 3}
            assert (await client.inspect(23, 19))["orders"] == [{"type": "dig", "priority": 8}]

            # cancel with types=['build', 'deconstruct'] does not cancel dig
            cancel_other = await client.cancel_orders(
                {"rect": {"x": 23, "y": 18, "w": 20, "h": 10}}, types=["build", "deconstruct"]
            )
            assert cancel_other == {"cancelled": {"dig": 0, "build": 0, "deconstruct": 0}}
            assert (await client.list_orders())["counts"]["dig"] == 4

            # cancel dig orders
            cancel_dig = await client.cancel_orders({"cells": [[23, 19], [23, 19], [23, 22], [24, 20]]})
            assert cancel_dig == {"cancelled": {"dig": 2, "build": 0, "deconstruct": 0}}
            assert (await client.list_orders())["counts"]["dig"] == 2
            assert (await client.inspect(23, 19))["orders"] == []


async def test_dig_completion_reveal_and_orders_drained_baseline() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.orders_drained"])
            # 4 orders: 3 dupes complete the top-3 priority orders in 2 game seconds, then the 4th in 2 more seconds.
            await client.dig({"cells": [[23, 20], [23, 21], [23, 22]]}, priority=5)
            await client.dig({"cells": [[23, 25]]}, priority=9)
            # Before (23, 20) is dug, (22, 20) is unexplored
            assert not (await client.inspect(22, 20))["explored"]

            server.game.advance(1.0)
            orders_mid = (await client.list_orders())["orders"]
            by_pos = {(o["x"], o["y"]): o["progress_pct"] for o in orders_mid}
            assert by_pos[(23, 25)] == pytest.approx(50.0)
            assert by_pos[(23, 20)] == pytest.approx(50.0)
            assert by_pos[(23, 21)] == pytest.approx(50.0)
            assert by_pos[(23, 22)] == pytest.approx(0.0)

            server.game.advance(1.0)
            # After 2 game seconds, (23,25), (23,20), (23,21) are completed; only (23,22) remains
            orders_after_2s = await client.list_orders()
            assert orders_after_2s["counts"]["dig"] == 1
            assert orders_after_2s["orders"][0]["y"] == 22
            dug_cell = await client.inspect(23, 20)
            assert dug_cell["state"] == "gas" and dug_cell["element"] == "Oxygen"
            assert (await client.view_area(23, 20, 1, 1))["rows"] == ["."]
            # Adjacent (22, 20) is now revealed and reachable
            revealed_cell = await client.inspect(22, 20)
            assert revealed_cell["explored"] is True and revealed_cell["state"] == "solid"

            # Not drained yet
            with pytest.raises(TimeoutError):
                await client.next_event(0.01)

            # Next 2 game seconds finishes (23, 22) and emits event.orders_drained
            server.game.advance(2.0)
            assert (await client.list_orders())["counts"]["dig"] == 0
            drained = await client.next_event(1.0)
            assert drained["method"] == "event.orders_drained"
            assert drained["params"]["world_id"] == 0

            # Switching world or reloading when orders exist only establishes baseline on the new world / reload
            await client.dig({"cells": [[23, 26]]}, priority=5)
            server.game.active_world = {"id": 1, "x": 40, "y": 18, "w": 4, "h": 4}
            server.game.poll_diagnostics()
            with pytest.raises(TimeoutError):
                await client.next_event(0.01)

            server.game.set_loaded(False)
            server.game.dig_orders.clear()
            server.game.set_loaded(True)
            with pytest.raises(TimeoutError):
                await client.next_event(0.01)


@pytest.mark.parametrize("loaded,method,params,code,field", [
    (False, "orders.dig", [], NOT_IN_GAME, None),
    (False, "orders.cancel", {}, NOT_IN_GAME, None),
    (False, "orders.set_priority", {}, NOT_IN_GAME, None),
    (False, "orders.list", {}, NOT_IN_GAME, None),
    (True, "orders.dig", {"area": "bad", "priority": 5}, INVALID_PARAMS, "area"),
    (True, "orders.dig", {"area": {}, "priority": 5}, INVALID_PARAMS, "area"),
    (True, "orders.dig", {"area": {"rect": {"x": 0, "y": 0, "w": 1, "h": 1}}, "priority": 0}, INVALID_PARAMS, "priority"),
    (True, "orders.dig", {"area": {"rect": {"x": 0, "y": 0, "w": 1, "h": 1}}, "priority": 10}, INVALID_PARAMS, "priority"),
    (True, "orders.dig", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}, "priority": 99}, INVALID_PARAMS, "priority"),
    (True, "orders.dig", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}}, AREA_TOO_LARGE, None),
    (True, "orders.dig", {"area": {"cells": [[i % 64, i // 64] for i in range(4097)]}}, AREA_TOO_LARGE, None),
    (True, "orders.dig", {"area": {"rect": {"x": -1, "y": 0, "w": 1, "h": 1}}}, OUT_OF_BOUNDS, None),
    (True, "orders.dig", {"area": {"cells": [[0, 0], [64, 0]]}}, OUT_OF_BOUNDS, None),
    (True, "orders.cancel", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}, "types": ["invalid"]}, INVALID_PARAMS, "types"),
    (True, "orders.cancel", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}}, AREA_TOO_LARGE, None),
    (True, "orders.cancel", {"area": {"cells": [[-1, 0]]}}, OUT_OF_BOUNDS, None),
    (True, "orders.set_priority", {"area": {"rect": {"x": 0, "y": 0, "w": 1, "h": 1}}}, INVALID_PARAMS, "priority"),
    (True, "orders.set_priority", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}, "priority": 0}, INVALID_PARAMS, "priority"),
    (True, "orders.set_priority", {"area": {"rect": {"x": -1, "y": -1, "w": 100, "h": 100}}, "priority": 5}, AREA_TOO_LARGE, None),
    (True, "orders.set_priority", {"area": {"rect": {"x": 0, "y": 48, "w": 1, "h": 1}}, "priority": 5}, OUT_OF_BOUNDS, None),
    (True, "orders.list", {"types": ["bad"]}, INVALID_PARAMS, "types"),
    (True, "orders.list", {"limit": 0}, INVALID_PARAMS, "limit"),
    (True, "orders.list", {"limit": 1001}, INVALID_PARAMS, "limit"),
])
async def test_m1a_error_codes_and_priority(
    loaded: bool, method: str, params: object, code: int, field: str | None
) -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.set_loaded(loaded)
            with pytest.raises(BridgeError) as err:
                await client.call(method, params)  # type: ignore[arg-type]
            assert err.value.code == code
            if field is not None:
                assert err.value.data == {"field": field}


