"""Search character maps without transferring or inspecting every cell."""

from collections import Counter
from itertools import groupby

from .bridge_client import BridgeClient
from .geometry import Rectangle, world_rect
from .protocol import JsonObject, Overlay

# Every tile respects the existing bridge limit. The tool caps work and output separately.
MAX_SCAN_CELLS = 65536
MAX_RUNS = 1000
SYMBOLS = {
    "base": "?@PB=H+x#~., ",
    "oxygen": "?#0123456789",
    "temperature": "? 0123456789",
    "disease": "?.123456789",
    "radiation": "?.123456789",
}


async def scan_map(
    client: BridgeClient, rect: JsonObject, symbols: str = "", *,
    overlay: Overlay = "base", limit: int = 100, offset: int = 0,
) -> JsonObject:
    region = Rectangle.parse(rect)
    if region.size > MAX_SCAN_CELLS:
        raise ValueError(f"扫描区域最多包含 {MAX_SCAN_CELLS} 格")
    if overlay not in SYMBOLS:
        raise ValueError("overlay 必须为 base、oxygen、temperature、disease 或 radiation")
    if not isinstance(symbols, str) or any(symbol not in SYMBOLS[overlay] for symbol in symbols):
        raise ValueError("symbols 必须是当前图层的字符")
    if type(limit) is not int or not 1 <= limit <= MAX_RUNS:
        raise ValueError(f"limit 必须在 1 到 {MAX_RUNS} 之间")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset 必须是非负整数")
    epoch = client.generation
    summary = await client.get_summary()
    if not world_rect(summary).contains_rect(region):
        raise ValueError("扫描区域超出全局 world 的范围")
    # Assemble rows across tile boundaries before compressing them into runs.
    rows: list[list[str]] = [[] for _ in range(region.h)]
    legend: dict[str, str] = {}
    for tile in region.tiles():
        area = await client.view_area(tile.x, tile.y, tile.w, tile.h, overlay)
        legend.update(area["legend"])
        for dy, row in enumerate(reversed(area["rows"])):
            rows[tile.y - region.y + dy].append(row)
    if client.generation != epoch:
        raise ValueError("扫描期间存档或连接发生变化，请重新扫描")
    counts: Counter[str] = Counter()
    matches: list[JsonObject] = []
    matched_cells = total_runs = 0
    selected = set(symbols)
    for dy, parts in enumerate(rows):
        row = "".join(parts)
        counts.update(row)
        x = region.x
        for symbol, group in groupby(row):
            length = sum(1 for _ in group)
            if symbol in selected:
                matched_cells += length
                if offset <= total_runs < offset + limit:
                    matches.append({"x": x, "y": region.y + dy, "w": length, "h": 1, "symbol": symbol})
                total_runs += 1
            x += length
    next_offset = offset + len(matches)
    return {
        "rect": region.as_dict(), "overlay": overlay, "counts": dict(sorted(counts.items())),
        "legend": legend, "matched_cells": matched_cells, "total_runs": total_runs,
        "matches": matches, "next_offset": next_offset if next_offset < total_runs else None,
        "cycle": summary["cycle"], "time_in_cycle": summary["time_in_cycle"],
        "note": "matches 为水平连续格子，按 y、x 升序。未探索格为 ?；地图分块读取可能跨帧，分页时游戏变化可能改变结果。",
    }
