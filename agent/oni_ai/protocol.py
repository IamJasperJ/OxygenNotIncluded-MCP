"""Protocol v0 names and wire types; docs/PROTOCOL.md is authoritative."""

from typing import Any, Literal, NotRequired, TypedDict

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
PROTOCOL = 0
MAX_LINE_BYTES = 1024 * 1024
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
NOT_IN_GAME = -32000
OUT_OF_BOUNDS = -32001
AREA_TOO_LARGE = -32002
MAIN_THREAD_TIMEOUT = -32003
UNKNOWN_BUILDING = -32004
UNSUPPORTED_BUILDING = -32005
BUILDING_LOCKED = -32006
UNKNOWN_ENTITY = -32007
STATE_UNAVAILABLE = -32008
ERROR_CODES = (
    PARSE_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    INVALID_PARAMS,
    INTERNAL_ERROR,
    NOT_IN_GAME,
    OUT_OF_BOUNDS,
    AREA_TOO_LARGE,
    MAIN_THREAD_TIMEOUT,
    UNKNOWN_BUILDING,
    UNSUPPORTED_BUILDING,
    BUILDING_LOCKED,
    UNKNOWN_ENTITY,
    STATE_UNAVAILABLE,
)
MANAGEMENT_METHODS = (
    "world.list",
    "world.select",
    "world.snapshot",
    "world.inspect_many",
    "resources.list",
    "buildings.list",
    "buildings.inspect",
    "buildings.set_priority",
    "buildings.set_storage_policy",
    "buildings.assign",
    "buildings.set_enabled",
    "buildings.set_recipe_queue",
    "buildings.set_storage_filter",
    "buildings.set_element_filter",
    "buildings.set_planting",
    "buildings.set_control",
    "research.list",
    "research.select",
    "research.cancel",
    "duplicants.list",
    "duplicants.inspect",
    "duplicants.reachability",
    "duplicants.set_work_priority",
    "duplicants.learn_skill",
    "duplicants.set_food_permission",
    "duplicants.move_to",
    "rooms.list",
    "power.list",
    "power.circuits",
    "utilities.inspect",
    "utilities.build_path",
    "cleanup.list",
    "cleanup.set",
    "cleanup.mop",
    "cleanup.inspect_mop",
    "schedules.list",
    "schedules.assign",
    "schedules.duplicate",
    "schedules.set_blocks",
    "printing.status",
    "printing.open",
    "printing.choose_duplicant",
    "printing.choose_care_package",
    "printing.reject",
    "camera.focus",
)
METHODS = (
    "bridge.hello",
    "bridge.stats",
    "game.get_summary",
    "time.pause",
    "time.resume",
    "time.set_speed",
    "world.view_area",
    "world.inspect",
    "events.subscribe",
    "orders.dig",
    "orders.cancel",
    "orders.set_priority",
    "orders.list",
    "orders.deconstruct",
    "orders.build",
    "orders.preview_many",
    "db.list_buildings",
    "db.get_building",
) + MANAGEMENT_METHODS

EVENTS = (
    "event.cycle_started",
    "event.alert",
    "event.pause_changed",
    "event.game_loaded",
    "event.game_unloaded",
    "event.orders_drained",
    "event.world_changed",
    "event.research_changed",
    "event.printing_ready",
)
ORDER_TYPES = (
    "dig",
    "build",
    "deconstruct",
)
Overlay = Literal["base", "oxygen", "temperature", "disease", "radiation"]
OrderType = Literal["dig", "build", "deconstruct"]
WaitReason = Literal["time", "orders_done", "alert", "paused", "timeout", "disconnected"]
JsonObject = dict[str, Any]


class TimeState(TypedDict):
    paused: bool
    speed: Literal[1, 2, 3]


class Point(TypedDict):
    x: int
    y: int


class Rect(TypedDict):
    x: int
    y: int
    w: int
    h: int


class HelloResult(TypedDict):
    protocol: int
    server: str
    server_version: str
    game_build: int
    in_game: bool
    capabilities: list[str]
    events: list[str]


class MethodStats(TypedDict):
    count: int
    avg_ms: float
    max_ms: float
    last_ms: float


class StatsResult(TypedDict):
    uptime_s: float
    methods: dict[str, MethodStats]


class Duplicant(TypedDict):
    """Calories use kcal; stress, breath and health use percentages in [0, 100]."""

    id: int
    name: str
    x: int
    y: int
    current_chore: str | None
    stress: float
    calories: float
    breath: float
    health: float
    flags: list[str]


class Alert(TypedDict):
    source: Literal["diagnostic", "notification"]
    count: int
    severity: Literal["info", "warning", "critical"]
    kind: str
    text: str


class AlertEventParams(Alert):
    world_id: int
    cycle: int
    time_in_cycle: float


class WorldSize(TypedDict):
    width: int
    height: int


class ActiveWorld(TypedDict):
    id: int
    x: int
    y: int
    w: int
    h: int


class Resources(TypedDict):
    """Food energy excludes duplicants' stored calories."""

    calories_kcal: float
    oxygen_breathable_pct: float


class Research(TypedDict):
    active: str | None
    progress_pct: float


class SummaryResult(TypedDict):
    colony_name: str
    cycle: int
    time_in_cycle: float
    paused: bool
    speed: Literal[1, 2, 3]
    world: WorldSize
    active_world: ActiveWorld
    printing_pod: Point | None
    duplicants: list[Duplicant]
    resources: Resources
    alerts: list[Alert]
    research: Research


class ViewAreaResult(TypedDict):
    x: int
    y: int
    w: int
    h: int
    overlay: Overlay
    rows: list[str]
    legend: dict[str, str]


class Building(TypedDict):
    id: str
    name: str


class InspectOrder(TypedDict, total=False):
    type: OrderType
    priority: int
    building: str


class InspectResult(TypedDict):
    x: int
    y: int
    explored: bool
    element: str
    state: Literal["solid", "liquid", "gas", "vacuum"]
    mass_kg: float
    temperature_c: float
    buildings: list[Building]
    duplicants: list[int]
    orders: list[InspectOrder]


class UnexploredResult(TypedDict):
    x: int
    y: int
    explored: bool


class SkippedEntry(TypedDict, total=False):
    x: int
    y: int
    reason: str
    detail: str


class BatchOrderResult(TypedDict):
    affected: int
    skipped_total: int
    reasons: dict[str, int]
    skipped: list[SkippedEntry]


class Footprint(TypedDict):
    x: int
    y: int
    w: int
    h: int


class BuildResult(TypedDict):
    placed: int
    dry_run: bool
    materials: list[str]
    footprint: NotRequired[Footprint]
    skipped_total: int
    reasons: dict[str, int]
    skipped: list[SkippedEntry]


class BuildingInfo(TypedDict):
    id: str
    name: str
    w: int
    h: int
    available: bool


class MaterialOption(TypedDict):
    id: str
    name: str
    available_kg: float


class MaterialSlot(TypedDict):
    mass_kg: float
    options: list[MaterialOption]


class BuildingDetails(BuildingInfo):
    description: str
    placement: str
    rotations: str
    is_utility: bool
    materials: list[MaterialSlot]
    power_w: dict[str, float]


class BuildingList(TypedDict):
    buildings: list[BuildingInfo]


class OrderCounts(TypedDict):
    dig: int
    build: int
    deconstruct: int


class CancelOrdersResult(TypedDict):
    cancelled: OrderCounts


class SetPriorityResult(TypedDict):
    affected: int


class OrderItem(TypedDict, total=False):
    type: OrderType
    building: str
    x: int
    y: int
    w: int
    h: int
    priority: int
    progress_pct: float
    reachable: bool
    status: list[str]


class ListOrdersResult(TypedDict):
    counts: OrderCounts
    orders: list[OrderItem]
    truncated: bool


class SubscribeResult(TypedDict):
    subscribed: list[str]


class Event(TypedDict):
    jsonrpc: str
    method: str
    params: JsonObject


class EventBatch(TypedDict):
    events: list[Event]
    dropped: int
    timed_out: bool


class WaitResult(TypedDict, total=False):
    reason: WaitReason
    elapsed_game_seconds: float
    events: list[Event]
    counts: OrderCounts
    counts_known: bool
    world_id: int | None
    message: str


class BridgeError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.data = code, message, data


class BridgeDisconnected(ConnectionError):
    """The connection ended before a response was received."""
