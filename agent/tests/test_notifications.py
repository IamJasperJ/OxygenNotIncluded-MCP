"""Fifth-round wire contracts: server text, notifications, footprints and bounded cache age."""

import asyncio
import json
from typing import Any

import pytest

from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockBridgeServer, MockGame
from oni_ai.text import strip_tags
from test_mcp import session, text
from test_runtime_fixes import no_event


@pytest.mark.parametrize("raw,expected", [
    ("    • 至少有一名复制人缺少床位", "至少有一名复制人缺少床位"),
    (" \n\t\r\n ", ""),
    (" <link=ID><b>打印</b><color=red>舱</color></link> ", "打印舱"),
    (" • 氧气  不足\r\n - 缺少\t厕所\n\n * 需要食物 ", "氧气 不足；缺少 厕所；需要食物"),
    ("•\n-  \n*\t\n<b> </b>", ""),
    ("正常-标题 * 正常 • 标题", "正常-标题 * 正常 • 标题"),
    ("  • - * 重复项目符号 ", "重复项目符号"),
    ("<b>  • 项目一\n\t- 项目二</b>", "项目一；项目二"),
    (" 第一项\u2028 第二项\u2029第三项 ", "第一项；第二项；第三项"),
])
async def test_plain_text_on_raw_server_wire(raw: str, expected: str) -> None:
    assert strip_tags(raw) == expected
    assert strip_tags(expected) == expected
    async with MockBridgeServer(port=0) as server:
        game = server.game
        game.colony_name = raw
        game.duplicants[0]["name"] = raw
        game.building_names["Headquarters"] = raw
        game.set_diagnostic("TextDiagnostic", "Warning", raw, name=raw)
        game.add_notification("Bad", raw)
        game.poll_diagnostics()
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        try:
            async def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
                writer.write((json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)) + "\n").encode())
                await writer.drain()
                return json.loads(await reader.readline())["result"]
            await call("bridge.hello", dict(client="raw", protocol=0))
            summary = await call("game.get_summary", {})
            assert summary["colony_name"] == expected
            assert summary["duplicants"][0]["name"] == expected
            diagnostic = next(a for a in summary["alerts"] if a["source"] == "diagnostic")
            assert diagnostic["text"] == expected
            assert any(a["source"] == "notification" and a["text"] == expected for a in summary["alerts"])
            cell = await call("world.inspect", dict(x=32, y=22))
            assert cell["buildings"][0]["name"] == expected
        finally:
            writer.close()
            await writer.wait_closed()


@pytest.mark.parametrize("notification_type,severity", [
    ("DuplicantThreatening", "critical"), ("Bad", "warning"), ("BadMinor", "info"), ("Tutorial", "info"),
    ("Good", None), ("Neutral", None), ("Messages", None), ("Event", None), ("MessageImportant", None),
    ("Custom", None),
])
async def test_notification_types(notification_type: str, severity: str | None) -> None:
    async with MockBridgeServer(MockGame(notifications=[]), port=0) as server:
        async with BridgeClient(port=server.port) as client:
            await client.subscribe(["event.alert"])
            server.game.add_notification(notification_type, "  • <b>通知</b> ")
            server.game.advance(1)
            alerts = (await client.get_summary())["alerts"]
            if severity is None:
                assert alerts == []
                await no_event(client)
            else:
                expected = dict(source="notification", count=1, severity=severity,
                                kind="Notification:" + notification_type, text="通知")
                assert alerts == [expected]
                assert (await client.next_event(1))["params"] == dict(
                    **expected, cycle=1, time_in_cycle=1.0, world_id=0
                )


async def test_notifications_merge_count_identity_and_reentry() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            game = server.game
            await client.subscribe(["event.alert"])
            initial = (await client.get_summary())["alerts"]
            assert initial == [dict(source="notification", count=1, severity="warning",
                                    kind="Notification:Bad", text="未建造厕所")]
            await no_event(client)
            game.add_notification("Bad", "  • <b>未建造厕所</b> ")
            game.poll_diagnostics()
            assert (await client.get_summary())["alerts"][0]["count"] == 2
            await no_event(client)
            game.add_notification("Bad", "未建造氧气生产设备")
            game.poll_diagnostics()
            assert (await client.next_event(1))["params"]["text"] == "未建造氧气生产设备"
            game.add_notification("BadMinor", "未建造厕所")
            game.poll_diagnostics()
            assert (await client.next_event(1))["params"]["kind"] == "Notification:BadMinor"
            game.notifications.pop()
            game.poll_diagnostics()
            await no_event(client)
            game.notifications.pop(0)
            game.poll_diagnostics()
            assert next(a for a in (await client.get_summary())["alerts"] if a["text"] == "未建造厕所")["count"] == 1
            await no_event(client)
            game.notifications.clear()
            game.poll_diagnostics()
            await no_event(client)
            game.add_notification("Bad", "未建造厕所")
            game.poll_diagnostics()
            assert (await client.next_event(1))["params"]["count"] == 1
            game.add_notification("DuplicantThreatening", "未建造厕所")
            game.poll_diagnostics()
            assert (await client.next_event(1))["params"]["severity"] == "critical"
            assert len((await client.get_summary())["alerts"]) == 2


async def test_sorting_readiness_and_world_baseline() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            game = server.game
            await client.subscribe(["event.alert"])
            game.add_notification("BadMinor", "小问题")
            game.add_notification("DuplicantThreatening", "危急")
            game.add_notification("Bad", "延时通知", ready=False)
            game.set_diagnostic("InfoDiagnostic", "Concern", "建议")
            game.set_diagnostic("WarningDiagnostic", "Warning", "警告")
            game.set_diagnostic("CriticalDiagnostic", "Bad", "严重")
            # A star switch establishes the baseline, including global notifications.
            game.active_world = dict(id=1, x=40, y=18, w=2, h=2)
            for kind, opinion in [("InfoDiagnostic", "Concern"), ("WarningDiagnostic", "Warning"),
                                  ("CriticalDiagnostic", "Bad")]:
                game.set_diagnostic(kind, opinion, kind)
            game.poll_diagnostics()
            alerts = (await client.get_summary())["alerts"]
            assert [(a["severity"], a["source"]) for a in alerts] == [
                ("critical", "diagnostic"), ("critical", "notification"),
                ("warning", "diagnostic"), ("warning", "notification"),
                ("info", "diagnostic"), ("info", "notification"),
            ]
            assert not any(a["text"] == "延时通知" for a in alerts)
            await no_event(client)
            game.notifications[-1]["ready"] = True
            game.advance(0.5)
            assert not any(a["text"] == "延时通知" for a in (await client.get_summary())["alerts"])
            game.advance(0.5)
            event = await client.next_event(1)
            assert event["params"]["text"] == "延时通知"
            assert event["params"]["world_id"] == 1
            game.set_loaded(False)
            game.set_loaded(True)
            await no_event(client)
            assert len((await client.get_summary())["alerts"]) == 7


async def test_pod_footprint_and_structure_only_base() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            area = await client.view_area(32, 22, 3, 3)
            assert area["rows"] == ["PPP", "PPP", "PP@"]
            for y in range(22, 25):
                for x in range(32, 35):
                    assert (await client.inspect(x, y))["buildings"][0]["id"] == "Headquarters"
            assert (await client.view_area(25, 24, 6, 1))["rows"] == ["......"]
            cell = await client.inspect(26, 24)
            assert {b["id"] for b in cell["buildings"]} == {"Wire", "Backwall"}
            assert (await client.view_area(25, 24, 6, 1, "oxygen"))["rows"] == ["999999"]
            assert (await client.view_area(25, 24, 6, 1, "temperature"))["rows"] == ["333333"]
            # Demolition must be reflected by the next request, without an object classification cache.
            server.game.printing_pods.clear()
            assert (await client.view_area(32, 22, 3, 3))["rows"] == ["...", "...", "..@"]


async def test_oxygen_cache_real_seconds_invalidation_and_no_rescan() -> None:
    async with MockBridgeServer(port=0) as server:
        async with BridgeClient(port=server.port) as client:
            game = server.game
            game.paused = True
            inspect = game.inspect
            reads = 0
            def counted(x: int, y: int) -> dict[str, Any]:
                nonlocal reads
                reads += 1
                return inspect(x, y)
            game.inspect = counted
            original = (await client.get_summary())["resources"]["oxygen_breathable_pct"]
            assert reads == 64 * 48
            game.oxygen = 0
            for _ in range(20):
                assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == original
            assert reads == 64 * 48
            game.advance(4.99)
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == original
            game.advance(0.01)
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == 0
            assert game.elapsed == 0
            assert reads == 2 * 64 * 48
            game.active_world = dict(id=1, x=24, y=29, w=1, h=1)
            game.oxygen = 1
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == 100
            game.oxygen = 0
            game.active_world = dict(id=2, x=24, y=29, w=1, h=1)
            game.advance(1)
            game.active_world = dict(id=1, x=24, y=29, w=1, h=1)
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == 0
            game.oxygen = 1
            game.set_loaded(False)
            game.set_loaded(True)
            assert (await client.get_summary())["resources"]["oxygen_breathable_pct"] == 100


async def test_mcp_does_not_clean_server_results_or_events() -> None:
    async with MockBridgeServer(port=0) as server:
        original_send = server._send
        raw = "  • <b>未经清洗</b>\n 第二行 "
        def raw_send(writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
            if "result" in message and "colony_name" in message["result"]:
                message["result"]["colony_name"] = raw
            elif message.get("method") == "event.alert":
                message["params"]["text"] = raw
            else:
                original_send(writer, message)
                return
            writer.write((json.dumps(message) + "\n").encode())
        server._send = raw_send
        async with session(server.port) as client:
            summary = json.loads(text(await client.call_tool("get_summary")))
            assert summary["colony_name"] == raw
            server.game.add_notification("Bad", "新通知")
            server.game.poll_diagnostics()
            await client.call_tool("get_summary")
            batch = json.loads(text(await client.call_tool(
                "wait_for_event", dict(events=["event.alert"], timeout_seconds=0)
            )))
            assert batch["events"][0]["params"]["text"] == raw
