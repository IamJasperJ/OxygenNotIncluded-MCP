"""Revised-v0 boundaries and event retention, always using the mock bridge."""

import asyncio
import json
from typing import Any

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.event_buffer import EventBuffer
from oni_ai.mock_game import MockBridgeServer
from oni_ai.protocol import EVENTS, INTERNAL_ERROR, BridgeError
from test_mcp import session, text


async def wait_until(predicate: Any) -> None:
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.001)


async def test_internal_error_preserves_connection(caplog: Any) -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            assert client.hello["events"] == list(EVENTS)
            def explode(method: str, params: dict[str, Any]) -> None:
                raise RuntimeError("injected failure")
            server.before_handle = explode
            with pytest.raises(BridgeError) as error:
                await client.get_summary()
            assert error.value.code == INTERNAL_ERROR
            assert error.value.message == "RuntimeError: injected failure"
            assert "RuntimeError: injected failure" in caplog.text
            assert client.connected
            server.before_handle = None
            assert (await client.get_summary())["cycle"] == 1


@pytest.mark.parametrize("loaded,method,params,code", [
    (False, "missing", [], -32601),
    (False, "world.view_area", [], -32000),
    (False, "world.view_area", {"x": -1}, -32000),
    (True, "missing", [], -32601),
    (True, "world.view_area", dict(x=-1, y=-1, w=100, h=100, overlay="bad"), -32602),
    (True, "world.view_area", dict(x=-1, y=-1, w=100, h=100), -32002),
    (True, "world.view_area", dict(x=-1, y=-1, w=1, h=1), -32001),
])
async def test_error_priority(loaded: bool, method: str, params: Any, code: int) -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.set_loaded(loaded)
            with pytest.raises(BridgeError) as error:
                await client.call(method, params)
            assert error.value.code == code
            assert (await client.subscribe(["*"]))["subscribed"] == list(EVENTS)
            assert (await client.call("bridge.hello", dict(client="test", protocol=0)))["in_game"] == loaded


@pytest.mark.parametrize("mass,symbol", [(0.049999, ","), (0.05, "."), (0.1, ".")])
async def test_breathable_threshold(mass: float, symbol: str) -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.oxygen = mass
            assert (await client.view_area(24, 20, 1, 1))["rows"] == [symbol]
            summary = await client.get_summary()
            expected = 207 / 212 * 100 if mass >= 0.05 else 0
            assert summary["resources"]["oxygen_breathable_pct"] == pytest.approx(expected)


@pytest.mark.parametrize("calories,breath,stress,health,chore,flags", [
    (1000, 50, 59.99, 1, "Dig", []),
    (999.9, 49.99, 60, 0, None,
     ["idle", "suffocating", "starving", "stressed", "incapacitated"]),
    (1000, 50, 60, 100, "Idle", ["idle", "stressed"]),
])
async def test_summary_units_flags(
    calories: float, breath: float, stress: float, health: float, chore: str | None, flags: list[str]
) -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.duplicants[0].update(
                calories=calories, breath=breath, stress=stress, health=health, current_chore=chore
            )
            server.game.food_calories_kcal = 12345.0
            summary = await client.get_summary()
            duplicant = summary["duplicants"][0]
            assert duplicant["flags"] == flags
            assert duplicant["calories"] == calories
            assert summary["resources"]["calories_kcal"] == 12345.0
            server.game.advance(1)
            assert (await client.get_summary())["duplicants"][0]["calories"] == calories - 0.5


@pytest.mark.parametrize("overlay,value,expected", [
    ("oxygen", 0.0, "0"),
    ("oxygen", 0.19999, "0"),
    ("oxygen", 0.2, "1"),
    ("oxygen", 1.8, "9"),
    ("oxygen", 2.0, "9"),
    ("temperature", -100, "0"),
    ("temperature", -20, "0"),
    ("temperature", 0, "1"),
    ("temperature", 99.99, "8"),
    ("temperature", 100, "9"),
    ("temperature", 200, "9"),
])
async def test_bands(overlay: str, value: float, expected: str) -> None:
    async with MockBridgeServer(port=0) as server:
        inspect = server.game.inspect
        def changed_cell(x: int, y: int) -> dict[str, Any]:
            cell = inspect(x, y)
            if cell["explored"]:
                cell["mass_kg" if overlay == "oxygen" else "temperature_c"] = value
            return cell
        server.game.inspect = changed_cell
        async with BridgeClient(port=server.port) as client:
            assert (await client.view_area(24, 20, 1, 1, overlay))["rows"] == [expected]


async def test_bounded_buffer_overflow_from_bridge() -> None:
    buffer = EventBuffer(500)
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port, event_sink=buffer.push, disconnect_sink=buffer.notify) as client:
            await client.subscribe(["*"])
            for index in range(507):
                server.game.emit(
                    "event.alert", source="diagnostic", count=1, world_id=0,
                    kind=str(index), severity="warning", text="测试警报",
                )
            # A response on the same stream is a barrier for all preceding notifications.
            await client.get_summary()
            batch = await buffer.wait(["event.alert"], 0, lambda: client.connected)
            assert len(batch["events"]) == 500
            assert [event["params"]["kind"] for event in batch["events"]] == [str(i) for i in range(7, 507)]
            assert batch["dropped"] == 7
            assert not batch["timed_out"]
            empty = await buffer.wait(["*"], 0, lambda: client.connected)
            assert empty == dict(events=[], dropped=0, timed_out=True)


def batch(result: Any) -> dict[str, Any]:
    return json.loads(text(result))


async def test_mcp_retention_filtering_overflow_and_reconnect() -> None:
    async with MockBridgeServer(port=0) as server:
        async with session(server.port) as client:
            await client.call_tool("get_summary")
            assert all(subscriptions == set(EVENTS) for subscriptions in server._clients.values())
            server.game.emit(
                "event.alert", source="diagnostic", count=1, world_id=0,
                severity="warning", kind="first", text="警报一",
            )
            server.game.emit("event.pause_changed", paused=True, speed=1)
            await client.call_tool("get_summary")
            first = batch(await client.call_tool("wait_for_event", dict(events=["event.alert"], timeout_seconds=0)))
            assert [event["params"]["kind"] for event in first["events"]] == ["first"]
            assert not first["timed_out"]
            server.game.emit(
                "event.alert", source="diagnostic", count=1, world_id=0,
                severity="warning", kind="between", text="调用间警报",
            )
            await client.call_tool("get_summary")
            second = batch(await client.call_tool("wait_for_event", dict(events=["event.alert"], timeout_seconds=0)))
            assert second["events"][0]["params"]["kind"] == "between"
            retained = batch(await client.call_tool(
                "wait_for_event", dict(events=["event.pause_changed"], timeout_seconds=0)
            ))
            assert len(retained["events"]) == 1
            for index in range(503):
                server.game.emit(
                    "event.alert", source="diagnostic", count=1, world_id=0,
                    severity="warning", kind=str(index), text="溢出测试",
                )
            await client.call_tool("get_summary")
            overflow = batch(await client.call_tool("wait_for_event", dict(events=["*"], timeout_seconds=0)))
            assert overflow["dropped"] == 3
            assert len(overflow["events"]) == 500
            assert overflow["events"][0]["params"]["kind"] == "3"
            for writer in tuple(server._clients):
                writer.close()
            await wait_until(lambda: not server._clients)
            # The MCP process observes EOF before replying to this next call.
            await asyncio.sleep(0.01)
            assert "模拟殖民地" in text(await client.call_tool("get_summary"))
            assert all(subscriptions == set(EVENTS) for subscriptions in server._clients.values())
            server.game.emit(
                "event.alert", source="diagnostic", count=1, world_id=0,
                severity="warning", kind="reconnected", text="重连警报",
            )
            await client.call_tool("get_summary")
            restored = batch(await client.call_tool("wait_for_event", dict(events=["*"], timeout_seconds=0)))
            assert restored["events"][0]["params"]["kind"] == "reconnected"
            assert restored["dropped"] == 0


async def test_summary_percentage_range() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.duplicants[0].update(stress=120, breath=-5, health=200)
            duplicant = (await client.get_summary())["duplicants"][0]
            assert (duplicant["stress"], duplicant["breath"], duplicant["health"]) == (100, 0, 100)
            assert duplicant["flags"] == ["idle", "suffocating", "stressed"]
