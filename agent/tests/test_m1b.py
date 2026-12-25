import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.protocol import BridgeError


async def test_building_lifecycle_through_bridge():
    game = MockGame()
    async with MockBridgeServer(game=game, port=0) as server, BridgeClient(port=server.port) as client:
        await client.subscribe(["event.orders_drained"])
        assert [row["id"] for row in (await client.list_buildings(query="HOUSE"))["buildings"]] == ["Outhouse"]
        info = await client.get_building("Outhouse")
        assert (info["w"], info["h"], info["placement"]) == (2, 3, "OnFloor")
        assert info["materials"][0]["options"][0]["id"] == "SandStone"

        point = {"x": 29, "y": 22}
        footprint = {**point, "w": 2, "h": 3}
        dry_run = await client.build("Outhouse", **point, orientation="FlipH", dry_run=True)
        assert dry_run["placed"] == 1 and dry_run["footprint"] == footprint
        assert (await client.list_orders())["counts"]["build"] == 0
        assert (await client.inspect(30, 24))["orders"] == []

        placed = await client.build("Outhouse", **point, priority=8)
        assert placed["placed"] == 1 and placed["materials"] == ["SandStone"]
        assert (await client.view_area(30, 24, 1, 1))["rows"] == ["+"]
        assert (await client.inspect(30, 24))["orders"] == [
            {"type": "build", "priority": 8, "building": "Outhouse"}
        ]
        area = {"cells": [[30, 24], [30, 23]]}
        assert await client.set_priority(area, 9) == {"affected": 1}
        listed = await client.list_orders(types=["build"], limit=1)
        assert listed["counts"] == {"dig": 0, "build": 1, "deconstruct": 0}
        assert listed["orders"] == [{
            "building": "Outhouse", "type": "build", **footprint,
            "priority": 9, "progress_pct": 0.0, "status": [],
        }]

        game.advance(11)
        assert (await client.next_event(1))["method"] == "event.orders_drained"
        assert "Outhouse" in {b["id"] for b in (await client.inspect(30, 24))["buildings"]}
        assert (await client.deconstruct(area))["affected"] == 1
        assert (await client.deconstruct(area))["reasons"] == {"already_marked": 2}
        assert await client.set_priority(area, 2) == {"affected": 1}
        assert (await client.cancel_orders(area, ["deconstruct"]))["cancelled"]["deconstruct"] == 1
        assert (await client.inspect(30, 24))["orders"] == []

        await client.deconstruct(area)
        game.advance(11)
        assert (await client.next_event(1))["method"] == "event.orders_drained"
        assert "Outhouse" not in {b["id"] for b in (await client.inspect(30, 24))["buildings"]}


def test_batch_build_dry_run_cancel_and_missing_stock():
    game = MockGame()
    game.material_stock[0] = {"Granite": 1}
    area = {"cells": [[24, 20], [24, 20], [25, 20], [0, 0], [28, 21]]}
    params = {"building": "Tile", "area": area}
    dry = game.handle("orders.build", {**params, "dry_run": True})
    placed = game.handle("orders.build", params)
    assert dry == {**placed, "dry_run": True}
    assert "footprint" not in placed
    assert placed["placed"] == 2 and placed["materials"] == ["Granite"]
    assert placed["reasons"] == {"unexplored": 1, "invalid_location": 1}
    assert next(item for item in placed["skipped"] if item["reason"] == "invalid_location")["detail"]
    game.advance(20)
    orders = game.handle("orders.list", {"types": ["build"], "limit": 1})
    assert orders["truncated"] and orders["counts"]["build"] == 2
    assert orders["orders"][0]["status"] == ["缺少材料：花岗岩 99 千克"]
    assert game.handle("orders.cancel", {"area": area})["cancelled"]["build"] == 2


def test_deconstruct_utility_filter_and_skip_reasons():
    game = MockGame()
    area = {"cells": [[26, 24], [32, 22], [0, 0]]}
    result = game.handle("orders.deconstruct", {"area": area})
    assert result["affected"] == 0
    assert result["reasons"] == {"no_building": 1, "not_deconstructable": 1, "unexplored": 1}
    result = game.handle("orders.deconstruct", {"area": area, "include_utilities": True})
    assert result["affected"] == 2
    assert {order["building"] for order in game.inspect(26, 24)["orders"]} == {"Wire", "Backwall"}


@pytest.mark.parametrize(("method", "params", "code", "data"), [
    ("db.get_building", {"id": "unknown"}, -32004, {"building": "unknown"}),
    ("db.list_buildings", {"only_available": 1}, -32602, {"field": "only_available"}),
    ("orders.build", {"building": "missing", "x": -1, "y": 22}, -32001, None),
    ("orders.build", {"building": "Outhouse", "x": 63, "y": 22}, -32001, None),
    ("orders.build", {"building": "Wire", "x": 24, "y": 22}, -32005, None),
    ("orders.build", {"building": "HydrogenGenerator", "x": 24, "y": 22}, -32006, None),
    ("orders.build", {"building": "Outhouse", "area": {"cells": [[29, 22]]}}, -32602, {"field": "area"}),
    ("orders.build", {"building": "Tile", "x": 24, "y": 22, "orientation": "R180"}, -32602, {"field": "orientation"}),
    ("orders.build", {"building": "Tile", "x": 24, "y": 22, "materials": ["Oxygen"]}, -32602, {"field": "materials"}),
    ("orders.deconstruct", {"area": {"rect": {"x": 0, "y": 0, "w": 64, "h": 65}}}, -32002, None),
])
def test_building_rpc_errors(method, params, code, data):
    game = MockGame()
    with pytest.raises(BridgeError) as caught:
        game.handle(method, params)
    assert caught.value.code == code and caught.value.data == data
