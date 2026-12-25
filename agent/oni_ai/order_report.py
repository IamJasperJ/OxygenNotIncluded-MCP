"""Compact summaries of current pending work with source status text."""

from collections import defaultdict

from .bridge_client import BridgeClient
from .protocol import JsonObject, ORDER_TYPES


async def order_report(
    client: BridgeClient, types: list[str] | None = None, *,
    sample_limit: int = 1000, group_limit: int = 20, examples: int = 3,
) -> JsonObject:
    for name, value, maximum in (
        ("sample_limit", sample_limit, 1000), ("group_limit", group_limit, 100), ("examples", examples, 10),
    ):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"{name} 必须为 1 到 {maximum} 的整数")
    epoch = client.generation
    summary = await client.get_summary()
    result = await client.list_orders(types=types, limit=sample_limit)
    end_summary = await client.get_summary()
    if client.generation != epoch or end_summary["active_world"] != summary["active_world"]:
        raise ValueError("查询期间存档、星体或连接发生变化，请重新查询")
    per_type = {
        kind: {"listed": 0, "progress_zero": 0, "progress_positive": 0, "with_status": 0}
        for kind in ORDER_TYPES
    }
    groups: dict[tuple[str, str], JsonObject] = defaultdict(lambda: {"count": 0, "examples": []})
    unreachable = 0
    for order in result["orders"]:
        stats = per_type[order["type"]]
        stats["listed"] += 1
        stats["progress_positive" if order["progress_pct"] > 0 else "progress_zero"] += 1
        if order["status"]:
            stats["with_status"] += 1
        if order.get("reachable") is False:
            unreachable += 1
        for status in dict.fromkeys(order["status"]):
            group = groups[(order["type"], status)]
            group["count"] += 1
            if len(group["examples"]) < examples:
                group["examples"].append({
                    key: order[key] for key in ("x", "y", "building", "priority", "progress_pct") if key in order
                })
    ordered = sorted(groups.items(), key=lambda item: (-item[1]["count"], *item[0]))
    return {
        "world_id": summary["active_world"]["id"], "counts": result["counts"], "sampled": len(result["orders"]),
        "sample_truncated": result["truncated"], "per_type": per_type,
        "unreachable_dig_count": unreachable,
        "status_groups": [
            {"type": key[0], "status": key[1], **group}
            for key, group in ordered[:group_limit]
        ],
        "total_status_groups": len(ordered),
        "note": "counts 是完整数量，其他统计仅针对本次列出的待办。status 为游戏原文，同一指令可同时计入多个状态组；零进度不代表一定卡住。",
    }
