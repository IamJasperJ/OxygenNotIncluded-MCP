import asyncio
import json
import pytest
from oni_ai.bridge_client import BridgeClient
from oni_ai.mock_game import MockGame, MockBridgeServer
from oni_ai.protocol import *
from oni_ai.render import render_view


@pytest.fixture
async def server():
    async with MockBridgeServer(port=0) as server:
        yield server


@pytest.fixture
async def client(server):
    async with BridgeClient(port=server.port) as client:
        yield client


async def raw(port, payload):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(payload)
    await writer.drain()
    reply = json.loads(await reader.readline())
    writer.close()
    await writer.wait_closed()
    return reply


async def test_handshake(server, client):
    assert client.hello["protocol"] == 0
    assert set(client.hello["capabilities"]) == set(METHODS)
    assert await client.connect() == client.hello
    async with asyncio.timeout(2):
        with pytest.raises(BridgeError) as error:
            await BridgeClient(port=server.port, protocol=1).connect()
    assert error.value.code == INVALID_REQUEST
    response = await raw(server.port, b'{"jsonrpc":"2.0","id":1,"method":"game.get_summary"}\n')
    assert response["error"]["code"] == INVALID_REQUEST


async def test_methods(client, server):
    summary = await client.get_summary()
    assert summary["world"] == {"width": 64, "height": 48}
    assert len(summary["duplicants"]) == 3
    assert await client.pause() == {"paused": True, "speed": 1}
    server.game.advance(100)
    assert (await client.get_summary())["time_in_cycle"] == 0
    assert await client.set_speed(3) == {"paused": True, "speed": 3}
    assert await client.resume() == {"paused": False, "speed": 3}
    server.game.advance(10)
    assert (await client.get_summary())["time_in_cycle"] == 30
    for overlay in ("base", "oxygen", "temperature"):
        area = await client.view_area(22, 16, 21, 17, overlay)
        assert len(area["rows"]) == 17 and all(len(row) == 21 for row in area["rows"])
        assert set(area["legend"]) == set("".join(area["rows"]))
    cell = await client.inspect(32, 22)
    assert cell["buildings"][0]["id"] == "Headquarters"
    assert await client.inspect(0, 0) == dict(x=0, y=0, explored=False)
    assert "~" in "".join((await client.view_area(24, 18, 17, 13))["rows"])


async def test_rows_bounds_and_params(client):
    area = await client.view_area(24, 18, 17, 13)
    for row_index, row in enumerate(area["rows"]):
        for dx, symbol in enumerate(row):
            cell = await client.inspect(24 + dx, 30 - row_index)
            if symbol == "@":
                assert cell["duplicants"]
            if symbol == "~":
                assert cell["state"] == "liquid"
    cases = [
        ("unknown", {}, METHOD_NOT_FOUND, None),
        ("time.set_speed", {"speed": 0}, INVALID_PARAMS, "speed"),
        ("time.set_speed", {"speed": True}, INVALID_PARAMS, "speed"),
        ("world.inspect", {"x": 1.0, "y": 1}, INVALID_PARAMS, "x"),
        ("world.inspect", {"x": -1, "y": 1}, OUT_OF_BOUNDS, None),
        ("world.view_area", dict(x=0, y=0, w=65, h=64), AREA_TOO_LARGE, None),
        ("world.view_area", dict(x=63, y=0, w=2, h=1), OUT_OF_BOUNDS, None),
        ("world.view_area", dict(x=0, y=0, w=1, h=49), OUT_OF_BOUNDS, None),
        ("world.view_area", dict(x=0, y=0, w=0, h=1), INVALID_PARAMS, "w"),
        ("world.view_area", dict(x=0, y=0, w=1, h=-1), INVALID_PARAMS, "h"),
        ("world.view_area", dict(x=0, y=0, w=1, h=1, overlay="bad"), INVALID_PARAMS, "overlay"),
        ("events.subscribe", {"events": ["bad"]}, INVALID_PARAMS, "events"),
        ("events.subscribe", {"events": ["*", "event.alert"]}, INVALID_PARAMS, "events"),
    ]
    for method, params, code, field in cases:
        with pytest.raises(BridgeError) as error:
            await client.call(method, params)
        assert error.value.code == code
        if field:
            assert error.value.data == {"field": field}


async def test_all_wire_errors(server, client):
    assert (await raw(server.port, b'no-json\n'))["error"]["code"] == PARSE_ERROR
    for payload in (b'[]\n', b'{}\n', b'{"jsonrpc":"2.0","id":true,"method":"bridge.hello"}\n'):
        assert (await raw(server.port, payload))["error"]["code"] == INVALID_REQUEST
    r, w = await asyncio.open_connection("127.0.0.1", server.port)
    w.write(b"x" * (MAX_LINE_BYTES + 1) + b"\n")
    await w.drain()
    assert json.loads(await r.readline())["error"]["code"] == INVALID_REQUEST
    assert await r.read() == b""
    w.close()
    await w.wait_closed()
    server.game.set_loaded(False)
    with pytest.raises(BridgeError) as e:
        await client.get_summary()
    assert e.value.code == NOT_IN_GAME
    assert not (await client.call("bridge.hello", dict(client="test", protocol=0)))["in_game"]
    server.dispatch_gate = asyncio.Event()
    server.dispatch_timeout = 0.01
    with pytest.raises(BridgeError) as e:
        await client.get_summary()
    assert e.value.code == MAIN_THREAD_TIMEOUT


async def test_events(client, server):
    assert (await client.subscribe(["*"]))["subscribed"] == list(EVENTS)
    await client.pause()
    event = await client.next_event(1)
    assert event["method"] == "event.pause_changed" and event["params"]["paused"]
    await client.subscribe(["event.cycle_started"])
    await client.resume()
    server.game.advance(1200)
    assert (await client.next_event(1))["params"] == {"cycle": 2, "time_in_cycle": 0}
    assert (await client.next_event(1))["params"] == {"cycle": 3, "time_in_cycle": 0}
    with pytest.raises(TimeoutError):
        await client.next_event(0.01)
    await client.subscribe(["event.alert", "event.game_loaded", "event.game_unloaded"])
    server.game.advance(1800)
    alert = await client.next_event(1)
    assert alert["params"]["kind"] == "BreathabilityDiagnostic"
    assert (await client.get_summary())["alerts"][0]["kind"] == "BreathabilityDiagnostic"
    server.game.advance(1000)
    assert (await client.next_event(1))["params"]["severity"] == "critical"
    server.game.advance(100)
    with pytest.raises(TimeoutError):
        await client.next_event(0.01)
    server.game.set_loaded(False)
    assert (await client.next_event(1))["params"] == {}
    server.game.set_loaded(True)
    assert (await client.next_event(1))["params"]["colony_name"] == "模拟殖民地"


async def test_multiple_clients_and_replace(server, client):
    async with BridgeClient(port=server.port) as other:
        await client.subscribe(["event.pause_changed"])
        await other.subscribe([])
        await other.pause()
        assert (await client.next_event(1))["method"] == "event.pause_changed"
        with pytest.raises(TimeoutError):
            await other.next_event(0.01)
        await client.subscribe([])
        await other.resume()
        with pytest.raises(TimeoutError):
            await client.next_event(0.01)


async def test_concurrency(client):
    positions = [(i % 64, i // 64) for i in range(150)]
    results = await asyncio.gather(*(client.inspect(x, y) for x, y in positions))
    assert [(r["x"], r["y"]) for r in results] == positions
    assert not client._pending


async def test_disconnect_pending_and_reconnect(server, client):
    server.dispatch_gate = asyncio.Event()
    requests = [asyncio.create_task(client.get_summary()) for _ in range(5)]
    # Every task registers its pending future before yielding to drain/response.
    await asyncio.sleep(0)
    assert len(client._pending) == 5
    for writer in tuple(server._clients):
        writer.close()
    async with asyncio.timeout(1):
        results = await asyncio.gather(*requests, return_exceptions=True)
    assert all(isinstance(result, BridgeDisconnected) for result in results)
    assert not client._pending
    server.dispatch_gate.set()
    server.dispatch_gate = None
    await client.connect()
    assert (await client.get_summary())["cycle"] == 1


async def test_close_pending(server, client):
    server.dispatch_gate = asyncio.Event()
    request = asyncio.create_task(client.get_summary())
    await asyncio.sleep(0)
    await client.close()
    with pytest.raises(BridgeDisconnected):
        await request


@pytest.mark.parametrize("x,y,w,h", [(0, 0, 21, 2), (7, 9, 25, 3), (30, 25, 1, 1), (59, 40, 5, 2)])
async def test_render_alignment(client, x, y, w, h):
    area = await client.view_area(x, y, w, h)
    lines = render_view(area).splitlines()
    prefix = max(len(str(y)), len(str(y + h - 1))) + 2
    assert lines[0] == lines[h + 3]
    assert lines[1] == lines[h + 2]
    for i, row in enumerate(area["rows"]):
        assert lines[i + 2][prefix:] == row
        assert int(lines[i + 2][:prefix]) == y + h - 1 - i
    for i in range(w):
        assert lines[1][prefix + i] == ("|" if (x + i) % 10 == 0 else "·")
        if (x + i) % 10 == 0:
            assert lines[0][prefix + i:].startswith(str(x + i))


async def test_mock_deterministic_and_loopback():
    a, b = MockGame(), MockGame()
    a.advance(1200)
    b.advance(600)
    b.advance(600)
    assert a.handle("game.get_summary", {}) == b.handle("game.get_summary", {})
    with pytest.raises(ValueError):
        MockBridgeServer(host="0.0.0.0")


async def test_concurrent_responses_reversed(server, client):
    send = server._send
    buffered = []
    def reversed_send(writer, message):
        if "result" in message and "explored" in message["result"]:
            buffered.append((writer, message))
            if len(buffered) == 20:
                for connection, response in reversed(buffered):
                    send(connection, response)
        else:
            send(writer, message)
    server._send = reversed_send
    async with asyncio.timeout(2):
        results = await asyncio.gather(*(client.inspect(x, 0) for x in range(20)))
    assert [r["x"] for r in results] == list(range(20))


async def test_raw_params_after_hello(server):
    r, w = await asyncio.open_connection("127.0.0.1", server.port)
    async def send(request):
        w.write((json.dumps(request) + "\n").encode())
        await w.drain()
        return json.loads(await r.readline())
    assert "result" in await send(dict(
        jsonrpc="2.0", id="hello", method="bridge.hello", params=dict(client="test", protocol=0)
    ))
    error = (await send(dict(jsonrpc="2.0", id=2, method="world.inspect", params=[])))["error"]
    assert error == dict(code=INVALID_PARAMS, message="参数非法", data={"field": "params"})
    w.close()
    await w.wait_closed()


@pytest.mark.parametrize("request_id", [None, 1.5, "hello"])
async def test_json_rpc_id_types(server, request_id):
    reply = await raw(server.port, (json.dumps(dict(
        jsonrpc="2.0", id=request_id, method="bridge.hello", params=dict(client="test", protocol=0)
    )) + "\n").encode())
    assert reply["id"] == request_id and reply["result"]["protocol"] == 0


async def test_timeout_does_not_apply_queued_mutation(server, client):
    server.dispatch_gate = asyncio.Event()
    server.dispatch_timeout = 0.01
    with pytest.raises(BridgeError) as error:
        await client.pause()
    assert error.value.code == MAIN_THREAD_TIMEOUT
    server.dispatch_gate.set()
    assert not (await client.get_summary())["paused"]


async def test_client_request_timeout_releases_pending_request():
    async with MockBridgeServer(port=0) as server, BridgeClient(port=server.port, request_timeout=0.05) as client:
        server.dispatch_gate = asyncio.Event()
        with pytest.raises(TimeoutError):
            await client.get_summary()
        assert not client._pending
        server.dispatch_gate.set()
        assert (await client.get_summary())["colony_name"]
