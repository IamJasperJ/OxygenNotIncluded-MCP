"""Bounded observation history, using explicit snapshot IDs and lifecycle invalidation."""

from collections import OrderedDict
from copy import deepcopy
from itertools import count
from typing import NamedTuple
from uuid import uuid4

from .bridge_client import BridgeClient
from .observation import observe, observe_from_summary
from .protocol import JsonObject, Overlay

MAX_SNAPSHOTS = 8


class Snapshot(NamedTuple):
    generation: int
    data: JsonObject
    order_limit: int


def _changes(before: JsonObject, after: JsonObject) -> JsonObject:
    """Report changed values without rounding away game data."""
    summary = {
        key: value for key, value in after["summary"].items()
        if before["summary"].get(key) != value
    }
    old_map, new_map = before["map"], after["map"]
    map_meta = ("x", "y", "w", "h", "overlay")
    if any(old_map[key] != new_map[key] for key in map_meta):
        map_delta = {"full": new_map}
    else:
        # Row changes preserve exact strings, including vacuum spaces.
        map_delta = {
            "rect": {key: new_map[key] for key in map_meta},
            "rows": [
                {"y": new_map["y"] + new_map["h"] - 1 - index, "row": row}
                for index, row in enumerate(new_map["rows"])
                if old_map["rows"][index] != row
            ],
            "legend": new_map["legend"],
        }
    return {
        "summary": summary,
        "map": map_delta,
        "orders_changed": before["orders"] != after["orders"],
        "orders": after["orders"] if before["orders"] != after["orders"] else None,
    }


class ObservationHistory:
    def __init__(self, capacity: int = MAX_SNAPSHOTS) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._prefix = uuid4().hex[:16]
        self._snapshots: OrderedDict[str, Snapshot] = OrderedDict()
        self._ids = count(1)

    async def capture(
        self, client: BridgeClient, since: str | None = None, *,
        w: int = 41, h: int = 25, overlay: Overlay = "base", order_limit: int = 20,
    ) -> JsonObject:
        epoch = client.generation
        baseline = self._snapshots.get(since) if since is not None else None
        if baseline is not None and baseline.generation != epoch:
            baseline = None
        reset_reason = None
        if since is not None and baseline is None:
            reset_reason = "baseline_unavailable"
        if baseline is None:
            current = await observe(client, w=w, h=h, overlay=overlay, order_limit=order_limit)
        else:
            old_map = baseline.data["map"]
            order_limit = baseline.order_limit
            # Reuse the old rectangle if it still belongs to the active world.
            summary = await client.get_summary()
            if summary["active_world"] != baseline.data["summary"]["active_world"]:
                reset_reason = "world_changed"
                baseline = None
                current = await observe(client, w=w, h=h, overlay=overlay, order_limit=order_limit)
            else:
                current = await observe_from_summary(
                    client, summary, x=old_map["x"], y=old_map["y"], w=old_map["w"], h=old_map["h"],
                    overlay=old_map["overlay"], order_limit=order_limit,
                )
        end_summary = current["summary"] if current.get("same_frame") else await client.get_summary()
        if client.generation != epoch or end_summary["active_world"] != current["summary"]["active_world"]:
            # Do not retain a snapshot that crossed a save/connection boundary.
            return {"mode": "invalidated", "snapshot_id": None, "reason": "session_changed",
                    "note": "读取时存档、星体或连接发生变化，请重新观察。"}
        snapshot_id = f"{self._prefix}-{next(self._ids)}"
        self._snapshots[snapshot_id] = Snapshot(epoch, deepcopy(current), order_limit)
        while len(self._snapshots) > self.capacity:
            self._snapshots.popitem(last=False)
        if baseline is None:
            return {"mode": "full", "snapshot_id": snapshot_id, "reason": reset_reason,
                    "observation": current}
        return {
            "mode": "delta", "snapshot_id": snapshot_id, "since": since,
            "changes": _changes(baseline.data, current),
            "note": "未列出的摘要字段、地图行和待办保持上个快照的值。" + current["note"],
        }
