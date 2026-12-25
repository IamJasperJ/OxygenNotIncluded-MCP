"""Boundary cases for M1 first-stage protocol additions."""
import pytest

from oni_ai.mock_game import MockGame
from oni_ai.protocol import BridgeError, METHODS, EVENTS
from oni_ai.render import render_orders


def test_hello_capabilities_and_base_order_precedence():
    game = MockGame()
    hello = game.handle("bridge.hello", {"client": "test", "protocol": 0})
    assert hello["capabilities"] == list(METHODS)
    assert hello["events"] == list(EVENTS)
    cell = {"explored": True, "duplicants": [], "buildings": [],
            "orders": [{"type": "dig"}], "state": "solid"}
    assert game.symbol(cell, "base") == "x"
    for building, symbol in (("Headquarters", "P"), ("Outhouse", "B"), ("Tile", "="), ("Ladder", "H")):
        cell["buildings"] = [{"id": building}]
        assert game.symbol(cell, "base") == symbol
    cell["duplicants"] = [1001]
    assert game.symbol(cell, "base") == "@"
    cell["explored"] = False
    assert game.symbol(cell, "base") == "?"
    cell.update(explored=True, duplicants=[], buildings=[], orders=[{"type": "build", "building": "Tile"}, {"type": "dig"}])
    assert game.symbol(cell, "base") == "+"


@pytest.mark.parametrize("method", ["orders.dig", "orders.cancel", "orders.set_priority"])
def test_area_exact_4096_limit_and_dedup(method):
    game = MockGame()
    game.width = game.height = 64
    params = {"area": {"rect": {"x": 0, "y": 0, "w": 64, "h": 64}}, "priority": 5}
    game.handle(method, params)
    cells = [[i % 64, i // 64] for i in range(4096)]
    params["area"] = {"cells": cells + cells}
    game.handle(method, params)


@pytest.mark.parametrize("area", [
    {"cells": []}, {"cells": [[True, 2]]}, {"cells": [[1, 2, 3]]},
    {"cells": [[1, 2]], "rect": {}}, {"rect": {"x": 1, "y": 2, "w": 0, "h": 1}},
])
def test_invalid_area_no_mutation(area):
    game = MockGame()
    with pytest.raises(BridgeError) as err:
        game.handle("orders.dig", {"area": area})
    assert err.value.code == -32602 and err.value.data == {"field": "area"}
    assert not game.dig_orders


def test_cancel_drained_paused_and_reload_baseline():
    game = MockGame()
    events = []
    game.listeners.append(events.append)
    area = {"cells": [[23, 20]]}
    game.poll_diagnostics()
    game.handle("orders.dig", {"area": area})
    game.paused = True
    game.advance(3)
    assert game.active_world_order_count() == 1
    game.handle("orders.cancel", {"area": area})
    game.advance(1)
    assert len([e for e in events if e["method"] == "event.orders_drained"]) == 1
    game.advance(1)
    assert len([e for e in events if e["method"] == "event.orders_drained"]) == 1
    game.handle("orders.dig", {"area": area})
    game.set_loaded(False)
    game.dig_orders.clear()
    game.set_loaded(True)
    game.advance(1)
    assert len([e for e in events if e["method"] == "event.orders_drained"]) == 1


def test_unreachable_no_progress_and_status_plain_text_precision():
    game = MockGame()
    game.handle("orders.dig", {"area": {"cells": [[23, 20]]}})
    game.set_unreachable(23, 20)
    game.advance(10)
    order = game.dig_orders[(23, 20)]
    assert order["progress_pct"] == 0
    order["progress_pct"] = 12.3456789
    order["status"] = ["<b>• 等待</b>\n - 材料"]
    result = game.handle("orders.list", {})
    assert result["orders"][0]["status"] == ["等待；材料"]
    assert "12.3456789" in render_orders(result)
