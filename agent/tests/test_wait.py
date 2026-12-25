"""Client-side wait integration tests with real TCP and deterministic game ticks."""
import asyncio

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.event_buffer import EventBuffer
from oni_ai.mock_game import MockBridgeServer


async def start_wait(client, **kwargs):
    task = asyncio.create_task(client.wait(real_timeout_seconds=3, **kwargs))
    # Wait until both initial snapshots have been read, not a guessed delay.
    async with asyncio.timeout(2):
        while not any(k == "orders.list" for k in (await client.stats())["methods"]):
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.01)
    return task


@pytest.mark.parametrize("reason", ["time", "orders_done", "alert", "paused", "disconnected"])
async def test_wait_end_reasons(reason):
    buf = EventBuffer()
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port, event_sink=buf.push, disconnect_sink=buf.notify) as client:
            await client.subscribe(["*"])
            await client.dig({"cells": [[23, 20]]})
            task = await start_wait(client, game_seconds=2, until_orders_done=reason == "orders_done", event_buffer=buf)
            server.game.emit("event.cycle_started")  # Unrelated events must remain buffered.
            if reason in ("time", "orders_done"):
                server.game.advance(2)
            elif reason == "alert":
                server.game.add_notification("Bad", "new warning")
                server.game.poll_diagnostics()
            elif reason == "paused":
                await client.pause()
            else:
                for writer in tuple(server._clients):
                    writer.close()
            result = await asyncio.wait_for(task, 3)
            assert result["reason"] == reason
            assert result["elapsed_game_seconds"] == (2 if reason in ("time", "orders_done") else 0)
            assert result["counts"]["dig"] == (0 if reason in ("time", "orders_done") else 1)
            assert any(e["method"] == "event.cycle_started" for e in result["events"])
            assert buf.has_match(["event.cycle_started"])
            if reason == "paused":
                assert result["message"] == "游戏已暂停，时间不会前进"


async def test_wait_immediate_and_timeout():
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.pause()
            assert (await client.wait())["reason"] == "paused"
            assert server.game.paused
            await client.resume()
            assert (await client.wait(until_orders_done=True))["reason"] == "orders_done"
            assert (await client.wait(game_seconds=0))["reason"] == "time"
            await client.dig({"cells": [[23, 20]]})
            result = await client.wait(real_timeout_seconds=0.05)
            assert result["reason"] == "timeout"
            assert result["counts"]["dig"] == 1
        assert (await client.wait())["reason"] == "disconnected"


async def test_wait_ignores_old_alerts_info_and_disabled_alert_stop():
    buf = EventBuffer()
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port, event_sink=buf.push) as client:
            await client.subscribe(["*"])
            server.game.emit("event.alert", severity="critical")
            await asyncio.sleep(0.01)
            task = await start_wait(client, game_seconds=1, stop_on_alert=False, event_buffer=buf)
            server.game.emit("event.alert", severity="warning")
            server.game.emit("event.alert", severity="info")
            server.game.advance(1)
            result = await task
            assert result["reason"] == "time"
            assert len(result["events"]) == 2
            assert len(buf.since(0)) == 3


@pytest.mark.parametrize("kwargs", [
    {"game_seconds": -1}, {"game_seconds": float("nan")}, {"game_seconds": True},
    {"real_timeout_seconds": 301}, {"real_timeout_seconds": 0},
    {"real_timeout_seconds": float("inf")}, {"until_orders_done": 1}, {"stop_on_alert": "yes"},
])
async def test_wait_invalid_parameters(kwargs):
    with pytest.raises(ValueError):
        await BridgeClient().wait(**kwargs)


async def test_wait_poll_interval_and_ignored_info(monkeypatch):
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            polls = []
            original = client.get_summary

            async def tracked_summary():
                polls.append(asyncio.get_running_loop().time())
                return await original()

            monkeypatch.setattr(client, "get_summary", tracked_summary)
            task = await start_wait(client, game_seconds=1)
            server.game.emit("event.alert", severity="info")
            server.game.advance(1)
            assert (await task)["reason"] == "time"
            assert len(polls) == 2
            assert polls[1] - polls[0] >= 1.0


async def test_wait_unloaded_save_returns_disconnected():
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            task = await start_wait(client)
            server.game.set_loaded(False)
            assert (await task)["reason"] == "disconnected"


async def test_wait_request_timeout_keeps_connection_usable():
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.dispatch_gate = asyncio.Event()
            assert (await client.wait(real_timeout_seconds=0.05))["reason"] == "timeout"
            server.dispatch_gate.set()
            assert (await client.get_summary())["colony_name"]


async def test_wait_other_world_event_is_not_consumed():
    buf = EventBuffer()
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port, event_sink=buf.push) as client:
        await client.subscribe(["*"])
        await client.dig({"cells": [[23, 20]]})
        task = await start_wait(client, until_orders_done=True, event_buffer=buf)
        server.game.emit("event.orders_drained", world_id=99)
        server.game.advance(2)
        result = await task
        assert result["reason"] == "orders_done" and result["world_id"] == 0
        assert result["counts_known"]
        assert any(ev["params"]["world_id"] == 99 for _, ev in buf.since(0)
                   if ev["method"] == "event.orders_drained")


async def test_wait_world_switch_does_not_claim_orders_done():
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        await client.dig({"cells": [[23, 20]]})
        task = await start_wait(client, until_orders_done=True)
        server.game.active_world = {"id": 1, "x": 0, "y": 0, "w": 10, "h": 8}
        result = await task
        assert result["reason"] == "disconnected"
        assert result["world_id"] == 0 and result["counts"]["dig"] == 1


async def test_wait_old_bridge_can_wait_for_time_but_not_orders():
    from oni_ai.protocol import BridgeError, METHOD_NOT_FOUND

    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port) as client:
        client.hello["capabilities"].remove("orders.list")
        result = await client.wait(game_seconds=0)
        assert result["reason"] == "time" and not result["counts_known"]
        with pytest.raises(BridgeError) as exc:
            await client.wait(until_orders_done=True)
        assert exc.value.code == METHOD_NOT_FOUND
