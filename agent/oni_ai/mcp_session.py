"""Connection ownership and request coordination for a single MCP process."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from .bridge_client import BridgeClient
from .event_buffer import EventBuffer
from .protocol import EVENTS, METHODS, BridgeDisconnected, BridgeError, HelloResult, JsonObject
from .snapshots import ObservationHistory

START_HELP = (
    "请启动游戏并载入存档，或启动模拟服务："
    "PYTHONPATH=agent agent/.venv/bin/python -m oni_ai.mock_game --port 8765。"
)
CHANGE_METHODS = frozenset({
    "time.pause", "time.resume", "time.set_speed", "orders.dig", "orders.build",
    "orders.deconstruct", "orders.cancel", "orders.set_priority",
    "world.select", "buildings.set_priority", "buildings.assign", "buildings.set_storage_policy",
    "buildings.set_enabled", "buildings.set_recipe_queue", "buildings.set_storage_filter",
    "buildings.set_element_filter", "buildings.set_planting", "buildings.set_control",
    "research.select", "research.cancel", "duplicants.set_work_priority", "duplicants.learn_skill",
    "duplicants.set_food_permission", "duplicants.move_to", "utilities.build_path", "cleanup.set", "cleanup.mop",
    "schedules.assign", "schedules.duplicate", "schedules.set_blocks",
    "printing.open", "printing.choose_duplicant", "printing.choose_care_package", "printing.reject",
    "camera.focus",
})


def bridge_error_text(exc: BridgeError) -> str:
    if exc.code == -32000:
        return "当前没有载入存档。" + START_HELP
    detail = f"（{json.dumps(exc.data, ensure_ascii=False)}）" if exc.data is not None else ""
    hints = {
        -32601: "当前 mod 未提供此方法；核对已加载版本及 hello.capabilities。",
        -32602: "按 data.field 核对参数类型、范围和工具说明后修正。",
        -32001: "先用 observe 确认坐标；单建筑还需检查旋转后的完整占地。",
        -32002: "缩小区域、减少返回列表 limit 或分批操作；按各工具的面积上限。",
        -32003: "先重新观察并核对待办，确认上次指令结果后再决定重试。",
        -32004: "用 list_buildings 搜索建筑 ID，再用 get_building 核对详情。",
        -32005: "管线类建筑（电线、气/液管、自动化线、运输轨道）请改用 build_utility_path 工具下单。",
        -32006: "用 list_buildings(only_available=true) 查看当前可用建筑。",
        -32007: "重新查询对应的列表或详情，使用当前游戏提供的 ID。",
        -32008: "查看游戏状态及 data.reason，满足条件后再操作。",
    }
    hint = hints.get(exc.code, "重新观察当前状态后检查本次操作结果。")
    return f"桥接错误 {exc.code}：{exc.message}{detail}\n{hint}"


class McpSession:
    def __init__(self, host: str, port: int, *, connect_timeout: float = 5, request_timeout: float = 15) -> None:
        self.events = EventBuffer(capacity=500)
        self.client = BridgeClient(
            host, port, event_sink=self.events.push, disconnect_sink=self.events.notify,
            connect_timeout=connect_timeout, request_timeout=request_timeout,
        )
        self.history = ObservationHistory()
        self._connection_lock = asyncio.Lock()
        self._mutation_lock = asyncio.Lock()
        self._wait_lock = asyncio.Lock()
        self._subscribed_hello: HelloResult | None = None

    async def ensure_connected(self) -> HelloResult:
        async with self._connection_lock:
            hello = await self.client.connect()
            if hello is not self._subscribed_hello:
                try:
                    await self.client.subscribe(["*"])
                except BaseException:
                    await self.client.close()
                    raise
                self._subscribed_hello = hello
            return hello

    async def close(self, *, failed_hello: HelloResult | None = None) -> None:
        async with self._connection_lock:
            if failed_hello is None or self.client.hello is failed_hello:
                await self.client.close()

    async def _run(self, action: Callable[[], Awaitable[Any]]) -> Any:
        hello = None
        try:
            hello = await self.ensure_connected()
            return await action()
        except ValueError as exc:
            return f"参数非法：{exc}"
        except BridgeError as exc:
            return bridge_error_text(exc)
        except (OSError, BridgeDisconnected, TimeoutError):
            if hello is not None:
                await self.close(failed_hello=hello)
            return "无法连接缺氧桥接服务，或连接已断开。先重新观察并核对待办，再决定是否重试。" + START_HELP

    async def run(self, action: Callable[[], Awaitable[Any]], *, mutation: bool = False) -> Any:
        if mutation:
            async with self._mutation_lock:
                return await self._run(action)
        return await self._run(action)

    async def invoke(self, method: str, params: JsonObject | None = None) -> Any:
        return await self.run(
            lambda: self.client.call(method, params),
            mutation=method in CHANGE_METHODS or (method == "bridge.stats" and bool((params or {}).get("reset"))),
        )

    async def capabilities(self) -> JsonObject:
        # The in_game flag in the original handshake may be stale.
        hello = await self.client.call("bridge.hello", {"client": self.client.client, "protocol": self.client.protocol})
        return {
            "bridge": hello, "missing_methods": sorted(set(METHODS) - set(hello["capabilities"])),
            "note": "bridge.capabilities 是当前服务端声明的方法；MCP 组合工具使用这些方法。",
        }


    async def wait_for_event(self, events: list[str], timeout_seconds: float = 30) -> Any:
        if not 0 <= timeout_seconds <= 300:
            return "参数非法：timeout_seconds 必须在 0 到 300 秒之间。"
        if events != ["*"] and any(event not in EVENTS for event in events):
            return "参数非法：events 必须是支持的事件名子集或 ['*']。"
        async with self._wait_lock:
            hello = self.client.hello
            try:
                if not self.events.has_match(events):
                    hello = await self.ensure_connected()
                return await self.events.wait(events, timeout_seconds, lambda: self.client.connected)
            except BridgeError as exc:
                return bridge_error_text(exc)
            except (OSError, BridgeDisconnected, TimeoutError):
                if hello is not None:
                    await self.close(failed_hello=hello)
                return "桥接连接已断开或无法连接；下次调用将自动重连。" + START_HELP

    async def wait(
        self, game_seconds: float = 60, *, until_orders_done: bool = False,
        stop_on_alert: bool = True, real_timeout_seconds: float = 120,
    ) -> Any:
        try:
            self.client.validate_wait_parameters(
                game_seconds, until_orders_done, stop_on_alert, real_timeout_seconds,
            )
        except ValueError as exc:
            return f"参数非法：{exc}"
        deadline = asyncio.get_running_loop().time() + real_timeout_seconds
        acquired = False
        try:
            async with asyncio.timeout_at(deadline):
                await self._wait_lock.acquire()
                acquired = True
                await self.ensure_connected()
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError
            return await self.client.wait(
                game_seconds, until_orders_done=until_orders_done, stop_on_alert=stop_on_alert,
                real_timeout_seconds=remaining, event_buffer=self.events,
            )
        except (OSError, BridgeDisconnected, TimeoutError) as exc:
            return {
                "reason": "timeout" if isinstance(exc, TimeoutError) else "disconnected",
                "elapsed_game_seconds": 0.0, "events": [],
                "counts": {"dig": 0, "build": 0, "deconstruct": 0}, "counts_known": False, "world_id": None,
            }
        except BridgeError as exc:
            return bridge_error_text(exc)
        finally:
            if acquired:
                self._wait_lock.release()
