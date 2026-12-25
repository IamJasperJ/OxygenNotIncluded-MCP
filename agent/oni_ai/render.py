"""Character map and compact order list rendering."""

import json
from typing import Any

from .protocol import ListOrdersResult, ViewAreaResult


def render_view(area: ViewAreaResult) -> str:
    x, y, w, h = (area[k] for k in ("x", "y", "w", "h"))
    prefix = " " * (max(len(str(y)), len(str(y + h - 1))) + 2)
    # A number starts exactly at its x column; labels may extend past the map.
    labels = [" "] * (w + len(str(x + w - 1)))
    for offset in range(w):
        if (x + offset) % 10 == 0:
            label = str(x + offset)
            labels[offset:offset + len(label)] = label
    ruler = prefix + "".join(labels).rstrip()
    ticks = prefix + "".join("|" if (x + i) % 10 == 0 else "·" for i in range(w))
    lines = [ruler, ticks]
    for i, row in enumerate(area["rows"]):
        lines.append(f"{y + h - 1 - i:>{len(prefix) - 2}}  {row}")
    lines += [ticks, ruler, "图例：" + "；".join(f"{repr(c)}={text}" for c, text in area["legend"].items())]
    return "\n".join(lines)


def render_orders(result: ListOrdersResult) -> str:
    counts = result["counts"]
    lines = [
        f"待办统计：dig={counts['dig']} build={counts['build']} "
        f"deconstruct={counts['deconstruct']} truncated={str(result['truncated']).lower()}"
    ]
    for order in result["orders"]:
        kind = order["type"]
        status_text = json.dumps(order["status"], ensure_ascii=False)
        if kind == "dig":
            lines.append(
                f"dig ({order['x']},{order['y']}) priority={order['priority']} "
                f"progress_pct={order['progress_pct']}% "
                f"reachable={str(order['reachable']).lower()} status={status_text}"
            )
        else:
            lines.append(
                f"{kind} {order.get('building', '')} ({order['x']},{order['y']}) "
                f"{order.get('w', 1)}x{order.get('h', 1)} priority={order['priority']} "
                f"progress_pct={order['progress_pct']}% status={status_text}"
            )
    return "\n".join(lines)


def render_observation(result: dict[str, Any]) -> str:
    summary = result["summary"]
    world = summary["active_world"]
    area = result["map"]
    lines = [
        "殖民地摘要",
        json.dumps(summary, ensure_ascii=False, separators=(",", ":")),
        (
            f"读取范围：当前星体 id={world['id']} "
            f"x={world['x']}..{world['x'] + world['w'] - 1} "
            f"y={world['y']}..{world['y'] + world['h'] - 1}；"
            "复制人与食物为全殖民地，notification 为全局通知。"
        ),
    ]
    if summary["paused"]:
        lines.append("游戏已暂停；待办已标记后，需要显式 resume 才能推进游戏时间。")
    alerts = summary["alerts"]
    levels = {level: sum(alert["severity"] == level for alert in alerts)
              for level in ("critical", "warning", "info")}
    lines.append(
        f"当前警报：critical={levels['critical']} warning={levels['warning']} info={levels['info']}；"
        "详情及来源见摘要 alerts。"
    )
    for dupe in summary["duplicants"]:
        if dupe["flags"]:
            inside = (
                world["x"] <= dupe["x"] < world["x"] + world["w"]
                and world["y"] <= dupe["y"] < world["y"] + world["h"]
            )
            scope = "当前星体" if inside else "当前星体范围外"
            lines.append(
                f"复制人状态：id={dupe['id']} {dupe['name']} ({dupe['x']},{dupe['y']}) "
                f"{scope} flags={json.dumps(dupe['flags'], ensure_ascii=False)}"
            )
    lines.extend((
        f"地图左下角=({area['x']},{area['y']})，尺寸={area['w']}×{area['h']}，首行为最高 y。",
        render_view(area),
    ))
    if area["overlay"] == "oxygen":
        lines.append("氧气图 0–9 是可呼吸气体质量每 0.2 kg 的分档，9 含更高值；单格精确值用 inspect。")
    elif area["overlay"] == "temperature":
        lines.append("温度图 0–9 是截断后的温度分档；单格摄氏温度用 inspect。")
    elif area["overlay"] == "disease":
        lines.append("病菌图 . 表示无病菌，1–9 为病菌数量级分档；单格病菌种类与数量用 inspect。")
    elif area["overlay"] == "radiation":
        lines.append("辐射图 . 表示低于 1 rad/cycle，1–9 为每 50 rad/cycle 分档；单格精确值用 inspect。")
    orders = result["orders"]
    if orders is None:
        lines.append("当前 mod 未提供待办查询。")
    else:
        lines.append(render_orders(orders))
        unreachable = sum(order.get("reachable") is False for order in orders["orders"])
        with_status = sum(bool(order["status"]) for order in orders["orders"])
        lines.append(
            f"本次列出的 {len(orders['orders'])} 项中，挖掘不可达 {unreachable} 项，"
            f"带游戏状态文字 {with_status} 项；状态文字按游戏原文展示。"
        )
        if orders["truncated"]:
            lines.append("待办列表已截断；counts 是完整数量，可用 list_orders 增大 limit 或按类型查询。")
    lines.append(result["note"])
    return "\n\n".join(lines)
