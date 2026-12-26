"""Typed convenience methods for the management protocol domains."""

from typing import Any, TYPE_CHECKING

from .protocol import BatchOrderResult, InspectResult, JsonObject, Overlay, UnexploredResult
from .management_protocol import (
    BuildingInstance, BuildingInstanceDetails, CellBatch, CleanupItem, DuplicantDetails,
    DuplicantInfo, MopCell, PowerCircuits, PowerItem, PrintingStatus, ReachabilityBatch, ResearchPage,
    ResearchQueue, ResourcePage, RoomInfo, Schedules, UtilityCell, UtilityPathResult,
    WorldPage, WorldSelection, WorldSnapshot, Worlds,
)

if TYPE_CHECKING:
    from .bridge_client import BridgeClient


class ManagementClient:
    def __init__(self, client: "BridgeClient") -> None:
        self._client = client

    async def list_worlds(self) -> Worlds:
        return await self._client.call("world.list")

    async def select_world(self, world_id: int) -> WorldSelection:
        params: JsonObject = {"world_id": world_id}
        return await self._client.call("world.select", params)

    async def read_snapshot(self, rect: dict[str, int], overlays: list[Overlay] | None = None, orders_limit: int = 20) -> WorldSnapshot:
        params: JsonObject = {"rect": rect, "orders_limit": orders_limit}
        if overlays is not None:
            params["overlays"] = overlays
        return await self._client.call("world.snapshot", params)

    async def inspect_many(self, area: dict[str, Any]) -> CellBatch[InspectResult | UnexploredResult]:
        params: JsonObject = {"area": area}
        return await self._client.call("world.inspect_many", params)

    async def list_resources(self, world_id: int | None = None, query: str = "", tags: list[str] | None = None, limit: int = 100, offset: int = 0) -> ResourcePage:
        params: JsonObject = {"query": query, "limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        if tags is not None:
            params["tags"] = tags
        return await self._client.call("resources.list", params)

    async def list_building_instances(self, world_id: int | None = None, query: str = "", limit: int = 100, offset: int = 0) -> WorldPage[BuildingInstance]:
        params: JsonObject = {"query": query, "limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("buildings.list", params)

    async def inspect_building_instance(self, instance_id: int) -> BuildingInstanceDetails:
        params: JsonObject = {"instance_id": instance_id}
        return await self._client.call("buildings.inspect", params)

    async def set_building_priority(self, instance_id: int, priority: int) -> JsonObject:
        params: JsonObject = {"instance_id": instance_id, "priority": priority}
        return await self._client.call("buildings.set_priority", params)

    async def assign_building(self, instance_id: int, duplicant_id: int | None) -> JsonObject:
        params: JsonObject = {"instance_id": instance_id, "duplicant_id": duplicant_id}
        return await self._client.call("buildings.assign", params)

    async def list_research(self, query: str = "", only_available: bool = False, limit: int = 100, offset: int = 0) -> ResearchPage:
        params: JsonObject = {"query": query, "only_available": only_available, "limit": limit, "offset": offset}
        return await self._client.call("research.list", params)

    async def select_research(self, tech_id: str, clear_queue: bool = False) -> ResearchQueue:
        params: JsonObject = {"tech_id": tech_id, "clear_queue": clear_queue}
        return await self._client.call("research.select", params)

    async def cancel_research(self, tech_id: str) -> ResearchQueue:
        params: JsonObject = {"tech_id": tech_id}
        return await self._client.call("research.cancel", params)

    async def list_duplicants(self, world_id: int | None = None, limit: int = 100, offset: int = 0) -> WorldPage[DuplicantInfo]:
        params: JsonObject = {"limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("duplicants.list", params)

    async def inspect_duplicant(self, duplicant_id: int, include_internal_attributes: bool = False) -> DuplicantDetails:
        params: JsonObject = {"duplicant_id": duplicant_id}
        if include_internal_attributes:
            params["include_internal_attributes"] = True
        return await self._client.call("duplicants.inspect", params)

    async def set_work_priority(self, duplicant_id: int, chore_group_id: str, priority: int) -> JsonObject:
        params: JsonObject = {"duplicant_id": duplicant_id, "chore_group_id": chore_group_id, "priority": priority}
        return await self._client.call("duplicants.set_work_priority", params)

    async def learn_skill(self, duplicant_id: int, skill_id: str) -> JsonObject:
        params: JsonObject = {"duplicant_id": duplicant_id, "skill_id": skill_id}
        return await self._client.call("duplicants.learn_skill", params)

    async def set_food_permission(self, duplicant_id: int, food_id: str, allowed: bool) -> JsonObject:
        params: JsonObject = {"duplicant_id": duplicant_id, "food_id": food_id, "allowed": allowed}
        return await self._client.call("duplicants.set_food_permission", params)

    async def list_rooms(self, world_id: int | None = None, limit: int = 100, offset: int = 0) -> WorldPage[RoomInfo]:
        params: JsonObject = {"limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("rooms.list", params)

    async def list_power(self, world_id: int | None = None, limit: int = 100, offset: int = 0) -> WorldPage[PowerItem]:
        params: JsonObject = {"limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("power.list", params)

    async def inspect_utilities(self, area: dict[str, Any]) -> CellBatch[UtilityCell]:
        params: JsonObject = {"area": area}
        return await self._client.call("utilities.inspect", params)

    async def list_cleanup(self, world_id: int | None = None, limit: int = 100, offset: int = 0) -> WorldPage[CleanupItem]:
        params: JsonObject = {"limit": limit, "offset": offset}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("cleanup.list", params)

    async def set_cleanup(
        self, kind: str, instance_id: int, marked: bool,
        priority: int | None = None, auto_harvest: bool | None = None,
    ) -> CleanupItem:
        params: JsonObject = {"kind": kind, "instance_id": instance_id, "marked": marked}
        if priority is not None:
            params["priority"] = priority
        if auto_harvest is not None:
            params["auto_harvest"] = auto_harvest
        return await self._client.call("cleanup.set", params)

    async def mop(self, area: dict[str, Any], marked: bool = True, priority: int = 5) -> BatchOrderResult:
        params: JsonObject = {"area": area, "marked": marked, "priority": priority}
        return await self._client.call("cleanup.mop", params)

    async def list_schedules(self) -> Schedules:
        return await self._client.call("schedules.list")

    async def assign_schedule(self, schedule_index: int, expected_name: str, duplicant_id: int) -> JsonObject:
        params: JsonObject = {"schedule_index": schedule_index, "expected_name": expected_name, "duplicant_id": duplicant_id}
        return await self._client.call("schedules.assign", params)

    async def duplicate_schedule(self, schedule_index: int, expected_name: str, name: str | None = None) -> JsonObject:
        params: JsonObject = {"schedule_index": schedule_index, "expected_name": expected_name}
        if name is not None:
            params["name"] = name
        return await self._client.call("schedules.duplicate", params)

    async def printing_status(self) -> PrintingStatus:
        return await self._client.call("printing.status")

    async def choose_duplicant(self, option_id: str) -> JsonObject:
        params: JsonObject = {"option_id": option_id}
        return await self._client.call("printing.choose_duplicant", params)

    async def reject_printing(self) -> PrintingStatus:
        return await self._client.call("printing.reject")

    async def set_storage_policy(self, instance_id: int, storage_index: int, only_fetch_marked: bool) -> JsonObject:
        return await self._client.call("buildings.set_storage_policy", {
            "instance_id": instance_id, "storage_index": storage_index, "only_fetch_marked": only_fetch_marked,
        })

    async def inspect_mop(self, area: dict[str, Any]) -> CellBatch[MopCell]:
        return await self._client.call("cleanup.inspect_mop", {"area": area})

    async def open_printing(self) -> PrintingStatus:
        return await self._client.call("printing.open")

    async def build_utility_path(
        self, building: str, cells: list[list[int]], materials: list[str] | None = None, priority: int = 5,
    ) -> UtilityPathResult:
        params: JsonObject = {"building": building, "cells": cells, "priority": priority}
        if materials is not None:
            params["materials"] = materials
        return await self._client.call("utilities.build_path", params)

    async def duplicant_reachability(self, duplicant_id: int, area: dict[str, Any]) -> ReachabilityBatch:
        return await self._client.call("duplicants.reachability", {"duplicant_id": duplicant_id, "area": area})

    async def set_building_enabled(self, instance_id: int, enabled: bool) -> JsonObject:
        return await self._client.call("buildings.set_enabled", {"instance_id": instance_id, "enabled": enabled})

    async def set_recipe_queue(self, instance_id: int, recipe_id: str, count: int) -> JsonObject:
        return await self._client.call("buildings.set_recipe_queue", {
            "instance_id": instance_id, "recipe_id": recipe_id, "count": count,
        })

    async def set_storage_filter(self, instance_id: int, tags: list[str]) -> JsonObject:
        return await self._client.call("buildings.set_storage_filter", {"instance_id": instance_id, "tags": tags})

    async def set_element_filter(self, instance_id: int, tag: str) -> JsonObject:
        return await self._client.call("buildings.set_element_filter", {"instance_id": instance_id, "tag": tag})

    async def list_power_circuits(self, world_id: int | None = None) -> PowerCircuits:
        params: JsonObject = {}
        if world_id is not None:
            params["world_id"] = world_id
        return await self._client.call("power.circuits", params)

    async def set_schedule_blocks(self, schedule_index: int, expected_name: str, blocks: list[str]) -> JsonObject:
        return await self._client.call("schedules.set_blocks", {
            "schedule_index": schedule_index, "expected_name": expected_name, "blocks": blocks,
        })

    async def choose_care_package(self, option_id: str) -> JsonObject:
        return await self._client.call("printing.choose_care_package", {"option_id": option_id})

    async def set_planting(
        self, instance_id: int, seed_id: str | None, auto_harvest: bool | None = None,
    ) -> JsonObject:
        params: JsonObject = {"instance_id": instance_id, "seed_id": seed_id}
        if auto_harvest is not None:
            params["auto_harvest"] = auto_harvest
        return await self._client.call("buildings.set_planting", params)

    async def set_building_control(self, instance_id: int, kind: str, **controls: Any) -> JsonObject:
        params: JsonObject = {"instance_id": instance_id, "kind": kind}
        for key, val in controls.items():
            if val is not None:
                params[key] = val
        return await self._client.call("buildings.set_control", params)

    async def move_duplicant_to(self, duplicant_id: int, x: int, y: int) -> JsonObject:
        return await self._client.call("duplicants.move_to", {"duplicant_id": duplicant_id, "x": x, "y": y})

    async def focus_camera(self, x: int, y: int, zoom: float | None = None) -> JsonObject:
        params: JsonObject = {"x": x, "y": y}
        if zoom is not None:
            params["zoom"] = zoom
        return await self._client.call("camera.focus", params)
