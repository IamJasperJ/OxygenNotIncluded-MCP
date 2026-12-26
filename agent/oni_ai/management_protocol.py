"""Typed result shapes for the M2 protocol; definitions follow docs/PROTOCOL.md."""

from typing import Literal, NotRequired, TypedDict

from .protocol import Duplicant, InspectResult, JsonObject, ListOrdersResult, SummaryResult, UnexploredResult, ViewAreaResult


class Page[T](TypedDict):
    total: int
    offset: int
    truncated: bool
    items: list[T]


class WorldPage[T](Page[T]):
    world_id: int | None


class WorldInfo(TypedDict):
    id: int
    name: str
    x: int
    y: int
    w: int
    h: int
    is_module_interior: bool


class Worlds(TypedDict):
    active_world_id: int
    worlds: list[WorldInfo]


class WorldSelection(TypedDict):
    active_world_id: int


class WorldSnapshot(TypedDict):
    summary: SummaryResult
    maps: list[ViewAreaResult]
    orders: ListOrdersResult


class CellBatch[T](TypedDict):
    cells: list[T]
    count: int


class ResourceItem(TypedDict):
    id: str
    name: str
    total_kg: float | None
    accessible_kg: float | None


class ResourcePage(WorldPage[ResourceItem]):
    inventory_ready: bool
    food_calories_kcal: float


class BuildingInstance(TypedDict):
    instance_id: int
    id: str
    name: str
    x: int
    y: int
    w: int
    h: int
    priority: int | None
    status: list[str]
    can_assign: bool
    power_consumption_w: float


class StoredItem(TypedDict):
    id: str
    mass_kg: float


class StorageInfo(TypedDict):
    index: int
    capacity_kg: float
    mass_kg: float
    filter_tags: list[str]
    only_fetch_marked: bool
    can_set_only_fetch_marked: bool
    items: list[StoredItem]


class BuildingInstanceDetails(BuildingInstance):
    world_id: int | None
    storages: list[StorageInfo]
    assigned_duplicant_id: int | None
    enabled: NotRequired[bool | None]
    waiting_for_disable: NotRequired[bool | None]
    operational: NotRequired[bool | None]
    recipes: NotRequired[list[JsonObject] | None]
    storage_filter: NotRequired[JsonObject | None]
    element_filter: NotRequired[JsonObject | None]
    plantable: NotRequired[JsonObject | None]
    controls: NotRequired[JsonObject | None]


class ResearchQueue(TypedDict):
    active: str | None
    target: str | None
    queue: list[str]


class Technology(TypedDict):
    id: str
    name: str
    description: str
    completed: bool
    available: bool
    progress_pct: float
    prerequisites: list[str]
    unlocks: list[str]
    costs: dict[str, float]


class ResearchPage(Page[Technology], ResearchQueue):
    pass


class DuplicantInfo(Duplicant):
    world_id: int | None


class Trait(TypedDict):
    id: str
    name: str


class Attribute(Trait):
    value: float


class Skill(Trait):
    description: str
    tier: int
    prerequisites: list[str]
    mastered: bool
    learnable: bool


class WorkPriority(Trait):
    priority: int
    disabled: bool


class DuplicantDetails(DuplicantInfo):
    model: str
    traits: list[Trait]
    attributes: list[Attribute]
    needs: dict[str, float | None]
    body: JsonObject | None
    available_skill_points: int | None
    skills: list[Skill]
    work_priorities: list[WorkPriority]
    forbidden_foods: list[str]


class ReachabilityCell(UnexploredResult):
    reachable: NotRequired[bool]
    navigation_cost: NotRequired[int | None]


class ReachabilityBatch(CellBatch[ReachabilityCell]):
    duplicant_id: int


class RoomInfo(TypedDict):
    room_type: str
    name: str
    x: int
    y: int
    w: int
    h: int
    explored_cells: int
    partial: bool
    building_ids: list[int]
    environment: dict[str, float | int | None]


class WireState(TypedDict):
    network_id: int
    connected: bool
    rated_w: float
    connections: int


class GeneratorState(TypedDict):
    circuit_id: int
    rated_w: float
    stored_j: float
    capacity_j: float


class PowerItem(TypedDict):
    instance_id: int
    id: str
    x: int
    y: int
    wire: WireState | None
    generator: GeneratorState | None


class PowerCircuitInfo(TypedDict):
    circuit_id: int
    watts_used: float | None
    watts_needed_when_active: float
    watts_generated: float
    potential_watts_generated: float
    max_safe_w: float
    overloaded: bool
    joules_available: float
    battery_min_pct: float | None
    wire_count: int
    generator_count: int
    consumer_count: int
    battery_count: int


class PowerCircuits(TypedDict):
    world_id: int
    circuits: list[PowerCircuitInfo]


class UtilityItem(TypedDict):
    instance_id: int
    id: str
    kind: Literal["wire", "logic", "gas", "liquid", "solid"]
    connected: bool
    connections: int | None
    contents: NotRequired[JsonObject | None]
    signal: NotRequired[int | None]


class UtilityCell(UnexploredResult):
    utilities: NotRequired[list[UtilityItem]]


class CleanupItem(TypedDict):
    instance_id: int
    id: str
    name: str
    x: int
    y: int
    kind: Literal["sweep", "harvest"]
    marked: bool
    priority: int | None
    available: bool


class MopCell(UnexploredResult):
    marked: NotRequired[bool]
    priority: NotRequired[int | None]


class ScheduleInfo(TypedDict):
    index: int
    name: str
    blocks: list[str]
    current_block: int
    duplicant_ids: list[int]


class Schedules(TypedDict):
    schedules: list[ScheduleInfo]


class PrintingOption(TypedDict):
    option_id: str
    name: str
    traits: list[Trait]
    attributes: dict[str, int]


class CarePackageOption(TypedDict):
    option_id: str
    item_id: str
    name: str
    quantity: float


class PrintingStatus(TypedDict):
    available: bool
    time_remaining_s: float | None
    total_wait_s: float | None
    world_id: int
    options: list[PrintingOption]
    care_packages: NotRequired[list[CarePackageOption]]
    unavailable_option_count: int


class UtilityPathResult(TypedDict):
    placed: int
    already_present: int
    materials: list[str]
    skipped_total: int
    reasons: dict[str, int]
    skipped: list[JsonObject]
    unexpected: list[dict[str, int]]
