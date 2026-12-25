"""Independent loopback TCP simulation server and command-line entry point."""

import argparse
import asyncio
import ipaddress
import json
import logging
import math
from collections.abc import Callable
from typing import Any

from .mock_state import BASE_LEGEND, MockGame, integer, invalid
from .text import plain_text_message
from .protocol import (
    AREA_TOO_LARGE,
    DEFAULT_HOST,
    DEFAULT_PORT,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    MAIN_THREAD_TIMEOUT,
    MAX_LINE_BYTES,
    PARSE_ERROR,
    BridgeError,
    Event,
    JsonObject,
)


class MockBridgeServer:
    def __init__(
        self,
        game: MockGame | None = None,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        dispatch_timeout: float = 5.0,
    ) -> None:
        if not ipaddress.ip_address(host).is_loopback:
            raise ValueError("只允许回环地址")
        self.game = game if game is not None else MockGame()
        self.host, self.port = host, port
        self.dispatch_timeout = dispatch_timeout
        # Test fault injection emulates a blocked main-thread dispatcher.
        self.dispatch_gate: asyncio.Event | None = None
        self.before_handle: Callable[[str, JsonObject], None] | None = None
        self._server: asyncio.Server | None = None
        self._clients: dict[asyncio.StreamWriter, set[str]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self.game.listeners.append(self._event)

    async def start(self) -> 'MockBridgeServer':
        self._server = await asyncio.start_server(self._accept, self.host, self.port, limit=MAX_LINE_BYTES + 1)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    def _send(self, writer: asyncio.StreamWriter, message: JsonObject) -> None:
        if not writer.is_closing():
            message = plain_text_message(message)
            data = (json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n").encode()
            if len(data) - 1 > MAX_LINE_BYTES:
                if "id" not in message:
                    writer.close()
                    return
                error = {"jsonrpc": "2.0", "id": message["id"],
                         "error": {"code": AREA_TOO_LARGE, "message": "返回数据过大，请缩小查询范围或分页"}}
                data = (json.dumps(error, ensure_ascii=False) + "\n").encode()
            writer.write(data)

    def _event(self, event: Event) -> None:
        for writer, subscriptions in tuple(self._clients.items()):
            if event["method"] in subscriptions:
                self._send(writer, event)

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        self._clients[writer] = set()
        hello = False
        try:
            while True:
                request_id = None
                oversized = False
                try:
                    try:
                        line = await reader.readline()
                    except ValueError:
                        oversized = True
                        raise BridgeError(INVALID_REQUEST, "单行超过 1 MiB")
                    if not line:
                        break
                    if len(line.rstrip(b"\n")) > MAX_LINE_BYTES:
                        oversized = True
                        raise BridgeError(INVALID_REQUEST, "单行超过 1 MiB")
                    try:
                        request = json.loads(line, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                    except (ValueError, UnicodeError):
                        raise BridgeError(PARSE_ERROR, "JSON 解析失败")
                    valid_id = (
                        isinstance(request, dict)
                        and "id" in request
                        and type(request["id"]) in (int, float, str, type(None))
                        and (type(request["id"]) is not float or math.isfinite(request["id"]))
                    )
                    if valid_id:
                        request_id = request["id"]
                    if (
                        not isinstance(request, dict)
                        or request.get("jsonrpc") != "2.0"
                        or not valid_id
                        or not isinstance(request.get("method"), str)
                    ):
                        raise BridgeError(INVALID_REQUEST, "非法请求")
                    method = request["method"]
                    if not hello and method != "bridge.hello":
                        raise BridgeError(INVALID_REQUEST, "第一条请求必须是 bridge.hello")
                    params = request.get("params", {})
                    if self.dispatch_gate is not None:
                        try:
                            await asyncio.wait_for(self.dispatch_gate.wait(), self.dispatch_timeout)
                        except TimeoutError:
                            raise BridgeError(MAIN_THREAD_TIMEOUT, "主线程执行超时")
                    self.game.check_method_state(method)
                    if not isinstance(params, dict):
                        invalid("params")
                    if self.before_handle is not None:
                        self.before_handle(method, params)
                    result = self.game.handle(method, params)
                    if method == "bridge.hello":
                        hello = True
                    if method == "events.subscribe":
                        self._clients[writer] = set(result["subscribed"])
                    self._send(writer, {"jsonrpc": "2.0", "id": request_id, "result": result})
                except BridgeError as exc:
                    error: JsonObject = dict(code=exc.code, message=exc.message)
                    if exc.data is not None:
                        error["data"] = exc.data
                    self._send(writer, {"jsonrpc": "2.0", "id": request_id, "error": error})
                except Exception as exc:
                    logging.getLogger(__name__).exception("模拟桥接请求处理失败")
                    self._send(writer, {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {
                            "code": INTERNAL_ERROR,
                            "message": f"{type(exc).__name__}: {exc}",
                        },
                    })
                await writer.drain()
                if oversized:
                    break
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._clients.pop(writer, None)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            self._tasks.discard(task)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
        for writer in tuple(self._clients):
            writer.close()
        for task in tuple(self._tasks):
            task.cancel()
        await asyncio.gather(*tuple(self._tasks), return_exceptions=True)
        if self._server is not None:
            await self._server.wait_closed()
        if self._event in self.game.listeners:
            self.game.listeners.remove(self._event)

    async def __aenter__(self) -> 'MockBridgeServer':
        return await self.start()

    async def __aexit__(self, *args: Any) -> None:
        await self.close()


async def main(port: int) -> None:
    async with MockBridgeServer(port=port) as server:
        print(f"模拟桥接服务已启动：127.0.0.1:{server.port}", flush=True)
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            await asyncio.sleep(0.1)
            now = loop.time()
            server.game.advance(now - last)
            last = now

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="缺氧模拟桥接服务")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    try:
        asyncio.run(main(args.port))
    except KeyboardInterrupt:
        pass
