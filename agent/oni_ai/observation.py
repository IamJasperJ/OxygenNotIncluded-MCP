"""Read-only workflows composed from the existing bridge protocol."""

from typing import Any

from .bridge_client import BridgeClient
from .geometry import Rectangle, area_cells, check_bounds
from .protocol import BridgeError, INTERNAL_ERROR, JsonObject, OUT_OF_BOUNDS, Overlay


async def observe(
    client: BridgeClient, *, w: int = 41, h: int = 25,
    x: int | None = None, y: int | None = None,
    overlay: Overlay = "base", order_limit: int = 20,
) -> JsonObject:
    if type(w) is not int or type(h) is not int or w <= 0 or h <= 0 or w * h > 4096:
        raise ValueError("宽高必须为正整数，面积最多 4096 格")
    if (x is None) != (y is None) or any(type(value) is not int for value in (x, y) if value is not None):
        raise ValueError("x、y 必须同时提供整数，或同时省略")
    if overlay not in ("base", "oxygen", "temperature", "disease", "radiation"):
        raise ValueError("overlay 必须为 base、oxygen、temperature、disease 或 radiation")
    if type(order_limit) is not int or not 1 <= order_limit <= 1000:
        raise ValueError("order_limit 必须为 1 到 1000 的整数")
    summary = await client.get_summary()
    return await observe_from_summary(
        client, summary, w=w, h=h, x=x, y=y, overlay=overlay, order_limit=order_limit,
    )


async def observe_from_summary(
    client: BridgeClient, summary: JsonObject, *, w: int, h: int,
    x: int | None = None, y: int | None = None, overlay: Overlay, order_limit: int,
) -> JsonObject:
    world = summary["active_world"]
    width, height = min(w, world["w"]), min(h, world["h"])
    if x is None:
        bounds = Rectangle.parse(world)

        def inside(point: JsonObject) -> bool:
            return bounds.contains(point["x"], point["y"])

        pod = summary["printing_pod"]
        dupes = [dupe for dupe in summary["duplicants"] if inside(dupe)]
        focus = pod if pod is not None and inside(pod) else next(iter(dupes), None)
        if focus is None:
            focus = {"x": world["x"] + world["w"] // 2, "y": world["y"] + world["h"] // 2}
        x = max(world["x"], min(focus["x"] - width // 2, world["x"] + world["w"] - width))
        y = max(world["y"], min(focus["y"] - height // 2, world["y"] + world["h"] - height))
    else:
        assert y is not None
        if not (world["x"] <= x < world["x"] + world["w"] and world["y"] <= y < world["y"] + world["h"]):
            raise ValueError("地图左下角必须在 active_world 内")
        width = min(width, world["x"] + world["w"] - x)
        height = min(height, world["y"] + world["h"] - y)
    assert y is not None
    capabilities = client.hello["capabilities"] if client.hello else []
    if "world.snapshot" in capabilities and "orders.list" in capabilities:
        native = await client.management.read_snapshot(
            {"x": x, "y": y, "w": width, "h": height}, [overlay], order_limit,
        )
        if native["summary"]["active_world"] != world:
            raise ValueError("读取期间当前星体发生变化，请重新观察")
        return {"summary": native["summary"], "map": native["maps"][0], "orders": native["orders"],
                "same_frame": True, "note": "同一次主线程调度读取；摘要中的氧气和警报仍可能使用游戏缓存。"}
    area = await client.view_area(x, y, width, height, overlay)
    orders = None
    if client.hello is not None and "orders.list" in client.hello["capabilities"]:
        orders = await client.list_orders(limit=order_limit)
    return {
        "summary": summary, "map": area, "orders": orders, "same_frame": False,
        "note": "各部分依次读取，游戏运行时可能跨帧；orders=null 表示当前 mod 未提供待办查询。",
    }


async def inspect_area(client: BridgeClient, area: JsonObject) -> JsonObject:
    cells = area_cells(area)
    epoch = client.generation
    summary = await client.get_summary()
    check_bounds(cells, summary)
    capabilities = client.hello["capabilities"] if client.hello else []
    native = "world.inspect_many" in capabilities
    if native:
        results = (await client.management.inspect_many({"cells": [list(point) for point in cells]}))["cells"]
    else:
        # Sequential reads keep the main-thread queue bounded on older mods.
        results = [await client.inspect(x, y) for x, y in cells]
    if client.generation != epoch:
        raise ValueError("检查期间存档或连接发生变化，请重新检查")
    return {
        "cells": results, "count": len(results),
        "note": ("同一次主线程调度读取；" if native else "逐格读取可能跨帧；")
        + "按输入去重顺序返回，未探索格只返回坐标和 explored=false。",
    }


async def _preview_single_cell_batch(
    client: BridgeClient, building: str, cells: list[tuple[int, int]],
    orientation: str, materials: list[str] | None,
) -> list[JsonObject]:
    result = await client.build(
        building, area={"cells": [list(point) for point in cells]},
        orientation=orientation, materials=materials, dry_run=True,
    )
    skipped = {(item["x"], item["y"]): item for item in result["skipped"]}
    # At most 50 cells per batch, so the protocol must return every skipped cell.
    # A malformed/incomplete result must not be interpreted as successful placement.
    if (len(skipped) != result["skipped_total"]
            or set(skipped).difference(cells)
            or result["placed"] + len(skipped) != len(cells)):
        raise BridgeError(INTERNAL_ERROR, "批量建造预检结果不完整")
    entries: list[JsonObject] = []
    for x, y in cells:
        item = skipped.get((x, y))
        entries.append({
            "x": x, "y": y,
            "result": {
                "placed": 0 if item else 1, "dry_run": True, "materials": result["materials"],
                "footprint": {"x": x, "y": y, "w": 1, "h": 1},
                "skipped_total": int(item is not None),
                "reasons": {item["reason"]: 1} if item else {},
                "skipped": [item] if item else [],
            },
        })
    return entries


async def find_build_locations(
    client: BridgeClient, building: str, area: JsonObject, *,
    orientation: str = "Neutral", materials: list[str] | None = None, limit: int = 10,
) -> JsonObject:
    cells = area_cells(area)
    if type(limit) is not int or not 1 <= limit <= 64:
        raise ValueError("limit 必须为 1 到 64 的整数")
    epoch = client.generation
    summary = await client.get_summary()
    check_bounds(cells, summary)
    candidates: list[dict[str, Any]] = []
    rejected: list[JsonObject] = []
    checked = 0
    batch = False
    capabilities = client.hello["capabilities"] if client.hello else []
    detail = None
    if "db.get_building" in capabilities:
        detail = await client.get_building(building)
        batch = detail["w"] == detail["h"] == 1
    if "orders.preview_many" in capabilities and detail is not None:
        bw, bh = detail["w"], detail["h"]
        if orientation in ("R90", "R270"):
            bw, bh = bh, bw
        world_w, world_h = summary["world"]["width"], summary["world"]["height"]
        in_bounds = [(x, y) for x, y in cells if x + bw <= world_w and y + bh <= world_h]
        if in_bounds:
            batch_res = await client.preview_many(
                building, [list(pt) for pt in in_bounds],
                orientation=orientation, materials=materials,
            )
            mats = batch_res["materials"]
            preview_map: dict[tuple[int, int], JsonObject] = {}
            for row in batch_res["results"]:
                placed = row["placed"]
                skipped_list: list[JsonObject] = []
                reasons_map: dict[str, int] = {}
                if not placed:
                    reason = row["reason"]
                    reasons_map[reason] = 1
                    item: JsonObject = {"x": row["x"], "y": row["y"], "reason": reason}
                    if "detail" in row:
                        item["detail"] = row["detail"]
                    skipped_list.append(item)
                preview_map[(row["x"], row["y"])] = {
                    "placed": placed, "dry_run": True, "materials": mats,
                    "footprint": row["footprint"],
                    "skipped_total": 0 if placed else 1,
                    "reasons": reasons_map, "skipped": skipped_list,
                }
            for x, y in cells:
                checked += 1
                if (x, y) not in preview_map:
                    rejected.append({
                        "x": x, "y": y,
                        "error": {"code": OUT_OF_BOUNDS, "message": "坐标或区域越界", "data": None},
                    })
                    continue
                res = preview_map[(x, y)]
                if res["placed"]:
                    candidates.append({"x": x, "y": y, "result": res})
                else:
                    rejected.append({"x": x, "y": y, "result": res})
                if len(candidates) >= limit:
                    break
            batch = True
    while checked < len(cells) and len(candidates) < limit:
        if batch:
            # The maximum possible successes in a batch cannot exceed the remaining result limit.
            size = min(50, limit - len(candidates), len(cells) - checked)
            entries = await _preview_single_cell_batch(
                client, building, cells[checked:checked + size], orientation, materials,
            )
            checked += len(entries)
            for entry in entries:
                (candidates if entry["result"]["placed"] else rejected).append(entry)
            continue
        x, y = cells[checked]
        try:
            result = await client.build(
                building, x=x, y=y, orientation=orientation, materials=materials, dry_run=True,
            )
        except BridgeError as exc:
            if exc.code != OUT_OF_BOUNDS:
                raise
            checked += 1
            rejected.append({
                "x": x, "y": y,
                "error": {"code": exc.code, "message": exc.message, "data": exc.data},
            })
            continue
        checked += 1
        if result["placed"]:
            candidates.append({"x": x, "y": y, "result": result})
        else:
            rejected.append({"x": x, "y": y, "result": result})
        if len(candidates) >= limit:
            break
    end_summary = await client.get_summary()
    if client.generation != epoch or summary["active_world"] != end_summary["active_world"]:
        raise ValueError("选址期间存档、星体或连接发生变化，请重新选址")
    return {
        "building": building, "orientation": orientation,
        "candidates": candidates, "rejected": rejected, "checked": checked,
        "remaining": len(cells) - checked,
        "batched": batch,
        "note": "每个位置独立 dry_run；支持 orders.preview_many 时单次批量预检全部坐标，旧版 mod 对 1×1 建筑回退为分批预检。候选可能互相重叠，正式建造时游戏会重新校验。材料不足仍可能允许放置。",
    }
