"""Regression coverage for the first real-game findings, through the mock bridge."""

import asyncio
import json
from typing import Any

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.protocol import EVENTS, BridgeError
from test_mcp import session, text


async def no_event(client: BridgeClient) -> None:
    with pytest.raises(TimeoutError):
        await client.next_event(0.01)


async def test_active_world_and_initial_visible_cavity() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            summary = await client.get_summary()
            assert summary["active_world"] == {"id": 0, "x": 0, "y": 0, "w": 64, "h": 48}
            assert summary["printing_pod"] == {"x": 32, "y": 22}
            # Visible starting rooms include rows no duplicant has ever walked through.
            assert (await client.inspect(25, 29))["explored"]
            area = await client.view_area(24, 18, 17, 13)
            assert "?" not in "".join(area["rows"])
            assert await client.inspect(0, 0) == {"x": 0, "y": 0, "explored": False}
            # A second world fixture shares the global coordinate space but contains only water here.
            server.game.active_world = {"id": 1, "x": 25, "y": 18, "w": 5, "h": 1}
            summary = await client.get_summary()
            assert summary["world"] == {"width": 64, "height": 48}
            assert summary["active_world"] == server.game.active_world
            assert summary["printing_pod"] is None
            assert summary["resources"]["oxygen_breathable_pct"] == 0
            # Map requests remain valid outside active_world.
            assert (await client.inspect(32, 22))["buildings"][0]["id"] == "Headquarters"
            assert (await client.view_area(32, 22, 1, 1))["rows"] == ["P"]
            server.game.active_world = {"id": 0, "x": 24, "y": 29, "w": 1, "h": 1}
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == 100


@pytest.mark.parametrize("opinion,severity", [
    ("DuplicantThreatening", "critical"),
    ("Bad", "critical"),
    ("Warning", "warning"),
    ("Concern", "info"),
    ("Suggestion", "info"),
    ("Normal", None),
    ("Good", None),
    ("Tutorial", None),
    ("Unset", None),
])
async def test_opinion_mapping_hidden_rows_and_plain_text(opinion: str, severity: str | None) -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            server.game.set_diagnostic(
                "FoodDiagnostic", opinion, '<b>食物</b><link="LOW">不足</link>', display_setting="Never"
            )
            server.game.poll_diagnostics()
            alerts = (await client.get_summary())["alerts"]
            if severity is None:
                assert alerts == []
                await no_event(client)
            else:
                expected = dict(source="diagnostic", count=1, kind="FoodDiagnostic", severity=severity, text="食物不足")
                assert alerts == [expected]
                event = await client.next_event(1)
                assert {key: event["params"][key] for key in expected} == expected
                assert set(event["params"]) == {
                    "cycle", "time_in_cycle", "source", "count", "world_id", "kind", "severity", "text"
                }


async def test_alert_escalation_lowering_resolution_and_reentry() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            changes = [
                ("Concern", "info"),
                ("Suggestion", None),
                ("Warning", "warning"),
                ("Bad", "critical"),
                ("DuplicantThreatening", None),
                ("Concern", None),
                ("Warning", "warning"),
                ("Normal", None),
                ("Warning", "warning"),
            ]
            for opinion, emitted in changes:
                server.game.set_diagnostic("FoodDiagnostic", opinion, "诊断说明")
                server.game.poll_diagnostics()
                if emitted:
                    assert (await client.next_event(1))["params"]["severity"] == emitted
                else:
                    await no_event(client)
                server.game.poll_diagnostics()
                await no_event(client)
            server.game.set_diagnostic("FoodDiagnostic", "Normal")
            server.game.poll_diagnostics()
            assert (await client.get_summary())["alerts"] == []
            await no_event(client)


async def test_load_and_world_switch_only_establish_baseline() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            server.game.set_loaded(False)
            server.game.oxygen = 0.3
            server.game.food_calories_kcal = 1000
            server.game.set_loaded(True)
            summary = await client.get_summary()
            assert {alert["kind"] for alert in summary["alerts"]} == {
                "BreathabilityDiagnostic", "FoodDiagnostic"
            }
            await no_event(client)
            server.game.active_world = dict(id=1, x=40, y=18, w=2, h=2)
            # Until sampled, old world's alerts are never returned for the new world.
            assert (await client.get_summary())["alerts"] == []
            server.game.set_diagnostic("OtherDiagnostic", "Concern", "另一个星体")
            server.game.poll_diagnostics()
            assert (await client.get_summary())["alerts"] == [
                dict(source="diagnostic", count=1, kind="OtherDiagnostic", severity="info", text="另一个星体")
            ]
            await no_event(client)
            server.game.set_diagnostic("OtherDiagnostic", "Bad", "加重")
            server.game.poll_diagnostics()
            assert (await client.next_event(1))["params"]["kind"] == "OtherDiagnostic"
            server.game.active_world = dict(id=0, x=0, y=0, w=64, h=48)
            server.game.poll_diagnostics()
            await no_event(client)
            assert len((await client.get_summary())["alerts"]) == 2


async def test_cached_sampling_once_per_second_while_paused() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            await client.pause()
            server.game.set_diagnostic("FoodDiagnostic", "Concern", "<b> </b>", name="<i>食物</i>")
            server.game.advance(0.5)
            for _ in range(3):
                assert (await client.get_summary())["alerts"] == []
            await no_event(client)
            server.game.advance(0.5)
            assert (await client.get_summary())["alerts"] == [
                dict(source="diagnostic", count=1, kind="FoodDiagnostic", severity="info", text="食物")
            ]
            assert (await client.next_event(1))["params"]["text"] == "食物"
            assert server.game.elapsed == 0
            server.game.advance(5)
            await no_event(client)


async def test_two_natural_alerts_and_food_escalation() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            server.game.oxygen = 0.3
            server.game.food_calories_kcal = 6000.5
            server.game.advance(1)
            alerts = (await client.get_summary())["alerts"]
            assert {alert["kind"] for alert in alerts} == {"BreathabilityDiagnostic", "FoodDiagnostic"}
            assert all(alert["severity"] == "warning" for alert in alerts)
            events = [await client.next_event(1), await client.next_event(1)]
            assert {event["params"]["kind"] for event in events} == {alert["kind"] for alert in alerts}
            assert server.game.food_calories_kcal < 6000.5
            assert server.game.duplicants[0]["calories"] < 3500
            server.game.food_calories_kcal = 3000.5
            server.game.advance(1)
            assert (await client.next_event(1))["params"] == {
                "cycle": 1, "time_in_cycle": 2.0, "source": "diagnostic", "count": 1, "world_id": 0,
                "kind": "FoodDiagnostic", "severity": "critical", "text": "食物不足",
            }
            await no_event(client)


async def test_human_fields_are_plain_identifiers_are_unchanged() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            server.game.colony_name = '<link="COLONY"><b>殖民地</b></link>'
            server.game.duplicants[0]["name"] = "<color=red>复制人</color>"
            server.game.duplicants[0]["current_chore"] = "Dig"
            server.game.building_names["Headquarters"] = '<link="HEADQUARTERS">打印舱</link>'
            summary = await client.get_summary()
            assert summary["colony_name"] == "殖民地"
            assert summary["duplicants"][0]["name"] == "复制人"
            assert summary["duplicants"][0]["current_chore"] == "Dig"
            assert (await client.inspect(32, 22))["buildings"] == [{"id": "Headquarters", "name": "打印舱"}]
            await client.subscribe(["event.game_loaded"])
            server.game.set_loaded(False)
            server.game.set_loaded(True)
            assert (await client.next_event(1))["params"]["colony_name"] == "殖民地"
            # Intentionally violate the server contract: the client must expose the original string.
            send = server._send
            def raw_send(writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
                if message.get("result", {}).get("colony_name") == "殖民地":
                    message["result"]["colony_name"] = "<custom>原始数据</custom>"
                    writer.write((json.dumps(message) + "\n").encode())
                else:
                    send(writer, message)
            server._send = raw_send
            assert (await client.get_summary())["colony_name"] == "<custom>原始数据</custom>"


async def test_subscribe_protocol_event_even_when_not_implemented() -> None:
    game = MockGame(supported_events=tuple(event for event in EVENTS if event != "event.alert"))
    async with MockBridgeServer(game, port=0) as server:
        async with BridgeClient(port=server.port) as client:
            assert "event.alert" not in client.hello["events"]
            assert await client.subscribe(["event.alert"]) == {"subscribed": ["event.alert"]}
            game.oxygen = 0.3
            game.advance(1)
            await no_event(client)
            assert (await client.subscribe(["*"]))["subscribed"] == list(EVENTS)
            with pytest.raises(BridgeError) as error:
                await client.subscribe(["event.not_in_protocol"])
            assert error.value.code == -32602
            assert error.value.data == {"field": "events"}


async def test_mcp_active_world_plain_names_and_real_style_alert() -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        server.game.colony_name = "<b>MCP殖民地</b>"
        async with session(server.port) as client:
            summary = json.loads(text(await client.call_tool("get_summary")))
            assert summary["active_world"] == dict(id=0, x=0, y=0, w=64, h=48)
            assert summary["colony_name"] == "MCP殖民地"
            server.game.set_diagnostic("FoodDiagnostic", "Bad", '<link="FOOD">没有食物</link>')
            server.game.poll_diagnostics()
            await client.call_tool("get_summary")
            batch = json.loads(text(await client.call_tool(
                "wait_for_event", dict(events=["event.alert"], timeout_seconds=0)
            )))
            assert batch["events"][0]["params"]["text"] == "没有食物"
            assert batch["events"][0]["params"]["kind"] == "FoodDiagnostic"
