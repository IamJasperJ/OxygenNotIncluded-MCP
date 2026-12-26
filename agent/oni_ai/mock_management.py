"""Deterministic M2 management state and protocol handlers."""

from copy import deepcopy
from itertools import count
from typing import TYPE_CHECKING, Any

from .text import strip_tags
from .mock_buildings import CATALOG, MATERIAL_NAMES, BuildingOrder, Definition, Structure
from .protocol import (
    AREA_TOO_LARGE, INVALID_PARAMS, OUT_OF_BOUNDS, STATE_UNAVAILABLE, UNKNOWN_ENTITY,
    BUILDING_LOCKED, UNSUPPORTED_BUILDING,
    BridgeError, JsonObject,
)

if TYPE_CHECKING:
    from .mock_state import MockGame


def invalid(field: str) -> None:
    raise BridgeError(INVALID_PARAMS, "参数非法", {"field": field})


def unknown(field: str, value: Any) -> None:
    raise BridgeError(UNKNOWN_ENTITY, "未知或不可见的 ID", {"field": field, "value": value})


def unavailable(reason: str) -> None:
    raise BridgeError(STATE_UNAVAILABLE, "当前状态不允许操作", {"reason": reason})


def integer(p: JsonObject, field: str, default: Any = None, lo: int = -(2**31), hi: int = 2**31 - 1) -> int:
    value = p.get(field, default)
    if type(value) is not int or not lo <= value <= hi:
        invalid(field)
    return value


def optional_int(p: JsonObject, field: str) -> int | None:
    return integer(p, field) if field in p else None


def string(p: JsonObject, field: str, default: str | None = None) -> str:
    value = p.get(field, default)
    if not isinstance(value, str):
        invalid(field)
    return value


def boolean(p: JsonObject, field: str, default: bool | None = None) -> bool:
    value = p.get(field, default)
    if type(value) is not bool:
        invalid(field)
    return value


def strings(p: JsonObject, field: str, default: list[str] | None = None) -> list[str] | None:
    value = p.get(field, default)
    if field in p and (not isinstance(value, list) or any(not isinstance(v, str) for v in value)):
        invalid(field)
    return value


def page(p: JsonObject) -> tuple[int, int]:
    return integer(p, "limit", 100, 1, 500), integer(p, "offset", 0, 0)


def paginate(items: list[JsonObject], paging: tuple[int, int], **extra: Any) -> JsonObject:
    limit, offset = paging
    return {**extra, "total": len(items), "offset": offset, "truncated": offset + limit < len(items),
            "items": deepcopy(items[offset:offset + limit])}


def matches(query: str, id: str, name: str) -> bool:
    return query.casefold() in id.casefold() or query.casefold() in name.casefold()


class ManagementModel:
    def __init__(self, game: "MockGame") -> None:
        self.game = game
        self.worlds: dict[int, JsonObject] = {0: {**game.active_world, "name": "初始星体", "is_module_interior": False}}
        self.discovered = {"SandStone", "Granite", "MushBar"}
        self.inventory_ready: dict[int, bool] = {}
        self.accessible_stock: dict[int, dict[str, float]] = {}
        self._ids = count(2001)
        self.building_ids: dict[Structure, int] = {}
        self.building_priority: dict[int, int] = {}
        self.building_enabled: dict[int, bool] = {}
        self.recipe_queues: dict[int, dict[str, int]] = {}
        self.storage_filters: dict[int, set[str]] = {}
        self.element_filters: dict[int, str | None] = {}
        self.planting_state: dict[int, JsonObject] = {}
        self.building_controls: dict[int, JsonObject] = {}
        self.camera_state: JsonObject = {"x": 32, "y": 22, "orthographic_size": 10.0}
        self.conduit_contents: dict[tuple[str, int, int], JsonObject] = {}
        self.logic_signals: dict[tuple[int, int], int] = {}
        self.assignments: dict[int, int] = {}
        self.storages: dict[int, list[JsonObject]] = {}
        self.techs = {
            "BasicResearch": dict(id="BasicResearch", name="基础研究", description="基础设施",
                                  prerequisites=[], unlocks=["ResearchCenter"], costs={"basic": 10}),
            "PowerRegulation": dict(id="PowerRegulation", name="电力调节", description="高级发电",
                                   prerequisites=["BasicResearch"], unlocks=["HydrogenGenerator"], costs={"basic": 20}),
            "Agriculture": dict(id="Agriculture", name="农业", description="基础农业",
                               prerequisites=[], unlocks=["StorageTile"], costs={"basic": 15}),
        }
        self.research_progress: dict[str, float] = {}
        self.queue: list[str] = []
        self.unlocked_buildings: set[str] = set()
        self.skill_catalog = {
            "Digging1": dict(id="Digging1", name="硬挖掘", description="挖掘硬质材料", tier=1, prerequisites=[]),
            "Digging2": dict(id="Digging2", name="超硬挖掘", description="挖掘更硬材料", tier=2, prerequisites=["Digging1"]),
            "Research1": dict(id="Research1", name="研究", description="进行研究", tier=1, prerequisites=[]),
        }
        self.group_names = {"Building": "建造", "Digging": "挖掘", "Research": "研究", "Cooking": "烹饪"}
        self.dupe_skills: dict[int, set[str]] = {}
        self.skill_points: dict[int, int] = {}
        self.priorities: dict[int, dict[str, int]] = {}
        self.disabled_groups: dict[int, set[str]] = {}
        self.forbidden_foods: dict[int, set[str]] = {}
        self.food_ids = {"MushBar", "MealLice"}
        self.cleanup: dict[int, JsonObject] = {
            3001: dict(instance_id=3001, id="SandStone", name="砂岩", x=25, y=23,
                       kind="sweep", marked=False, priority=5, available=True),
            3002: dict(instance_id=3002, id="BasicPlant", name="植物", x=27, y=23,
                       kind="harvest", marked=False, priority=5, available=True, auto_harvest=True),
        }
        self.mop_orders: dict[tuple[int, int], int] = {}
        self.mopped_cells: set[tuple[int, int]] = set()
        self._cleanup_progress: dict[int, float] = {}
        self._mop_progress: dict[tuple[int, int], float] = {}
        self.schedule_group_ids = ("Worktime", "Hygene", "Recreation", "Sleep")
        self.schedules: list[JsonObject] = [dict(name="默认日程", blocks=["Worktime"] * 18 + ["Recreation"] * 3 + ["Sleep"] * 3)]
        self.schedule_assignments: dict[int, int] = {}
        self.printing_remaining = 600.0
        self.printing_open = False
        self.instant_build = False
        self.player_dragging = False
        self.printing_generation = 0
        self.reset_event_baseline()
        self.routes = {
            "world.list": self.world_list, "world.select": self.world_select,
            "world.snapshot": self.snapshot, "world.inspect_many": self.inspect_many,
            "resources.list": self.resources,
            "buildings.list": self.buildings, "buildings.inspect": self.inspect_building,
            "buildings.set_priority": self.set_building_priority, "buildings.assign": self.assign_building,
            "buildings.set_storage_policy": self.set_storage_policy,
            "buildings.set_enabled": self.set_building_enabled,
            "buildings.set_recipe_queue": self.set_recipe_queue,
            "buildings.set_storage_filter": self.set_storage_filter,
            "buildings.set_element_filter": self.set_element_filter,
            "buildings.set_planting": self.set_planting,
            "buildings.set_control": self.set_building_control,
            "research.list": self.research_list, "research.select": self.select_research,
            "research.cancel": self.cancel_research,
            "duplicants.list": self.duplicants, "duplicants.inspect": self.inspect_duplicant,
            "duplicants.reachability": self.duplicant_reachability,
            "duplicants.set_work_priority": self.set_work_priority, "duplicants.learn_skill": self.learn_skill,
            "duplicants.set_food_permission": self.set_food_permission,
            "duplicants.move_to": self.move_duplicant_to,
            "rooms.list": self.rooms, "power.list": self.power, "power.circuits": self.power_circuits,
            "utilities.inspect": self.utilities,
            "utilities.build_path": self.build_utility_path,
            "cleanup.list": self.cleanup_list, "cleanup.set": self.set_cleanup, "cleanup.mop": self.mop, "cleanup.inspect_mop": self.inspect_mop,
            "schedules.list": self.schedule_list, "schedules.assign": self.schedule_assign,
            "schedules.duplicate": self.schedule_duplicate, "schedules.set_blocks": self.schedule_set_blocks,
            "printing.status": self.printing_status,
            "printing.open": self.printing_open_request, "printing.choose_duplicant": self.choose_duplicant,
            "printing.choose_care_package": self.choose_care_package, "printing.reject": self.reject_printing,
            "camera.focus": self.camera_focus,
        }

    def reset_event_baseline(self) -> None:
        self._last_world = self.game.active_world["id"]
        self._last_research = self.research_queue()
        self._last_printing_ready = self.printing_remaining <= 0

    def poll_events(self) -> None:
        world = self.game.active_world["id"]
        if world != self._last_world:
            self.game.emit("event.world_changed", previous_world_id=self._last_world, world_id=world)
        self._last_world = world
        research = self.research_queue()
        if research != self._last_research:
            previous = self._last_research["active"]
            self.game.emit("event.research_changed", **research, completed_id=previous if previous and self.complete(previous) else None)
        self._last_research = research
        ready = self.printing_remaining <= 0
        if ready and not self._last_printing_ready:
            self.game.emit("event.printing_ready")
        self._last_printing_ready = ready

    def handle(self, method: str, params: JsonObject) -> JsonObject:
        return self.routes[method](params)

    def _worlds(self) -> dict[int, JsonObject]:
        current = self.game.active_world
        return {**self.worlds, current["id"]: {
            **self.worlds.get(current["id"], {"name": f"星体{current['id']}", "is_module_interior": False}), **current
        }}

    def world(self, id: int | None) -> JsonObject:
        id = self.game.active_world["id"] if id is None else id
        found = self._worlds().get(id)
        if found is None:
            unknown("world_id", id)
        return found

    @staticmethod
    def contains(world: JsonObject, x: int, y: int) -> bool:
        return world["x"] <= x < world["x"] + world["w"] and world["y"] <= y < world["y"] + world["h"]

    def world_of(self, x: int, y: int) -> int | None:
        for id, world in self._worlds().items():
            if self.contains(world, x, y):
                return id
        return None

    def visible(self, x: int, y: int, world_id: int | None = None) -> bool:
        return (x, y) in self.game.explored_cells and (world_id is None or self.world_of(x, y) == world_id)

    def world_list(self, p: JsonObject) -> JsonObject:
        worlds = self._worlds()
        return {"active_world_id": self.game.active_world["id"], "worlds": [worlds[id] for id in sorted(worlds)]}

    def world_select(self, p: JsonObject) -> JsonObject:
        world = self.world(integer(p, "world_id"))
        self.worlds[self.game.active_world["id"]] = self.world(None)
        self.game.active_world = {key: world[key] for key in ("id", "x", "y", "w", "h")}
        self.game.poll_diagnostics()
        return {"active_world_id": world["id"]}

    def cells(self, p: JsonObject, maximum: int = 128) -> list[tuple[int, int]]:
        parsed = self.game._validate_area_syntax(p)
        size = parsed[1][2] * parsed[1][3] if parsed[0] == "rect" else len(parsed[1])
        if size > maximum:
            raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        return self.game._resolve_area_cells(parsed)

    def snapshot(self, p: JsonObject) -> JsonObject:
        rect = p.get("rect")
        if not isinstance(rect, dict):
            invalid("rect")
        x, y, w, h = (integer(rect, key) for key in ("x", "y", "w", "h"))
        if w <= 0: invalid("w")
        if h <= 0: invalid("h")
        overlays = strings(p, "overlays", ["base"])
        if not overlays or len(overlays) > 5 or len(set(overlays)) != len(overlays) or any(
            item not in ("base", "oxygen", "temperature", "disease", "radiation") for item in overlays
        ):
            invalid("overlays")
        limit = integer(p, "orders_limit", 20, 1, 1000)
        if w * h > 4096: raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        if x < 0 or y < 0 or x + w > self.game.width or y + h > self.game.height:
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        return {"summary": self.game._handle("game.get_summary", {}),
                "maps": [self.game._handle("world.view_area", dict(x=x, y=y, w=w, h=h, overlay=o)) for o in overlays],
                "orders": self.game._handle("orders.list", {"limit": limit})}

    def inspect_many(self, p: JsonObject) -> JsonObject:
        cells = self.cells(p)
        return {"cells": [self.game.inspect(x, y) for x, y in cells], "count": len(cells)}

    def resources(self, p: JsonObject) -> JsonObject:
        id = optional_int(p, "world_id")
        query, tags, paging = string(p, "query", ""), strings(p, "tags"), page(p)
        world = self.world(id)
        id = world["id"]
        total = self.game.material_stock.get(id, {})
        accessible = self.accessible_stock.get(id, total)
        ready = self.inventory_ready.get(id, True)
        known = self.discovered | (set(accessible) if ready else set())
        names = {**MATERIAL_NAMES, "MushBar": "软泥糕"}
        rows = [dict(id=tag, name=names.get(tag, tag),
                     total_kg=total.get(tag, 0.0) if ready else None,
                     accessible_kg=accessible.get(tag, 0.0) if ready else None)
                for tag in sorted(known) if (tags is None or tag in tags) and matches(query, tag, names.get(tag, tag))]
        return paginate(rows, paging, world_id=id, inventory_ready=ready,
                        food_calories_kcal=self.game.food_calories_kcal if id == 0 else 0.0)

    def remove_building(self, structure: Structure) -> None:
        id = self.building_ids.pop(structure, None)
        if id is not None:
            self.building_priority.pop(id, None)
            self.assignments.pop(id, None)
            self.storages.pop(id, None)

    def structures(self, world_id: int | None = None) -> list[Structure]:
        found = {structure for x, y in self.game.explored_cells if self.visible(x, y, world_id)
                 for structure in self.game._structures_at(x, y)}
        for structure in sorted(found, key=lambda s: (s.building, s.x, s.y, s.w, s.h)):
            if structure not in self.building_ids:
                self.building_ids[structure] = next(self._ids)
        return sorted(found, key=lambda s: self.building_ids[s])

    def building_for(self, id: int) -> Structure:
        building = next((s for s in self.structures() if self.building_ids[s] == id), None)
        if building is None: unknown("instance_id", id)
        return building

    def building_row(self, s: Structure) -> JsonObject:
        id = self.building_ids[s]
        definition = CATALOG[s.building]
        return {"instance_id": id, "id": s.building, "name": definition.name, **s.footprint(),
                "priority": self.building_priority.get(id, 5) if definition.is_structure else None,
                "status": [], "can_assign": s.building in {"Outhouse", "Cot"},
                "power_consumption_w": definition.consumes}

    def buildings(self, p: JsonObject) -> JsonObject:
        id, query, paging = optional_int(p, "world_id"), string(p, "query", ""), page(p)
        world = self.world(id)
        rows = [self.building_row(s) for s in self.structures(world["id"]) if matches(query, s.building, CATALOG[s.building].name)]
        return paginate(rows, paging, world_id=world["id"])

    def _fabricator_recipes(self, s: Structure, id: int) -> list[JsonObject] | None:
        if s.building != "MicrobeMusher":
            return None
        queues = self.recipe_queues.setdefault(id, {})
        return [
            dict(
                id="MushBarRecipe", name="软泥糕", queue_count=queues.get("MushBarRecipe", 0),
                unlocked=True, time_s=40.0,
                ingredients=[{"id": "Dirt", "amount": 75.0}, {"id": "Water", "amount": 75.0}],
                results=[{"id": "MushBar", "amount": 1.0}],
            ),
            dict(
                id="LockedRecipe", name="锁定配方", queue_count=queues.get("LockedRecipe", 0),
                unlocked=False, time_s=40.0,
                ingredients=[{"id": "Dirt", "amount": 50.0}],
                results=[{"id": "MushBar", "amount": 1.0}],
            ),
        ]

    def _plantable_info(self, s: Structure, id: int) -> JsonObject | None:
        if s.building != "PlanterBox":
            return None
        state = self.planting_state.setdefault(
            id, {"occupant_id": None, "auto_harvest": None, "requested_seed_id": None},
        )
        return {
            **deepcopy(state),
            "available_seeds": [
                {"id": "BasicSingleHarvestPlantSeed", "name": "米虱木种子", "plant_id": "BasicSingleHarvestPlant", "available_units": 5.0},
            ],
        }

    def _controls_info(self, s: Structure, id: int) -> JsonObject | None:
        state = self.building_controls.setdefault(id, {})
        obj: JsonObject = {}
        if s.building == "BatterySmart":
            obj["activation_range"] = state.setdefault(
                "activation_range",
                {"activate": 20.0, "deactivate": 80.0, "min": 0.0, "max": 100.0, "whole_numbers": True},
            )
        if s.building == "LogicTemperatureSensor":
            obj["threshold"] = state.setdefault(
                "threshold",
                {"threshold": 25.0, "activate_above": True, "current_value": 24.0, "min": -273.15, "max": 999.0, "units": "°C"},
            )
        if s.building == "StorageLocker":
            obj["capacity"] = state.setdefault(
                "capacity",
                {"max_capacity": 20000.0, "stored": 0.0, "min": 0.0, "max": 20000.0, "units": "kg", "whole_values": False},
            )
        if s.building == "GasValve":
            obj["valve"] = state.setdefault(
                "valve",
                {"desired_flow_kg_s": 1.0, "max_flow_kg_s": 1.0},
            )
        if s.building == "LogicSwitch":
            obj["switch_on"] = state.setdefault("switch_on", False)
        return deepcopy(obj) if obj else None

    def inspect_building(self, p: JsonObject) -> JsonObject:
        s = self.building_for(integer(p, "instance_id"))
        id = self.building_ids[s]
        if s.building == "StorageLocker":
            self.storages.setdefault(id, [dict(index=0, capacity_kg=20000.0, mass_kg=0.0, filter_tags=["SandStone", "Granite"],
                                                only_fetch_marked=False, can_set_only_fetch_marked=True, items=[])])
        toggleable = s.building in {"ManualGenerator", "ResearchCenter", "MicrobeMusher", "GasFilter", "HydrogenGenerator"}
        enabled = self.building_enabled.get(id, True) if toggleable else None
        storage_filter = (
            {"accepted_tags": sorted(self.storage_filters.setdefault(id, {"SandStone"}))}
            if s.building == "StorageLocker" else None
        )
        element_filter = (
            {"selected_tag": self.element_filters.get(id), "options": ["CarbonDioxide", "Hydrogen", "Oxygen"]}
            if s.building == "GasFilter" else None
        )
        return {
            **self.building_row(s), "world_id": self.world_of(s.x, s.y),
            "storages": deepcopy(self.storages.get(id, [])), "assigned_duplicant_id": self.assignments.get(id),
            "enabled": enabled, "waiting_for_disable": False if toggleable else None,
            "operational": enabled if toggleable else None,
            "recipes": self._fabricator_recipes(s, id),
            "storage_filter": storage_filter, "element_filter": element_filter,
            "plantable": self._plantable_info(s, id),
            "controls": self._controls_info(s, id),
        }

    def set_building_enabled(self, p: JsonObject) -> JsonObject:
        id, enabled = integer(p, "instance_id"), boolean(p, "enabled")
        info = self.inspect_building({"instance_id": id})
        if info["enabled"] is None:
            unavailable("not_toggleable")
        self.building_enabled[id] = enabled
        return {"instance_id": id, "enabled": enabled, "waiting_for_disable": False}

    def set_recipe_queue(self, p: JsonObject) -> JsonObject:
        id, recipe_id, count = integer(p, "instance_id"), string(p, "recipe_id"), integer(p, "count")
        if count < -1 or count > 99:
            invalid("count")
        s = self.building_for(id)
        recipes = self._fabricator_recipes(s, id)
        if recipes is None:
            unavailable("no_recipes")
        recipe = next((r for r in recipes if r["id"] == recipe_id), None)
        if recipe is None:
            unknown("recipe_id", recipe_id)
        if count != 0 and not recipe["unlocked"]:
            unavailable("recipe_locked")
        self.recipe_queues.setdefault(id, {})[recipe_id] = count
        return {"instance_id": id, "recipe_id": recipe_id, "queue_count": count}

    def set_storage_filter(self, p: JsonObject) -> JsonObject:
        id = integer(p, "instance_id")
        tags = strings(p, "tags")
        if tags is None:
            invalid("tags")
        info = self.inspect_building({"instance_id": id})
        if info["storage_filter"] is None:
            unavailable("no_filter")
        self.storage_filters[id] = set(tags)
        return {"instance_id": id, "accepted_tags": sorted(self.storage_filters[id])}

    def set_element_filter(self, p: JsonObject) -> JsonObject:
        id, tag = integer(p, "instance_id"), string(p, "tag")
        info = self.inspect_building({"instance_id": id})
        if info["element_filter"] is None:
            unavailable("no_filter")
        if tag not in info["element_filter"]["options"]:
            unknown("tag", tag)
        self.element_filters[id] = tag
        return {"instance_id": id, "selected_tag": tag}

    def set_planting(self, p: JsonObject) -> JsonObject:
        id = integer(p, "instance_id")
        if "seed_id" not in p:
            invalid("seed_id")
        seed_id = None if p["seed_id"] is None else string(p, "seed_id")
        auto_harvest = boolean(p, "auto_harvest") if "auto_harvest" in p else None
        s = self.building_for(id)
        info = self._plantable_info(s, id)
        if info is None:
            unavailable("not_plantable")
        state = self.planting_state[id]
        if seed_id is None:
            state["requested_seed_id"] = None
            state["occupant_id"] = None
            state["auto_harvest"] = None
        else:
            valid_seeds = {item["id"]: item["plant_id"] for item in info["available_seeds"]}
            if seed_id not in valid_seeds:
                unknown("seed_id", seed_id)
            state["requested_seed_id"] = seed_id
            if state["occupant_id"] is not None and state["occupant_id"] != valid_seeds[seed_id]:
                state["occupant_id"] = None
        if auto_harvest is not None and state["occupant_id"] is not None:
            state["auto_harvest"] = auto_harvest
        return {
            "instance_id": id,
            "occupant_id": state["occupant_id"],
            "requested_seed_id": state["requested_seed_id"],
            "auto_harvest": state["auto_harvest"],
        }

    @staticmethod
    def _num_field(p: JsonObject, field: str, lo: float, hi: float) -> float:
        val = p.get(field)
        if type(val) not in (int, float) or val != val or not (lo - 1e-4 <= float(val) <= hi + 1e-4):
            invalid(field)
        return max(lo, min(hi, float(val)))

    def set_building_control(self, p: JsonObject) -> JsonObject:
        id, kind = integer(p, "instance_id"), string(p, "kind")
        if kind not in ("activation_range", "threshold", "capacity", "valve", "switch", "slider"):
            invalid("kind")
        s = self.building_for(id)
        controls = self._controls_info(s, id) or {}
        state = self.building_controls[id]
        if kind == "activation_range":
            if "activation_range" not in controls:
                unavailable("control_unavailable")
            if "activate" not in p and "deactivate" not in p:
                invalid("activate")
            cfg = state["activation_range"]
            if "activate" in p:
                cfg["activate"] = self._num_field(p, "activate", cfg["min"], cfg["max"])
            if "deactivate" in p:
                cfg["deactivate"] = self._num_field(p, "deactivate", cfg["min"], cfg["max"])
        elif kind == "threshold":
            if "threshold" not in controls:
                unavailable("control_unavailable")
            if "threshold" not in p and "activate_above" not in p:
                invalid("threshold")
            cfg = state["threshold"]
            if "threshold" in p:
                cfg["threshold"] = self._num_field(p, "threshold", cfg["min"], cfg["max"])
            if "activate_above" in p:
                cfg["activate_above"] = boolean(p, "activate_above")
        elif kind == "capacity":
            if "capacity" not in controls:
                unavailable("control_unavailable")
            cfg = state["capacity"]
            cfg["max_capacity"] = self._num_field(p, "max_capacity", cfg["min"], cfg["max"])
        elif kind == "valve":
            if "valve" not in controls:
                unavailable("control_unavailable")
            cfg = state["valve"]
            cfg["desired_flow_kg_s"] = self._num_field(p, "flow_kg_s", 0.0, cfg["max_flow_kg_s"])
        elif kind == "switch":
            if "switch_on" not in controls:
                unavailable("control_unavailable")
            state["switch_on"] = boolean(p, "on")
        else:
            unavailable("control_unavailable")
        return {"instance_id": id, "kind": kind, "controls": self._controls_info(s, id)}

    def set_building_priority(self, p: JsonObject) -> JsonObject:
        id, priority = integer(p, "instance_id"), integer(p, "priority", None, 1, 9)
        s = self.building_for(id)
        if self.building_row(s)["priority"] is None: unavailable("no_priority")
        self.building_priority[id] = priority
        return {"instance_id": id, "priority": priority}

    def set_storage_policy(self, p: JsonObject) -> JsonObject:
        id, index, marked = integer(p, "instance_id"), integer(p, "storage_index"), boolean(p, "only_fetch_marked")
        self.inspect_building({"instance_id": id})
        storages = self.storages.get(id, [])
        if not 0 <= index < len(storages): unknown("storage_index", index)
        if not storages[index]["can_set_only_fetch_marked"]: unavailable("storage_policy_unavailable")
        storages[index]["only_fetch_marked"] = marked
        return {"instance_id": id, "storage_index": index, "only_fetch_marked": marked}

    def assign_building(self, p: JsonObject) -> JsonObject:
        id = integer(p, "instance_id")
        if "duplicant_id" not in p: invalid("duplicant_id")
        dupe = None if p["duplicant_id"] is None else integer(p, "duplicant_id")
        s = self.building_for(id)
        if dupe is not None: self.duplicant_for(dupe)
        if not self.building_row(s)["can_assign"]: unavailable("cannot_assign")
        if dupe is None: self.assignments.pop(id, None)
        else: self.assignments[id] = dupe
        return {"instance_id": id, "assigned_duplicant_id": dupe}

    def building_available(self, definition: Definition) -> bool:
        return definition.available or definition.id in self.unlocked_buildings

    def tech_for(self, id: str) -> JsonObject:
        if id not in self.techs: unknown("tech_id", id)
        return self.techs[id]

    def complete(self, id: str) -> bool:
        return self.research_progress.get(id, 0) >= 100

    def available_tech(self, tech: JsonObject) -> bool:
        return not self.complete(tech["id"]) and all(self.complete(id) for id in tech["prerequisites"])

    def research_queue(self) -> JsonObject:
        return {"active": self.queue[0] if self.queue else None, "target": self.queue[-1] if self.queue else None,
                "queue": list(self.queue)}

    def summary_research(self) -> JsonObject:
        active = self.research_queue()["active"]
        return {"active": active, "progress_pct": self.research_progress.get(active, 0.0)}

    def research_list(self, p: JsonObject) -> JsonObject:
        query, only, paging = string(p, "query", ""), boolean(p, "only_available", False), page(p)
        rows = [{**tech, "completed": self.complete(id), "available": self.available_tech(tech),
                 "progress_pct": self.research_progress.get(id, 0.0)}
                for id, tech in sorted(self.techs.items()) if matches(query, id, tech["name"])
                and (not only or self.available_tech(tech))]
        return paginate(rows, paging, **self.research_queue())

    def select_research(self, p: JsonObject) -> JsonObject:
        id, clear = string(p, "tech_id"), boolean(p, "clear_queue", False)
        self.tech_for(id)
        if self.complete(id): unavailable("research_unavailable")
        if clear: self.queue.clear()
        def enqueue(tech_id: str) -> None:
            if self.complete(tech_id) or tech_id in self.queue: return
            for prior in self.techs[tech_id]["prerequisites"]: enqueue(prior)
            self.queue.append(tech_id)
        enqueue(id)
        return self.research_queue()

    def cancel_research(self, p: JsonObject) -> JsonObject:
        id = string(p, "tech_id")
        self.tech_for(id)
        if id in self.queue:
            # Remove queued dependents whose prerequisite was canceled.
            removed = {id}
            for item in self.queue:
                if any(prior in removed for prior in self.techs[item]["prerequisites"]): removed.add(item)
            self.queue = [item for item in self.queue if item not in removed]
        return self.research_queue()

    def duplicant_for(self, id: int) -> JsonObject:
        found = next((d for d in self.game.duplicants if d["id"] == id), None)
        if found is None: unknown("duplicant_id", id)
        return found

    def dupe_row(self, dupe: JsonObject) -> JsonObject:
        return {**self.game.duplicant_summary(dupe), "world_id": self.world_of(dupe["x"], dupe["y"])}

    def duplicants(self, p: JsonObject) -> JsonObject:
        id, paging = optional_int(p, "world_id"), page(p)
        if id is not None: self.world(id)
        rows = [self.dupe_row(d) for d in sorted(self.game.duplicants, key=lambda d: d["id"])
                if id is None or self.world_of(d["x"], d["y"]) == id]
        return paginate(rows, paging, world_id=id)

    def learnable(self, id: int, skill: JsonObject) -> bool:
        mastered = self.dupe_skills.get(id, set())
        return self.skill_points.get(id, 2) > 0 and skill["id"] not in mastered and set(skill["prerequisites"]) <= mastered

    def inspect_duplicant(self, p: JsonObject) -> JsonObject:
        id = integer(p, "duplicant_id")
        include_internal = boolean(p, "include_internal_attributes", False)
        dupe = self.duplicant_for(id)
        attrs = [{"id": "Construction", "name": "建造", "value": 3.0}]
        if include_internal:
            attrs.append({"id": "CaloriesMax", "name": "最大卡路里", "value": 4000000.0})
        return {**self.dupe_row(dupe), "model": "Minion", "traits": [{"id": "QuickLearner", "name": "快速学习"}],
                "attributes": attrs,
                "needs": {"bladder_pct": 30.0, "stamina_pct": 90.0, "immune_pct": 100.0, "radiation_pct": 0.0},
                "body": {"temperature_c": 37.0, "disease_idx": 255, "disease_count": 0},
                "available_skill_points": self.skill_points.get(id, 2),
                "skills": [{**skill, "mastered": skill["id"] in self.dupe_skills.get(id, set()),
                            "learnable": self.learnable(id, skill)} for _, skill in sorted(self.skill_catalog.items())],
                "work_priorities": [{"id": group, "name": name,
                                     "priority": self.priorities.get(id, {}).get(group, 3 if group not in self.disabled_groups.get(id, set()) else 0),
                                     "disabled": group in self.disabled_groups.get(id, set())}
                                    for group, name in sorted(self.group_names.items())],
                "forbidden_foods": sorted(self.forbidden_foods.get(id, set()))}

    def duplicant_reachability(self, p: JsonObject) -> JsonObject:
        id = integer(p, "duplicant_id")
        cells = self.cells(p)
        dupe = self.duplicant_for(id)
        world = self.world_of(dupe["x"], dupe["y"])
        rows = []
        for x, y in cells:
            row = dict(x=x, y=y, explored=self.visible(x, y))
            if row["explored"]:
                reachable = world is not None and self.world_of(x,y) == world and self.game._is_non_solid_explored(x,y)
                reachable = reachable and (x,y) not in self.game.unreachable_cells
                row.update(reachable=reachable, navigation_cost=abs(x-dupe["x"])+abs(y-dupe["y"]) if reachable else None)
            rows.append(row)
        return {"duplicant_id": id, "cells": rows, "count": len(rows)}

    def set_work_priority(self, p: JsonObject) -> JsonObject:
        id, group, priority = integer(p, "duplicant_id"), string(p, "chore_group_id"), integer(p, "priority", None, 0, 5)
        self.duplicant_for(id)
        if group not in self.group_names: unknown("chore_group_id", group)
        if priority and group in self.disabled_groups.get(id, set()): unavailable("work_disabled")
        self.priorities.setdefault(id, {})[group] = priority
        return {"duplicant_id": id, "chore_group_id": group, "priority": priority}

    def learn_skill(self, p: JsonObject) -> JsonObject:
        id, skill_id = integer(p, "duplicant_id"), string(p, "skill_id")
        self.duplicant_for(id)
        if skill_id not in self.skill_catalog: unknown("skill_id", skill_id)
        mastered = self.dupe_skills.setdefault(id, set())
        if skill_id not in mastered:
            if not self.learnable(id, self.skill_catalog[skill_id]): unavailable("skill_unavailable")
            mastered.add(skill_id)
            self.skill_points[id] = self.skill_points.get(id, 2) - 1
        return {"duplicant_id": id, "skill_id": skill_id, "mastered": True, "available_skill_points": self.skill_points.get(id, 2)}

    def set_food_permission(self, p: JsonObject) -> JsonObject:
        id, food, allowed = integer(p, "duplicant_id"), string(p, "food_id"), boolean(p, "allowed")
        self.duplicant_for(id)
        if food not in self.food_ids: unknown("food_id", food)
        forbidden = self.forbidden_foods.setdefault(id, set())
        if allowed: forbidden.discard(food)
        else: forbidden.add(food)
        return {"duplicant_id": id, "food_id": food, "allowed": allowed}

    def move_duplicant_to(self, p: JsonObject) -> JsonObject:
        id, x, y = integer(p, "duplicant_id"), integer(p, "x"), integer(p, "y")
        if not (0 <= x < self.game.width and 0 <= y < self.game.height):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        dupe = self.duplicant_for(id)
        world = self.world_of(dupe["x"], dupe["y"])
        reachable = (
            self.visible(x, y)
            and world is not None
            and self.world_of(x, y) == world
            and self.game._is_non_solid_explored(x, y)
            and (x, y) not in self.game.unreachable_cells
        )
        if not reachable:
            unavailable("unreachable")
        dupe["x"], dupe["y"] = x, y
        dupe["current_chore"] = "MoveTo"
        return {"duplicant_id": id, "x": x, "y": y}

    def camera_focus(self, p: JsonObject) -> JsonObject:
        x, y = integer(p, "x"), integer(p, "y")
        zoom = None
        if "zoom" in p:
            raw = p["zoom"]
            if type(raw) not in (int, float) or raw != raw or not (2.0 <= float(raw) <= 20.0):
                invalid("zoom")
            zoom = float(raw)
        if not (0 <= x < self.game.width and 0 <= y < self.game.height):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        target_world = self.world_of(x, y)
        if target_world is None:
            unavailable("camera_unavailable")
        if target_world != self.game.active_world["id"]:
            self.world_select({"world_id": target_world})
        if zoom is not None:
            self.camera_state["orthographic_size"] = zoom
        self.camera_state["x"], self.camera_state["y"] = x, y
        return {
            "x": x, "y": y,
            "world_id": self.game.active_world["id"],
            "orthographic_size": self.camera_state["orthographic_size"],
        }

    def rooms(self, p: JsonObject) -> JsonObject:
        id, paging = optional_int(p, "world_id"), page(p)
        world = self.world(id)
        # A deterministic initial enclosed area; only report visible, non-solid cells.
        cavity = {(x, y) for x in range(24, 41) for y in range(18, 31)
                  if self.contains(world, x, y) and self.game._is_non_solid_explored(x, y)}
        rows = []
        if cavity:
            xs, ys = zip(*cavity)
            ids = [self.building_ids[s] for s in self.structures(world["id"]) if s.cells() & cavity]
            inspected = [self.game.inspect(x, y) for x, y in cavity]
            open_cells = [cell for cell in inspected if cell["state"] != "solid"]
            environment = dict(
                breathable_pct=100 * sum(c["element"] in {"Oxygen", "ContaminatedOxygen"} and c["mass_kg"] >= 0.05
                                        for c in open_cells) / len(open_cells) if open_cells else None,
                avg_temperature_c=sum(c["temperature_c"] for c in open_cells) / len(open_cells) if open_cells else None,
                liquid_cells=sum(c["state"] == "liquid" for c in open_cells),
                gas_mass_kg=sum(c["mass_kg"] for c in open_cells if c["state"] == "gas"))
            rows.append(dict(room_type="Misc", name="普通房间", x=min(xs), y=min(ys),
                             w=max(xs)-min(xs)+1, h=max(ys)-min(ys)+1,
                             explored_cells=len(cavity), partial=False, building_ids=ids, environment=environment))
        return paginate(rows, paging, world_id=world["id"])

    @staticmethod
    def utility_kind(s: Structure) -> str | None:
        return {"Wire": "wire", "LogicWire": "logic", "GasConduit": "gas", "LiquidConduit": "liquid", "SolidConduit": "solid"}.get(s.building)

    def connection_mask(self, s: Structure, structures: list[Structure]) -> int:
        neighbors = {(item.x, item.y) for item in structures if item.building == s.building}
        return sum(bit for dx, dy, bit in ((-1, 0, 1), (1, 0, 2), (0, 1, 4), (0, -1, 8))
                   if (s.x + dx, s.y + dy) in neighbors)

    def wire_network(self, s: Structure, structures: list[Structure]) -> int:
        index = {(item.x, item.y): item for item in structures if item.building == s.building}
        visited, pending = set(), [(s.x, s.y)]
        while pending:
            point = pending.pop()
            if point in visited or point not in index: continue
            visited.add(point)
            x, y = point
            pending.extend([(x-1,y), (x+1,y), (x,y-1), (x,y+1)])
        return min(self.building_ids[index[point]] for point in visited)

    def power(self, p: JsonObject) -> JsonObject:
        id, paging = optional_int(p, "world_id"), page(p)
        world = self.world(id)
        structures = self.structures(world["id"])
        rows = []
        for s in structures:
            wire, generator = None, None
            if s.building == "Wire":
                mask = self.connection_mask(s, structures)
                wire = dict(network_id=self.wire_network(s, structures), connected=bool(mask),
                            rated_w=1000.0, connections=mask)
            definition = CATALOG[s.building]
            if definition.generates:
                generator = dict(circuit_id=world["id"], rated_w=definition.generates, stored_j=0.0, capacity_j=0.0)
            if wire is not None or generator is not None:
                rows.append(dict(instance_id=self.building_ids[s], id=s.building, x=s.x, y=s.y, wire=wire, generator=generator))
        return paginate(rows, paging, world_id=world["id"])

    def power_circuits(self, p: JsonObject) -> JsonObject:
        world = self.world(optional_int(p, "world_id"))
        structures = self.structures(world["id"])
        wires = [s for s in structures if s.building == "Wire"]
        gens = [s for s in structures if CATALOG[s.building].generates > 0]
        consumers = [s for s in structures if CATALOG[s.building].consumes > 0]
        batteries = [s for s in structures if s.building == "Battery"]
        circuits = []
        if wires or gens:
            used = sum(CATALOG[s.building].consumes for s in consumers if self.building_enabled.get(self.building_ids[s], True))
            needed = sum(CATALOG[s.building].consumes for s in consumers)
            gen_w = sum(CATALOG[s.building].generates for s in gens if self.building_enabled.get(self.building_ids[s], True))
            max_safe = 1000.0
            circuits.append(dict(
                circuit_id=world["id"],
                watts_used=used,
                watts_needed_when_active=needed,
                watts_generated=gen_w,
                potential_watts_generated=sum(CATALOG[s.building].generates for s in gens),
                max_safe_w=max_safe,
                overloaded=used > max_safe,
                joules_available=len(batteries) * 10000.0,
                battery_min_pct=100.0 if batteries else None,
                wire_count=len(wires),
                generator_count=len(gens),
                consumer_count=len(consumers),
                battery_count=len(batteries),
            ))
        return {"world_id": world["id"], "circuits": circuits}

    def utilities(self, p: JsonObject) -> JsonObject:
        cells = self.cells(p)
        structures = self.structures()
        rows = []
        for x, y in cells:
            row = dict(x=x, y=y, explored=self.visible(x, y))
            if row["explored"]:
                entries = []
                for s in structures:
                    kind = self.utility_kind(s)
                    if kind is not None and (x, y) in s.cells():
                        mask = self.connection_mask(s, structures)
                        entry: JsonObject = dict(instance_id=self.building_ids[s], id=s.building, kind=kind,
                                                 connected=bool(mask), connections=mask)
                        if kind == "logic":
                            entry["signal"] = self.logic_signals.get((x, y), 0)
                        elif kind in ("gas", "liquid", "solid"):
                            entry["contents"] = deepcopy(self.conduit_contents.get((kind, x, y)))
                        entries.append(entry)
                row["utilities"] = entries
            rows.append(row)
        return {"cells": rows, "count": len(rows)}

    def build_utility_path(self, p: JsonObject) -> JsonObject:
        id = string(p, "building")
        raw = p.get("cells")
        if not isinstance(raw, list) or len(raw) < 2:
            invalid("cells")
        cells: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for pair in raw:
            if not isinstance(pair, list) or len(pair) != 2 or any(type(v) is not int or not -(2**31) <= v < 2**31 for v in pair):
                invalid("cells")
            point = (pair[0], pair[1])
            if point in seen or (cells and abs(point[0]-cells[-1][0])+abs(point[1]-cells[-1][1]) != 1):
                invalid("cells")
            seen.add(point)
            cells.append(point)
        materials, priority = strings(p, "materials"), integer(p, "priority", 5, 1, 9)
        if len(cells) > 128: raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        if any(not (0 <= x < self.game.width and 0 <= y < self.game.height) for x,y in cells):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        definition = self.game._find_building(id)
        slots = self.game._material_options(definition)
        if materials is not None and (len(materials) != len(slots) or any(
            material not in {option["id"] for option in slot["options"]} for material, slot in zip(materials, slots)
        )):
            invalid("materials")
        if id not in ("Wire", "GasConduit", "LiquidConduit", "LogicWire", "SolidConduit"):
            raise BridgeError(UNSUPPORTED_BUILDING, "暂不支持此路径建筑")
        if not self.building_available(definition):
            raise BridgeError(BUILDING_LOCKED, "建筑尚未解锁")
        selected = materials if materials is not None else [slot["options"][0]["id"] for slot in slots]
        world = self.world(None)
        if self.instant_build or self.player_dragging or any(not self.visible(x,y,world["id"]) for x,y in cells):
            unavailable("path_unavailable")
        result: JsonObject = dict(placed=0, already_present=0, materials=selected,
                                  skipped_total=0, reasons={}, skipped=[], unexpected=[])
        for x, y in cells:
            s = Structure(id, x, y)
            if s in self.game._structures_at(x,y) or s in self.game.building_orders:
                result["already_present"] += 1
            else:
                self.game.building_orders[s] = BuildingOrder(s, "build", priority, tuple(selected))
                result["placed"] += 1
        if result["placed"]:
            self.game._remember_pending_orders()
        return result

    def cleanup_list(self, p: JsonObject) -> JsonObject:
        id, paging = optional_int(p, "world_id"), page(p)
        world = self.world(id)
        rows = sorted((row for row in self.cleanup.values() if self.visible(row["x"], row["y"], world["id"])),
                      key=lambda row: (row["kind"], row["instance_id"]))
        return paginate(rows, paging, world_id=world["id"])

    def set_cleanup(self, p: JsonObject) -> JsonObject:
        kind = string(p, "kind")
        if kind not in ("sweep", "harvest"): invalid("kind")
        id, marked = integer(p, "instance_id"), boolean(p, "marked")
        priority = integer(p, "priority", None, 1, 9) if "priority" in p else None
        auto_harvest = None
        if "auto_harvest" in p:
            if kind != "harvest":
                invalid("auto_harvest")
            auto_harvest = boolean(p, "auto_harvest")
        row = self.cleanup.get(id)
        if row is None or row["kind"] != kind or not self.visible(row["x"], row["y"]): unknown("instance_id", id)
        if priority is not None and row["priority"] is None: unavailable("no_priority")
        if marked and not row["available"]: unavailable("cleanup_unavailable")
        row["marked"] = marked
        if not marked: self._cleanup_progress.pop(id, None)
        if priority is not None: row["priority"] = priority
        if auto_harvest is not None: row["auto_harvest"] = auto_harvest
        return deepcopy(row)

    def mop(self, p: JsonObject) -> JsonObject:
        parsed = self.game._validate_area_syntax(p)
        marked, priority = boolean(p, "marked", True), integer(p, "priority", 5, 1, 9)
        cells = self.game._resolve_area_cells(parsed)
        if marked and self.instant_build: unavailable("cleanup_unavailable")
        result: JsonObject = dict(affected=0, skipped_total=0, reasons={}, skipped=[])
        for x, y in cells:
            point = (x, y)
            reason = None
            if not self.visible(x, y): reason = "unexplored"
            elif marked and point in self.mop_orders: reason = "already_marked"
            elif not marked and point not in self.mop_orders: reason = "not_marked"
            elif marked and self.game.inspect(x, y)["state"] != "liquid": reason = "invalid_location"
            if reason:
                self.game._skip(result, x, y, reason)
                continue
            if marked: self.mop_orders[point] = priority
            else:
                self.mop_orders.pop(point)
                self._mop_progress.pop(point, None)
            result["affected"] += 1
        return result

    def inspect_mop(self, p: JsonObject) -> JsonObject:
        rows = []
        for x, y in self.cells(p):
            row = dict(x=x, y=y, explored=self.visible(x, y))
            if row["explored"]:
                row.update(marked=(x, y) in self.mop_orders, priority=self.mop_orders.get((x, y)))
            rows.append(row)
        return {"cells": rows, "count": len(rows)}

    def schedule_list(self, p: JsonObject) -> JsonObject:
        return {"schedules": [
            dict(index=i, name=s["name"], blocks=list(s["blocks"]),
                 current_block=int(self.game.elapsed % 600 / 25) % len(s["blocks"]),
                 duplicant_ids=sorted(d["id"] for d in self.game.duplicants if self.schedule_assignments.get(d["id"], 0) == i))
            for i, s in enumerate(self.schedules)
        ]}

    def schedule_for(self, index: int, expected: str) -> JsonObject:
        if not 0 <= index < len(self.schedules): unknown("schedule_index", index)
        schedule = self.schedules[index]
        if schedule["name"] != expected: unavailable("schedule_changed")
        return schedule

    def schedule_assign(self, p: JsonObject) -> JsonObject:
        index, name, id = integer(p, "schedule_index"), string(p, "expected_name"), integer(p, "duplicant_id")
        self.duplicant_for(id)
        self.schedule_for(index, name)
        self.schedule_assignments[id] = index
        return {"schedule_index": index, "duplicant_id": id}

    def schedule_duplicate(self, p: JsonObject) -> JsonObject:
        index, expected = integer(p, "schedule_index"), string(p, "expected_name")
        name = string(p, "name") if "name" in p else None
        schedule = deepcopy(self.schedule_for(index, expected))
        schedule["name"] = strip_tags(name) if name is not None else schedule["name"] + " (副本)"
        self.schedules.append(schedule)
        return {"schedule_index": len(self.schedules) - 1, "name": schedule["name"]}

    def schedule_set_blocks(self, p: JsonObject) -> JsonObject:
        index, expected = integer(p, "schedule_index"), string(p, "expected_name")
        blocks = strings(p, "blocks")
        if blocks is None:
            invalid("blocks")
        schedule = self.schedule_for(index, expected)
        if len(blocks) != len(schedule["blocks"]) or any(b not in self.schedule_group_ids for b in blocks):
            invalid("blocks")
        schedule["blocks"] = list(blocks)
        return {"schedule_index": index, "name": schedule["name"], "blocks": list(blocks)}

    def printing_status(self, p: JsonObject) -> JsonObject:
        world = self.world(None)
        available = self.printing_remaining <= 0 and any(self.contains(world, pod["x"], pod["y"]) for pod in self.game.printing_pods)
        options = []
        care_packages = []
        if self.printing_open and available:
            options = [dict(option_id=f"{self.printing_generation}:0", name="模拟候选人",
                            traits=[{"id": "QuickLearner", "name": "快速学习"}], attributes={"Construction": 3})]
            care_packages = [dict(option_id=f"{self.printing_generation}:pkg:0", item_id="SandStone",
                                  name="砂岩", quantity=1000.0)]
        return {"available": available, "time_remaining_s": max(0, self.printing_remaining), "total_wait_s": 600.0,
                "world_id": world["id"], "options": options, "care_packages": care_packages,
                "unavailable_option_count": 0}

    def open_printing(self) -> None:
        """Simulate a player opening the printing choices, with a new offer identity."""
        self.printing_open = True
        self.printing_generation += 1

    def printing_open_request(self, p: JsonObject) -> JsonObject:
        if not self.printing_status({})["available"]: unavailable("printing_not_ready")
        if not self.printing_open: self.open_printing()
        return self.printing_status({})

    def choose_duplicant(self, p: JsonObject) -> JsonObject:
        option = string(p, "option_id")
        status = self.printing_status({})
        if not status["available"] or not self.printing_open: unavailable("printing_not_ready")
        if not any(row["option_id"] == option for row in status["options"]): unknown("option_id", option)
        world = self.world(None)
        pod = next(pod for pod in self.game.printing_pods if self.contains(world, pod["x"], pod["y"]))
        id = max((d["id"] for d in self.game.duplicants), default=1000) + 1
        self.game.duplicants.append(dict(id=id, name="模拟候选人", x=pod["x"], y=pod["y"],
                                          current_chore=None, stress=0.0, calories=3500.0, breath=100.0, health=100.0, flags=["idle"]))
        self.printing_remaining = 600.0
        self.printing_open = False
        return {"accepted": True, "option_id": option}

    def choose_care_package(self, p: JsonObject) -> JsonObject:
        option = string(p, "option_id")
        status = self.printing_status({})
        if not status["available"] or not self.printing_open: unavailable("printing_not_ready")
        pkg = next((row for row in status["care_packages"] if row["option_id"] == option), None)
        if pkg is None: unknown("option_id", option)
        world = self.world(None)
        stock = self.game.material_stock.setdefault(world["id"], {})
        stock[pkg["item_id"]] = stock.get(pkg["item_id"], 0.0) + pkg["quantity"]
        self.printing_remaining = 600.0
        self.printing_open = False
        return {"accepted": True, "option_id": option}

    def reject_printing(self, p: JsonObject) -> JsonObject:
        if not self.printing_status({})["available"]: unavailable("printing_not_ready")
        self.printing_remaining = 600.0
        self.printing_open = False
        return self.printing_status({})

    def advance(self, seconds: float) -> None:
        if self.game.duplicants:
            if self.queue and any(s.building == "ResearchCenter" for s in self.game.completed_structures):
                tech = self.queue[0]
                self.research_progress[tech] = min(100.0, self.research_progress.get(tech, 0.0) + seconds)
                if self.complete(tech):
                    self.queue.pop(0)
                    self.unlocked_buildings.update(self.techs[tech]["unlocks"])
            self.printing_remaining = max(0.0, self.printing_remaining - seconds)

            for id, row in list(self.cleanup.items()):
                if not row["marked"]: continue
                self._cleanup_progress[id] = self._cleanup_progress.get(id, 0) + seconds
                if self._cleanup_progress[id] >= 10:
                    self._cleanup_progress.pop(id, None)
                    if row["kind"] == "sweep":
                        self.cleanup.pop(id)
                    else:
                        row.update(marked=False, available=False)
                        self.game.food_calories_kcal += 1000
            for point in list(self.mop_orders):
                self._mop_progress[point] = self._mop_progress.get(point, 0) + seconds
                if self._mop_progress[point] >= 10:
                    self._mop_progress.pop(point)
                    self.mop_orders.pop(point)
                    self.mopped_cells.add(point)
