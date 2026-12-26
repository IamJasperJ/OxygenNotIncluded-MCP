"""Compose existing commands and building previews without changing the wire protocol."""

from collections import defaultdict
from typing import Literal, NotRequired, TypedDict

from .bridge_client import BridgeClient
from .geometry import Rectangle, area_cells, check_bounds
from .protocol import (
    INTERNAL_ERROR, MAIN_THREAD_TIMEOUT, METHOD_NOT_FOUND, ORDER_TYPES,
    BridgeDisconnected, BridgeError, JsonObject,
)

Action = Literal[
    "dig", "build", "deconstruct", "cancel", "set_priority",
    "set_building_priority", "set_storage_policy", "assign_building",
    "set_building_enabled", "set_recipe_queue", "set_storage_filter", "set_element_filter",
    "set_planting", "set_building_control",
    "select_research", "cancel_research", "set_work_priority", "learn_skill",
    "set_food_permission", "move_duplicant_to", "set_cleanup", "mop", "assign_schedule", "duplicate_schedule",
    "set_schedule_blocks", "build_utility_path",
]
ACTION_METHODS = {
    "dig": "orders.dig", "build": "orders.build", "deconstruct": "orders.deconstruct",
    "cancel": "orders.cancel", "set_priority": "orders.set_priority",
    "set_building_priority": "buildings.set_priority", "set_storage_policy": "buildings.set_storage_policy",
    "assign_building": "buildings.assign", "set_building_enabled": "buildings.set_enabled",
    "set_recipe_queue": "buildings.set_recipe_queue", "set_storage_filter": "buildings.set_storage_filter",
    "set_element_filter": "buildings.set_element_filter", "set_planting": "buildings.set_planting",
    "set_building_control": "buildings.set_control", "select_research": "research.select",
    "cancel_research": "research.cancel", "set_work_priority": "duplicants.set_work_priority",
    "learn_skill": "duplicants.learn_skill", "set_food_permission": "duplicants.set_food_permission",
    "move_duplicant_to": "duplicants.move_to",
    "set_cleanup": "cleanup.set", "mop": "cleanup.mop", "assign_schedule": "schedules.assign",
    "duplicate_schedule": "schedules.duplicate", "set_schedule_blocks": "schedules.set_blocks",
    "build_utility_path": "utilities.build_path",
}
MANAGEMENT_FIELDS = {
    "set_building_priority": ({"instance_id", "priority"}, set()),
    "set_storage_policy": ({"instance_id", "storage_index", "only_fetch_marked"}, set()),
    "assign_building": ({"instance_id", "duplicant_id"}, set()),
    "set_building_enabled": ({"instance_id", "enabled"}, set()),
    "set_recipe_queue": ({"instance_id", "recipe_id", "count"}, set()),
    "set_storage_filter": ({"instance_id", "tags"}, set()),
    "set_element_filter": ({"instance_id", "tag"}, set()),
    "set_planting": ({"instance_id", "seed_id"}, {"auto_harvest"}),
    "set_building_control": ({"instance_id", "kind"}, {
        "activate", "deactivate", "threshold", "activate_above", "max_capacity", "flow_kg_s", "on", "value",
    }),
    "select_research": ({"tech_id"}, {"clear_queue"}),
    "cancel_research": ({"tech_id"}, set()),
    "set_work_priority": ({"duplicant_id", "chore_group_id", "priority"}, set()),
    "learn_skill": ({"duplicant_id", "skill_id"}, set()),
    "set_food_permission": ({"duplicant_id", "food_id", "allowed"}, set()),
    "move_duplicant_to": ({"duplicant_id", "x", "y"}, set()),
    "set_cleanup": ({"kind", "instance_id", "marked"}, {"priority", "auto_harvest"}),
    "mop": ({"area"}, {"marked", "priority"}),
    "assign_schedule": ({"schedule_index", "expected_name", "duplicant_id"}, set()),
    "duplicate_schedule": ({"schedule_index", "expected_name"}, {"name"}),
    "set_schedule_blocks": ({"schedule_index", "expected_name", "blocks"}, set()),
    "build_utility_path": ({"building", "cells"}, {"materials", "priority"}),
}
MAX_PLAN_STEPS = 32
ORIENTATIONS = ("Neutral", "R90", "R180", "R270", "FlipH", "FlipV")


class PlanStep(TypedDict):
    action: Action
    params: JsonObject


class BuildSite(TypedDict):
    building: str
    x: int
    y: int
    orientation: NotRequired[str]
    materials: NotRequired[list[str]]


def _integer(value: object, field: str, low: int | None = None, high: int | None = None) -> None:
    if type(value) is not int or (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{field} 必须是有效范围内的整数")


def _building_params(params: JsonObject) -> None:
    if not isinstance(params.get("building"), str) or not params["building"]:
        raise ValueError("building 必须是建筑 ID")
    if params.get("orientation", "Neutral") not in ORIENTATIONS:
        raise ValueError("orientation 必须是有效朝向")
    if "materials" in params and (not isinstance(params["materials"], list)
            or any(not isinstance(item, str) for item in params["materials"])):
        raise ValueError("materials 必须是材料 ID 数组")


def _step_cells(step: PlanStep) -> list[tuple[int, int]]:
    action, params = step["action"], step["params"]
    if action == "build":
        _building_params(params)
        if "dry_run" in params and type(params["dry_run"]) is not bool:
            raise ValueError("dry_run 必须为布尔值")
        if "area" not in params:
            _integer(params.get("x"), "x")
            _integer(params.get("y"), "y")
            return [(params["x"], params["y"])]
        if "x" in params or "y" in params:
            raise ValueError("area 与 x/y 必须二选一")
    return area_cells(params.get("area"), limit=4096)


def _validate_management_step(action: str, params: JsonObject) -> list[tuple[int, int]]:
    required, optional = MANAGEMENT_FIELDS[action]
    if not required <= set(params):
        raise ValueError(f"缺少参数：{sorted(required - set(params))}")
    if set(params) - (required | optional):
        raise ValueError(f"未知参数：{sorted(set(params) - (required | optional))}")
    for field, value in params.items():
        if field in {"area", "cells"}:
            continue
        if field in {"materials", "tags", "blocks"}:
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise ValueError(f"{field} 必须为字符串数组")
            continue
        if field in {"instance_id", "duplicant_id", "storage_index", "schedule_index", "x", "y"}:
            if action == "assign_building" and field == "duplicant_id" and value is None:
                continue
            _integer(value, field)
        elif field == "seed_id":
            if value is not None and not isinstance(value, str):
                raise ValueError("seed_id 必须为字符串或 null")
        elif field in {"activate", "deactivate", "threshold", "max_capacity", "flow_kg_s", "value"}:
            if type(value) not in (int, float) or value != value or abs(value) == float("inf"):
                raise ValueError(f"{field} 必须为有限数字")
        elif field == "count":
            _integer(value, field, -1)
        elif field == "priority":
            _integer(value, field, 0 if action == "set_work_priority" else 1,
                     5 if action == "set_work_priority" else 9)
        elif field in {"only_fetch_marked", "clear_queue", "allowed", "marked", "enabled", "auto_harvest", "activate_above", "on"}:
            if type(value) is not bool:
                raise ValueError(f"{field} 必须为布尔值")
        elif not isinstance(value, str):
            raise ValueError(f"{field} 必须为字符串")
    if action == "set_cleanup" and params["kind"] not in ("sweep", "harvest"):
        raise ValueError("kind 必须为 sweep 或 harvest")
    if action == "set_cleanup" and params["kind"] == "sweep" and "auto_harvest" in params:
        raise ValueError("sweep 不支持 auto_harvest")
    if action == "set_building_control" and params["kind"] not in (
        "activation_range", "threshold", "capacity", "valve", "switch", "slider",
    ):
        raise ValueError("无效的 control kind")
    if action == "move_duplicant_to":
        return [(params["x"], params["y"])]
    if action == "mop":
        return area_cells(params["area"], limit=4096)
    if action == "build_utility_path":
        raw = params["cells"]
        cells = area_cells({"cells": raw}, limit=128)
        if len(cells) < 2 or len(cells) != len(raw) or any(
            abs(x1-x2)+abs(y1-y2) != 1 for (x1,y1),(x2,y2) in zip(cells, cells[1:])
        ):
            raise ValueError("cells 必须是2到128个不重复的正交相邻格")
        return cells
    return []


def _validate_step(step: PlanStep) -> list[tuple[int, int]]:
    if not isinstance(step, dict) or set(step) != {"action", "params"}:
        raise ValueError("每步必须包含 action 和 params")
    action, params = step["action"], step["params"]
    if not isinstance(action, str) or action not in ACTION_METHODS or not isinstance(params, dict):
        raise ValueError("action 或 params 无效")
    if action in MANAGEMENT_FIELDS:
        return _validate_management_step(action, params)
    allowed = {
        "dig": {"area", "priority"},
        "build": {"building", "x", "y", "area", "orientation", "materials", "priority", "dry_run"},
        "deconstruct": {"area", "include_utilities"},
        "cancel": {"area", "types"},
        "set_priority": {"area", "priority"},
    }
    if set(params) - allowed[action]:
        raise ValueError(f"未知参数：{sorted(set(params) - allowed[action])}")
    if action in ("dig", "build", "set_priority"):
        _integer(params.get("priority") if action == "set_priority" else params.get("priority", 5),
                 "priority", 1, 9)
    if "include_utilities" in params and type(params["include_utilities"]) is not bool:
        raise ValueError("include_utilities 必须为布尔值")
    if "types" in params and (not isinstance(params["types"], list)
            or any(item not in ORDER_TYPES for item in params["types"])):
        raise ValueError("types 必须为 dig/build/deconstruct 数组")
    return _step_cells(step)


def _error(exc: BridgeError) -> JsonObject:
    return {"code": exc.code, "message": exc.message, "data": exc.data}


def _require_methods(client: BridgeClient, methods: set[str]) -> None:
    available = set(client.hello["capabilities"]) if client.hello else set()
    missing = methods - available
    if missing:
        raise BridgeError(METHOD_NOT_FOUND, "当前 mod 未提供方法", {"methods": sorted(missing)})


async def execute_plan(
    client: BridgeClient, steps: list[PlanStep], *,
    stop_on_error: bool = True, stop_on_skipped: bool = False,
    expected_world_id: int | None = None,
) -> JsonObject:
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_PLAN_STEPS:
        raise ValueError(f"steps 必须包含 1 到 {MAX_PLAN_STEPS} 步")
    for field, val in (("stop_on_error", stop_on_error), ("stop_on_skipped", stop_on_skipped)):
        if type(val) is not bool:
            raise ValueError(f"{field} 必须为布尔值")
    if expected_world_id is not None:
        _integer(expected_world_id, "expected_world_id")
    all_cells = []
    for index, step in enumerate(steps):
        try:
            all_cells.append(_validate_step(step))
        except ValueError as exc:
            raise ValueError(f"steps[{index}]：{exc}") from exc
    _require_methods(client, {ACTION_METHODS[step["action"]] for step in steps})
    epoch = client.generation
    summary = await client.get_summary()
    for index, cells in enumerate(all_cells):
        try:
            check_bounds(cells, summary)
        except ValueError as exc:
            raise ValueError(f"steps[{index}]：{exc}") from exc
    results: list[JsonObject] = []
    reason = "completed"
    for index, step in enumerate(steps):
        if client.generation != epoch or not client.connected:
            reason = "session_changed"
            break
        if expected_world_id is not None:
            try:
                current = summary if index == 0 else await client.get_summary()
            except (BridgeDisconnected, BridgeError, OSError, TimeoutError):
                reason = "session_changed"
                break
            if current["active_world"]["id"] != expected_world_id or client.generation != epoch:
                reason = "session_changed"
                break
        entry = {"index": index, "action": step["action"], "params": step["params"]}
        try:
            result = await client.call(ACTION_METHODS[step["action"]], step["params"])
        except BridgeError as exc:
            uncertain = exc.code in (MAIN_THREAD_TIMEOUT, INTERNAL_ERROR)
            results.append({**entry, "status": "uncertain" if uncertain else "error", "error": _error(exc)})
            if uncertain or stop_on_error:
                reason = "uncertain" if uncertain else "error"
                break
        except (BridgeDisconnected, OSError, TimeoutError):
            results.append({**entry, "status": "uncertain", "message": "响应未收到，先核对待办。"})
            reason = "uncertain"
            break
        else:
            skipped = result.get("skipped_total", 0) or bool(result.get("unexpected"))
            affected = result.get("affected", result.get("placed", 0))
            status = ("partial" if affected else "skipped") if skipped else "ok"
            results.append({**entry, "status": status, "result": result})
            if skipped and stop_on_skipped:
                reason = "skipped"
                break
    if reason == "completed" and any(item["status"] != "ok" for item in results):
        reason = "completed_with_issues"
    return {
        "reason": reason, "results": results,
        "remaining": list(range(len(results), len(steps))),
        "step_counts": {status: sum(item["status"] == status for item in results)
                        for status in ("ok", "partial", "skipped", "error", "uncertain")},
        "note": "按顺序逐步下单；已成功步骤可能立即生效。部分成功不会回滚，uncertain 需要核对现状。",
    }


async def preview_builds(client: BridgeClient, sites: list[BuildSite]) -> JsonObject:
    if not isinstance(sites, list) or not 1 <= len(sites) <= MAX_PLAN_STEPS:
        raise ValueError(f"sites 必须包含 1 到 {MAX_PLAN_STEPS} 个位置")
    for site in sites:
        if not isinstance(site, dict) or set(site) - {"building", "x", "y", "orientation", "materials"}:
            raise ValueError("sites 中每项需要 building、x、y，可选 orientation、materials")
        _building_params(site)
        _integer(site.get("x"), "x")
        _integer(site.get("y"), "y")
    _require_methods(client, {"orders.build", "db.get_building"})
    epoch = client.generation
    summary = await client.get_summary()
    check_bounds([(site["x"], site["y"]) for site in sites], summary)
    definitions = {}
    demand: dict[str, float] = defaultdict(float)
    stock: dict[str, float] = {}
    results: list[JsonObject] = []
    footprints: list[tuple[int, Rectangle]] = []
    overlap: list[list[int]] = []
    for i, site in enumerate(sites):
        if client.generation != epoch:
            raise ValueError("读取期间存档或连接发生变化，请重新预检")
        id = site["building"]
        try:
            if id not in definitions:
                definitions[id] = await client.get_building(id)
            detail = definitions[id]
            result = await client.build(
                id, x=site["x"], y=site["y"], orientation=site.get("orientation", "Neutral"),
                materials=site.get("materials"), dry_run=True,
            )
        except BridgeError as exc:
            if exc.code in (MAIN_THREAD_TIMEOUT, INTERNAL_ERROR):
                raise
            results.append({"index": i, "site": site, "error": _error(exc)})
            continue
        results.append({"index": i, "site": site, "result": result})
        if not result["placed"]:
            continue
        rect = Rectangle.parse(result["footprint"])
        for other, previous in footprints:
            if (rect.x < previous.x + previous.w and previous.x < rect.x + rect.w
                    and rect.y < previous.y + previous.h and previous.y < rect.y + rect.h):
                overlap.append([other, i])
        footprints.append((i, rect))
        for material, slot in zip(result["materials"], detail["materials"]):
            demand[material] += slot["mass_kg"]
            for option in slot["options"]:
                if option["id"] == material:
                    available = option["available_kg"]
                    stock[material] = min(stock.get(material, available), available)
    end_summary = await client.get_summary()
    if client.generation != epoch or end_summary["active_world"] != summary["active_world"]:
        raise ValueError("预检期间存档、连接或星体发生变化，请重新预检")
    budget = [
        {"material": material, "required_kg": total, "observed_kg": stock.get(material),
         "shortfall_kg": max(0.0, total - stock[material]) if material in stock else None}
        for material, total in sorted(demand.items())
    ]
    return {
        "world_id": summary["active_world"]["id"], "sites": results,
        "overlapping_sites": overlap, "material_budget": budget,
        "note": "每个位置独立预检。重叠仅表示占地矩形重合，游戏可能允许不同建筑层共存。库存为观测值，未扣除其他待办或预留材料；正式下单需重新校验。",
    }
