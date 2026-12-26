"""Concurrent asyncio NDJSON JSON-RPC bridge client."""

import asyncio
import json
import math
from collections.abc import Callable
from typing import Any, cast

from .event_buffer import EventBuffer
from .management_client import ManagementClient
from .protocol import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_LINE_BYTES,
    PROTOCOL,
    BatchOrderResult,
    BuildResult,
    BuildingDetails,
    BuildingList,
    BridgeDisconnected,
    BridgeError,
    CancelOrdersResult,
    Event,
    HelloResult,
    InspectResult,
    JsonObject,
    ListOrdersResult,
    NOT_IN_GAME,
    METHOD_NOT_FOUND,
    OrderCounts,
    Overlay,
    SetPriorityResult,
    StatsResult,
    SubscribeResult,
    SummaryResult,
    TimeState,
    UnexploredResult,
    ViewAreaResult,
    WaitReason,
    WaitResult,
)


class BridgeClient:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        client: str = "oni-ai-python",
        protocol: int = PROTOCOL,
        event_sink: Callable[[Event], None] | None = None,
        disconnect_sink: Callable[[], None] | None = None,
        connect_timeout: float = 5.0,
        request_timeout: float = 15.0,
    ) -> None:
        if not (math.isfinite(connect_timeout) and connect_timeout > 0
                and math.isfinite(request_timeout) and request_timeout > 0):
            raise ValueError("连接和请求超时必须是正的有限秒数")
        self.connect_timeout = connect_timeout
        self.request_timeout = request_timeout
        self._event_sink = event_sink
        self._disconnect_sink = disconnect_sink
        self.host, self.port = host, port
        self.client, self.protocol = client, protocol
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._events: asyncio.Queue[Event | BridgeDisconnected] = asyncio.Queue(maxsize=500)
        self._buffer = EventBuffer(capacity=500)
        self._subscribed = False
        self._next_id = 0
        self._connect_lock = asyncio.Lock()
        self.hello: HelloResult | None = None
        self.generation = 0
        self.management = ManagementClient(self)

    @property
    def connected(self) -> bool:
        return (
            self._writer is not None
            and not self._writer.is_closing()
            and self._reader_task is not None
            and not self._reader_task.done()
        )

    async def connect(self) -> HelloResult:
        async with self._connect_lock:
            if self.connected and self.hello is not None:
                return self.hello
            await self._close()
            self._events = asyncio.Queue(maxsize=500)
            self.generation += 1
            reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, limit=MAX_LINE_BYTES + 1),
                self.connect_timeout,
            )
            self._reader_task = asyncio.create_task(self._read(reader))
            try:
                self.hello = cast(
                    HelloResult,
                    await self.call("bridge.hello", {"client": self.client, "protocol": self.protocol}),
                )
                return self.hello
            except BaseException:
                await self._close()
                raise

    def _enqueue_event(self, event: Event | BridgeDisconnected) -> None:
        if self._events.full():
            self._events.get_nowait()
        self._events.put_nowait(event)

    async def _read(self, reader: asyncio.StreamReader) -> None:
        error = BridgeDisconnected("桥接连接已断开")
        try:
            while line := await reader.readline():
                message = json.loads(line)
                if "id" in message:
                    future = self._pending.get(message["id"])
                    if future is not None and not future.done():
                        if "error" in message:
                            e = message["error"]
                            future.set_exception(BridgeError(e["code"], e["message"], e.get("data")))
                        else:
                            future.set_result(message["result"])
                elif message.get("method", "").startswith("event."):
                    if message["method"] in ("event.game_loaded", "event.game_unloaded", "event.world_changed"):
                        self.generation += 1
                    self._buffer.push(message)
                    if self._event_sink is None:
                        self._enqueue_event(message)
                    else:
                        self._event_sink(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = BridgeDisconnected(f"桥接连接读取失败：{exc}")
        finally:
            self.generation += 1
            for future in tuple(self._pending.values()):
                if not future.done():
                    future.set_exception(error)
            self._enqueue_event(error)
            self._buffer.notify()
            if self._writer is not None:
                self._writer.close()
            if self._disconnect_sink is not None:
                self._disconnect_sink()

    async def call(self, method: str, params: JsonObject | None = None) -> Any:
        if not self.connected:
            raise BridgeDisconnected("桥接尚未连接")
        self._next_id += 1
        request_id = self._next_id
        future = asyncio.get_running_loop().create_future()
        payload = (json.dumps(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params if params is not None else {},
            },
            ensure_ascii=False,
            allow_nan=False,
        ) + "\n").encode()
        if len(payload) - 1 > MAX_LINE_BYTES:
            raise ValueError("请求超过 1 MiB")
        self._pending[request_id] = future
        try:
            assert self._writer is not None
            async with asyncio.timeout(self.request_timeout):
                self._writer.write(payload)
                await self._writer.drain()
                return await future
        except (TimeoutError, BridgeDisconnected):
            raise
        except OSError as exc:
            raise BridgeDisconnected("桥接发送失败") from exc
        finally:
            self._pending.pop(request_id, None)
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()

    async def close(self) -> None:
        async with self._connect_lock:
            await self._close()

    async def _close(self) -> None:
        if self._writer is not None:
            self._writer.close()
        if self._reader_task is not None:
            self._reader_task.cancel()
            await asyncio.gather(self._reader_task, return_exceptions=True)
        for future in tuple(self._pending.values()):
            if not future.done():
                future.set_exception(BridgeDisconnected("桥接连接已关闭"))
        self._enqueue_event(BridgeDisconnected("桥接连接已关闭"))
        if self._writer is not None:
            try:
                await asyncio.wait_for(self._writer.wait_closed(), self.connect_timeout)
            except (OSError, TimeoutError):
                pass
        self._writer = None
        self._reader_task = None
        self._subscribed = False
        self.hello = None

    async def __aenter__(self) -> "BridgeClient":
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def next_event(self, timeout: float | None = None) -> Event:
        event = await asyncio.wait_for(self._events.get(), timeout)
        if isinstance(event, BridgeDisconnected):
            self._enqueue_event(event)
            raise event
        return event

    async def stats(self, reset: bool = False) -> StatsResult:
        return await self.call("bridge.stats", {"reset": reset})

    async def get_summary(self) -> SummaryResult:
        """Read global state and the current active-world rectangle and diagnostics."""
        return await self.call("game.get_summary")

    async def pause(self) -> TimeState:
        return await self.call("time.pause")

    async def resume(self) -> TimeState:
        return await self.call("time.resume")

    async def set_speed(self, speed: int) -> TimeState:
        return await self.call("time.set_speed", {"speed": speed})

    async def view_area(
        self, x: int, y: int, w: int, h: int, overlay: Overlay = "base"
    ) -> ViewAreaResult:
        return await self.call("world.view_area", {"x": x, "y": y, "w": w, "h": h, "overlay": overlay})

    async def inspect(self, x: int, y: int) -> InspectResult | UnexploredResult:
        return await self.call("world.inspect", {"x": x, "y": y})

    async def subscribe(self, events: list[str]) -> SubscribeResult:
        result = await self.call("events.subscribe", {"events": events})
        self._subscribed = True
        return result

    async def dig(self, area: JsonObject, priority: int = 5) -> BatchOrderResult:
        return await self.call("orders.dig", {"area": area, "priority": priority})

    async def deconstruct(self, area: JsonObject, include_utilities: bool = False) -> BatchOrderResult:
        return await self.call("orders.deconstruct", {"area": area, "include_utilities": include_utilities})

    async def list_buildings(self, only_available: bool = True, query: str = "") -> BuildingList:
        return await self.call("db.list_buildings", {"only_available": only_available, "query": query})

    async def get_building(self, id: str) -> BuildingDetails:
        return await self.call("db.get_building", {"id": id})

    async def build(
        self, building: str, *, x: int | None = None, y: int | None = None,
        area: JsonObject | None = None, orientation: str = "Neutral",
        materials: list[str] | None = None, priority: int = 5, dry_run: bool = False,
    ) -> BuildResult:
        params: JsonObject = {
            "building": building, "orientation": orientation, "priority": priority, "dry_run": dry_run,
        }
        for key, value in (("x", x), ("y", y), ("area", area), ("materials", materials)):
            if value is not None:
                params[key] = value
        return await self.call("orders.build", params)

    async def preview_many(
        self, building: str, points: list[list[int]], *,
        orientation: str = "Neutral", materials: list[str] | None = None,
    ) -> JsonObject:
        params: JsonObject = {"building": building, "points": points, "orientation": orientation}
        if materials is not None:
            params["materials"] = materials
        return await self.call("orders.preview_many", params)

    async def cancel_orders(
        self, area: JsonObject, types: list[str] | None = None
    ) -> CancelOrdersResult:
        params: JsonObject = {"area": area}
        if types is not None:
            params["types"] = types
        return await self.call("orders.cancel", params)

    cancel = cancel_orders

    async def set_priority(self, area: JsonObject, priority: int) -> SetPriorityResult:
        return await self.call("orders.set_priority", {"area": area, "priority": priority})

    async def list_orders(
        self, types: list[str] | None = None, limit: int = 200
    ) -> ListOrdersResult:
        params: JsonObject = {"limit": limit}
        if types is not None:
            params["types"] = types
        return await self.call("orders.list", params)

    @staticmethod
    def validate_wait_parameters(
        game_seconds: float, until_orders_done: bool,
        stop_on_alert: bool, real_timeout_seconds: float,
    ) -> None:
        for name, value in (("game_seconds", game_seconds),
                            ("real_timeout_seconds", real_timeout_seconds)):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"{name} 必须是有限数字")
        if game_seconds < 0:
            raise ValueError("game_seconds 必须非负")
        if not 0 < real_timeout_seconds <= 300:
            raise ValueError("real_timeout_seconds 必须大于 0 且不超过 300")
        if type(until_orders_done) is not bool or type(stop_on_alert) is not bool:
            raise ValueError("until_orders_done 和 stop_on_alert 必须是布尔值")

    async def wait(
        self,
        game_seconds: float = 60,
        *,
        until_orders_done: bool = False,
        stop_on_alert: bool = True,
        real_timeout_seconds: float = 120,
        event_buffer: EventBuffer | None = None,
    ) -> WaitResult:
        self.validate_wait_parameters(
            game_seconds, until_orders_done, stop_on_alert, real_timeout_seconds,
        )
        buf = event_buffer if event_buffer is not None else self._buffer
        loop = asyncio.get_running_loop()
        deadline = loop.time() + real_timeout_seconds
        counts: OrderCounts = {"dig": 0, "build": 0, "deconstruct": 0}
        elapsed_game = 0.0
        counts_known = False
        start_seq = buf.mark()
        world_id: int | None = None
        epoch = self.generation

        def finish(reason: WaitReason, *, message: str | None = None) -> WaitResult:
            arrived = buf.since(start_seq)
            collected = [ev for _, ev in arrived]
            consumed_seqs: set[int] = set()
            for seq, ev in arrived:
                m = ev["method"]
                p = ev.get("params", {})
                if m == "event.pause_changed" and p.get("paused") is True:
                    consumed_seqs.add(seq)
                elif until_orders_done and m == "event.orders_drained" and p.get("world_id") == world_id:
                    consumed_seqs.add(seq)
                elif stop_on_alert and m == "event.alert" and p.get("severity") in ("warning", "critical"):
                    consumed_seqs.add(seq)
            buf.consume_seqs(consumed_seqs)
            res: WaitResult = {
                "reason": reason,
                "elapsed_game_seconds": elapsed_game,
                "events": collected,
                "counts": counts,
                "counts_known": counts_known,
                "world_id": world_id,
            }
            if message is not None:
                res["message"] = message
            return res

        def event_stop_reason() -> WaitReason | None:
            for _, ev in buf.since(start_seq):
                m = ev["method"]
                p = ev.get("params", {})
                if stop_on_alert and m == "event.alert" and p.get("severity") in ("warning", "critical"):
                    return "alert"
                if m == "event.pause_changed" and p.get("paused") is True:
                    return "paused"
                if (until_orders_done and m == "event.orders_drained"
                        and p.get("world_id") == world_id):
                    return "orders_done"
                if m == "event.game_unloaded":
                    return "disconnected"
            return None

        if not self.connected:
            return finish("disconnected")
        supports_orders = self.hello is not None and "orders.list" in self.hello["capabilities"]
        if until_orders_done and not supports_orders:
            raise BridgeError(METHOD_NOT_FOUND, "当前 mod 未提供待办查询；无法等待待办清空")

        async def read_state() -> tuple[SummaryResult, OrderCounts | None]:
            current = await asyncio.wait_for(self.get_summary(), max(0.001, deadline - loop.time()))
            pending = None
            if supports_orders:
                result = await asyncio.wait_for(self.list_orders(limit=1), max(0.001, deadline - loop.time()))
                pending = result["counts"]
            return current, pending

        try:
            if self._event_sink is None and not self._subscribed:
                await asyncio.wait_for(self.subscribe(["*"]), max(0.001, deadline - loop.time()))

            summary, pending = await read_state()
        except TimeoutError:
            return finish("timeout")
        except (BridgeDisconnected, OSError):
            return finish("disconnected")
        except BridgeError as exc:
            if exc.code == NOT_IN_GAME:
                return finish("disconnected", message="存档已卸载")
            raise

        if self.generation != epoch:
            return finish("disconnected", message="存档或连接发生变化")
        if pending is not None:
            counts = pending
            counts_known = True
        world_id = summary["active_world"]["id"]
        start_game_time = (summary["cycle"] - 1) * 600.0 + summary["time_in_cycle"]
        if summary["paused"]:
            return finish("paused", message="游戏已暂停，时间不会前进")
        if until_orders_done and sum(counts.values()) == 0:
            return finish("orders_done")
        if game_seconds <= 0:
            return finish("time")

        last_poll = loop.time()
        while True:
            buf.clear_notification()
            if self.generation != epoch:
                return finish("disconnected", message="存档或连接发生变化")
            reason = event_stop_reason()
            if reason is not None:
                try:
                    s2, pending = await read_state()
                    if self.generation != epoch or s2["active_world"]["id"] != world_id:
                        return finish("disconnected", message="存档、连接或当前星体发生变化")
                    elapsed_game = max(0.0, ((s2["cycle"] - 1) * 600.0 + s2["time_in_cycle"]) - start_game_time)
                    if pending is not None:
                        counts = pending
                        counts_known = True
                except (TimeoutError, BridgeDisconnected, OSError, BridgeError):
                    pass
                return finish(
                    reason,
                    message="游戏已暂停，时间不会前进" if reason == "paused" else None,
                )
            if not self.connected or self.generation != epoch:
                return finish("disconnected", message="存档或连接发生变化")
            now = loop.time()
            remaining_real = deadline - now
            if remaining_real <= 0:
                return finish("timeout")
            wait_for_poll = (last_poll + 1.0) - now
            if wait_for_poll > 0:
                try:
                    await buf.wait_for_change(min(wait_for_poll, remaining_real))
                except TimeoutError:
                    pass
                if not self.connected:
                    return finish("disconnected")
                if event_stop_reason() is not None:
                    continue
                if loop.time() < last_poll + 1.0 and loop.time() < deadline:
                    continue
            if not self.connected or self.generation != epoch:
                return finish("disconnected", message="存档或连接发生变化")
            if loop.time() >= deadline:
                return finish("timeout")
            try:
                summary, pending = await read_state()
                last_poll = loop.time()
            except TimeoutError:
                return finish("timeout")
            except (BridgeDisconnected, OSError):
                return finish("disconnected")
            except BridgeError as exc:
                if exc.code == NOT_IN_GAME:
                    return finish("disconnected", message="存档已卸载")
                raise

            if self.generation != epoch or summary["active_world"]["id"] != world_id:
                return finish("disconnected", message="存档、连接或当前星体发生变化")
            elapsed_game = max(
                0.0, ((summary["cycle"] - 1) * 600.0 + summary["time_in_cycle"]) - start_game_time
            )
            if pending is not None:
                counts = pending
                counts_known = True
            reason = event_stop_reason()
            if reason is not None:
                return finish(
                    reason,
                    message="游戏已暂停，时间不会前进" if reason == "paused" else None,
                )
            if summary["paused"]:
                return finish("paused", message="游戏已暂停，时间不会前进")
            if until_orders_done and sum(counts.values()) == 0:
                return finish("orders_done")
            if elapsed_game >= game_seconds:
                return finish("time")
            if loop.time() >= deadline:
                return finish("timeout")
