"""Deterministic protocol-v0 simulation state, independent of network transport."""

import math
import time
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from .diagnostics import DiagnosticAlerts, OPINION_SEVERITY
from .mock_management import ManagementModel
from .mock_buildings import CATALOG, MATERIAL_NAMES, ORIENTATIONS, BuildingOrder, Definition, Structure
from .text import plain_text_message, strip_tags
from .protocol import (
    AREA_TOO_LARGE,
    BUILDING_LOCKED,
    UNKNOWN_BUILDING,
    UNSUPPORTED_BUILDING,
    EVENTS,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHODS,
    MANAGEMENT_METHODS,
    METHOD_NOT_FOUND,
    NOT_IN_GAME,
    ORDER_TYPES,
    OUT_OF_BOUNDS,
    PROTOCOL,
    ActiveWorld,
    BridgeError,
    Event,
    JsonObject,
)

BASE_LEGEND = {
    "?": "未探索",
    "@": "复制人",
    "P": "打印舱",
    "B": "其他建筑",
    "=": "人造砖块",
    "H": "梯子",
    "+": "待建造",
    "x": "已标记挖掘",
    "#": "天然固体",
    "~": "液体",
    ".": "可呼吸气体",
    ",": "不可呼吸气体",
    " ": "真空",
}


def invalid(field: str) -> None:
    raise BridgeError(INVALID_PARAMS, "参数非法", {"field": field})


def integer(params: JsonObject, field: str) -> int:
    value = params.get(field)
    if type(value) is not int or not -(2**31) <= value < 2**31:
        invalid(field)
    return value


class MockGame:
    width, height = 64, 48

    def __init__(
        self, *, loaded: bool = True, supported_events: tuple[str, ...] = EVENTS,
        notifications: list[JsonObject] | None = None,
    ) -> None:
        self.loaded = loaded
        self.paused = False
        self.speed = 1
        self.elapsed = 0.0
        self.oxygen = 1.8
        self.food_calories_kcal = 16000.0
        self.supported_events = supported_events
        self.colony_name = "模拟殖民地"
        self.active_world: ActiveWorld = dict(id=0, x=0, y=0, w=self.width, h=self.height)
        self.printing_pods = [dict(x=32, y=22)]
        self.notifications: list[JsonObject] = (
            deepcopy(notifications) if notifications is not None
            else [dict(type="Bad", text="未建造厕所", ready=True)]
        )
        self._wall_seconds = 0.0
        self._oxygen_cache: tuple[tuple[int, ...], float, float] | None = None
        self.building_names = {"Headquarters": "打印舱", "Tile": "砖块", "Ladder": "梯子", "Wire": "电线", "Backwall": "背景墙"}
        self.alerts: list[JsonObject] = []
        self.diagnostic_overrides: dict[int, dict[str, JsonObject]] = {}
        self._diagnostic_alerts = DiagnosticAlerts()
        self._sample_elapsed = 0.0
        self._alert_world_id: int | None = None
        self._started_at = time.perf_counter()
        self._method_stats: dict[str, dict[str, Any]] = {}
        self._stats_generation = 0
        self.explored_cells: set[tuple[int, int]] = {
            (x, y) for x in range(23, 42) for y in range(17, 32)
        }
        self.cell_diseases: dict[tuple[int, int], tuple[str, int]] = {}
        self.cell_radiation: dict[tuple[int, int], float] = {}
        self.dug_cells: set[tuple[int, int]] = set()
        self.undiggable_cells: set[tuple[int, int]] = {(23, 17)}
        self.unreachable_cells: set[tuple[int, int]] = set()
        self.dig_orders: dict[tuple[int, int], JsonObject] = {}
        self.building_orders: dict[Structure, BuildingOrder] = {}
        self.completed_structures: set[Structure] = set()
        self.removed_structures: set[Structure] = set()
        self.material_stock: dict[int, dict[str, float]] = {0: {"SandStone": 5230.0, "Granite": 1200.0}}
        self._orders_world_id: int | None = None
        self._last_orders_count = 0
        self.listeners: list[Callable[[Event], None]] = []
        self.duplicants = [
            dict(
                id=1001 + i, name=name, x=28 + i * 3, y=22,
                current_chore=None, stress=0.0, calories=3500.0,
                breath=100.0, health=100.0, flags=["idle"],
            )
            for i, name in enumerate(("Meep", "Mi-Ma", "Ellie"))
        ]

        self.management = ManagementModel(self)
        if loaded:
            self.poll_diagnostics()

    @property
    def cycle(self) -> int:
        return int(self.elapsed // 600) + 1

    def emit(self, name: str, **params: Any) -> None:
        if name not in self.supported_events:
            return
        params = plain_text_message(params)
        if name != "event.game_unloaded":
            params = {"cycle": self.cycle, "time_in_cycle": self.elapsed % 600, **params}
        event: Event = {"jsonrpc": "2.0", "method": name, "params": params}
        for listener in tuple(self.listeners):
            listener(deepcopy(event))

    def set_loaded(self, loaded: bool) -> None:
        if self.loaded == loaded:
            return
        self.loaded = loaded
        self._diagnostic_alerts.reset()
        self._oxygen_cache = None
        self.alerts = []
        self._alert_world_id = None
        self._orders_world_id = None
        self._last_orders_count = 0
        self.management.printing_open = False
        self.management.printing_generation += 1
        self.management.reset_event_baseline()
        self._sample_elapsed = 0.0
        if loaded:
            self.poll_diagnostics()
            self.emit("event.game_loaded", colony_name=self.colony_name)
        else:
            self.emit("event.game_unloaded")

    def set_diagnostic(
        self,
        kind: str,
        opinion: str,
        message: str = "",
        *,
        name: str = "诊断",
        display_setting: str = "Always",
        world_id: int | None = None,
    ) -> None:
        """Set a deterministic already-evaluated result; sampling is explicit."""
        if opinion not in OPINION_SEVERITY:
            raise ValueError("unknown diagnostic opinion")
        target = self.active_world["id"] if world_id is None else world_id
        self.diagnostic_overrides.setdefault(target, {})[kind] = dict(
            opinion=opinion, message=message, name=name, display_setting=display_setting,
        )

    def poll_diagnostics(self) -> None:
        """Sample diagnostic results and current ready notifications together."""
        if not self.loaded:
            return
        self.management.poll_events()
        world_id = self.active_world["id"]
        if self._alert_world_id != world_id:
            self._oxygen_cache = None
        diagnostics: dict[str, JsonObject] = {}
        if world_id == 0:
            oxygen_opinion = "Bad" if self.oxygen < 0.2 else "Warning" if self.oxygen < 0.6 else "Normal"
            food_opinion = (
                "Bad" if self.food_calories_kcal < 3000
                else "Warning" if self.food_calories_kcal < 6000 else "Normal"
            )
            diagnostics = {
                "BreathabilityDiagnostic": dict(opinion=oxygen_opinion, message="氧气不足", name="可呼吸性"),
                "FoodDiagnostic": dict(opinion=food_opinion, message="食物不足", name="食物"),
            }
        diagnostics.update(self.diagnostic_overrides.get(world_id, {}))
        changes = self._diagnostic_alerts.sample(world_id, diagnostics, self.notifications)
        self.alerts = self._diagnostic_alerts.current
        self._alert_world_id = world_id
        for alert in changes:
            self.emit("event.alert", world_id=world_id, **alert)
        order_count = self.active_world_order_count()
        if self._orders_world_id == world_id:
            if self._last_orders_count > 0 and order_count == 0:
                self.emit("event.orders_drained", world_id=world_id)
        self._last_orders_count = order_count
        self._orders_world_id = world_id

    def _advance_digging(self, game_seconds: float) -> None:
        num_dupes = len(self.duplicants)
        if num_dupes <= 0 or not self.dig_orders:
            return
        remaining = game_seconds
        while remaining > 1e-12 and self.dig_orders:
            reachable = [
                order for (x, y), order in self.dig_orders.items()
                if self.is_cell_reachable(x, y)
            ]
            if not reachable:
                break
            reachable.sort(key=lambda o: (-o["priority"], o["y"], o["x"]))
            active = reachable[:num_dupes]
            dt = min(
                remaining,
                min((100.0 - o["progress_pct"]) / 50.0 for o in active),
            )
            if dt <= 0:
                dt = 0.0
            for order in active:
                order["progress_pct"] = min(100.0, order["progress_pct"] + dt * 50.0)
            remaining -= dt
            for order in active:
                if order["progress_pct"] >= 100.0 - 1e-9:
                    cx, cy = order["x"], order["y"]
                    self.dig_orders.pop((cx, cy), None)
                    self.dug_cells.add((cx, cy))
                    self.explored_cells.add((cx, cy))
                    for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                        if 0 <= nx < self.width and 0 <= ny < self.height:
                            self.explored_cells.add((nx, ny))
                    self._oxygen_cache = None

    def advance(self, seconds: float) -> None:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("seconds must be finite and nonnegative")
        if not self.loaded:
            return
        remaining = seconds
        while remaining > 0:
            # Diagnostics follow unscaled wall seconds, including while paused.
            to_cycle = (600 - self.elapsed % 600) / self.speed if not self.paused else math.inf
            step = min(remaining, 1.0 - self._sample_elapsed, to_cycle)
            previous = self.cycle
            if not self.paused:
                game_step = step * self.speed
                self.elapsed += game_step
                self.oxygen = max(0.0, self.oxygen - game_step * 0.0005)
                self.food_calories_kcal = max(
                    0.0, self.food_calories_kcal - game_step * 0.5 * len(self.duplicants)
                )
                for duplicant in self.duplicants:
                    duplicant["calories"] = max(0.0, duplicant["calories"] - game_step * 0.5)
                    duplicant["flags"] = self.duplicant_flags(duplicant)
                self._advance_digging(game_step)
                self._advance_building_orders(game_step)
                self.management.advance(game_step)
            self._wall_seconds += step
            remaining -= step
            self._sample_elapsed += step
            if self.cycle != previous:
                self.emit("event.cycle_started")
            if self._sample_elapsed >= 1.0 - 1e-9:
                self._sample_elapsed = 0.0
                self.poll_diagnostics()

    @staticmethod
    def duplicant_flags(duplicant: JsonObject) -> list[str]:
        flags = []
        if duplicant["current_chore"] in (None, "Idle"):
            flags.append("idle")
        if duplicant["breath"] < 50:
            flags.append("suffocating")
        if duplicant["calories"] < 1000:
            flags.append("starving")
        if duplicant["stress"] >= 60:
            flags.append("stressed")
        if duplicant["health"] <= 0:
            flags.append("incapacitated")
        return flags

    def duplicant_summary(self, duplicant: JsonObject) -> JsonObject:
        result = deepcopy(duplicant)
        for name in ("stress", "breath", "health"):
            result[name] = max(0.0, min(100.0, result[name]))
        result["flags"] = self.duplicant_flags(result)
        return plain_text_message(result)

    def set_unreachable(self, x: int, y: int, unreachable: bool = True) -> None:
        if unreachable:
            self.unreachable_cells.add((x, y))
        else:
            self.unreachable_cells.discard((x, y))

    def _is_non_solid_explored(self, x: int, y: int) -> bool:
        if (x, y) not in self.explored_cells or (x, y) in self.undiggable_cells:
            return False
        if (x, y) in self.dug_cells:
            return True
        if 24 <= x <= 40 and 18 <= y <= 30:
            return not (y == 21 and 28 <= x <= 36)
        return False

    def is_cell_reachable(self, x: int, y: int) -> bool:
        if (x, y) in self.unreachable_cells:
            return False
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < self.width and 0 <= ny < self.height and self._is_non_solid_explored(nx, ny):
                return True
        return False

    def _structures_at(self, x: int, y: int) -> list[Structure]:
        cell = (x, y)
        structures = []
        if y == 21 and 28 <= x <= 36 and cell not in self.dug_cells:
            structures.append(Structure("Tile", x, y))
        if x == 38 and 19 <= y <= 27 and cell not in self.dug_cells:
            structures.append(Structure("Ladder", x, y))
        for pod in self.printing_pods:
            structure = Structure("Headquarters", pod["x"], pod["y"], 3, 3)
            if cell in structure.cells():
                structures = [structure]
        if y == 24 and 25 <= x <= 30:
            structures.append(Structure("Wire", x, y))
        if x == 26 and 24 <= y <= 26:
            structures.append(Structure("Backwall", x, y))
        structures.extend(
            structure for structure in self.completed_structures if cell in structure.cells()
        )
        return sorted(
            (structure for structure in structures if structure not in self.removed_structures),
            key=lambda structure: (structure.building, structure.y, structure.x),
        )

    def _building_status(self, order: BuildingOrder) -> list[str]:
        if order.type != "build" or not order.materials:
            return []
        definition = CATALOG[order.structure.building]
        stock = self._material_stock_at(order.structure)
        material = order.materials[0]
        missing = definition.mass - stock.get(material, 0.0)
        return [f"缺少材料：{MATERIAL_NAMES[material]} {missing:g} 千克"] if missing > 0 else []

    def _material_stock_at(self, structure: Structure) -> dict[str, float]:
        world_id = self.active_world["id"] if self._in_active_world(structure.x, structure.y) else 0
        return self.material_stock.setdefault(world_id, {})

    def _advance_building_orders(self, game_seconds: float) -> None:
        if not self.duplicants:
            return
        for order in sorted(
            self.building_orders.values(),
            key=lambda item: (-item.priority, item.structure.y, item.structure.x, item.structure.building),
        ):
            if self._building_status(order):
                continue
            order.progress_pct = min(100.0, order.progress_pct + game_seconds * 10)
            if order.progress_pct < 100:
                continue
            structure = order.structure
            if order.type == "build":
                self.removed_structures.discard(structure)
                self.completed_structures.add(structure)
                if order.materials:
                    stock = self._material_stock_at(structure)
                    stock[order.materials[0]] -= CATALOG[structure.building].mass
            else:
                self.completed_structures.discard(structure)
                self.management.remove_building(structure)
                self.removed_structures.add(structure)
                if structure.building == "Tile":
                    self.dug_cells.update(structure.cells())
            del self.building_orders[structure]

    def inspect(self, x: int, y: int) -> JsonObject:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        if (x, y) not in self.explored_cells:
            return {"x": x, "y": y, "explored": False}
        element, state, mass, temp = "SandStone", "solid", 1000.0, 24.0
        if (x, y) in self.dug_cells:
            element, state, mass = "Oxygen", "gas", (self.oxygen if self.oxygen >= 0.05 else 1.0)
        elif (x, y) in self.undiggable_cells:
            element, state, mass = "Unobtanium", "solid", 20000.0
        elif 24 <= x <= 40 and 18 <= y <= 30:
            element, state, mass = "Oxygen", "gas", self.oxygen
            if y == 18 and 25 <= x <= 29 and (x, y) not in self.management.mopped_cells:
                element, state, mass = "Water", "liquid", 500.0
        structures = self._structures_at(x, y)
        if any(structure.building == "Tile" for structure in structures):
            element, state, mass = "Granite", "solid", 200.0
        buildings = [
            {"id": structure.building,
             "name": strip_tags(self.building_names.get(structure.building, CATALOG[structure.building].name))}
            for structure in structures
        ]
        orders = [
            order.inspect() for order in self.building_orders.values()
            if (x, y) in order.structure.cells()
        ]
        if (x, y) in self.dig_orders:
            orders.append({"type": "dig", "priority": self.dig_orders[(x, y)]["priority"]})
        disease_id, disease_count = self.cell_diseases.get((x, y), (None, 0))
        if disease_count <= 0:
            disease_id, disease_count = None, 0
        radiation_rads = float(self.cell_radiation.get((x, y), 0.0))
        return dict(
            x=x,
            y=y,
            explored=True,
            element=element,
            state=state,
            mass_kg=mass,
            temperature_c=temp,
            disease_id=disease_id,
            disease_count=disease_count,
            radiation_rads=radiation_rads,
            buildings=buildings,
            duplicants=[d["id"] for d in self.duplicants if (d["x"], d["y"]) == (x, y)],
            orders=orders,
        )

    def add_notification(self, notification_type: str, text: str, *, ready: bool = True) -> None:
        """Inject a current notification; pending/unready entries are not reported."""
        self.notifications.append(dict(type=notification_type, text=text, ready=ready))

    def oxygen_percentage(self) -> float:
        world = self.active_world
        key = tuple(world[field] for field in ("id", "x", "y", "w", "h"))
        if self._oxygen_cache is not None:
            cached_key, sampled_at, percentage = self._oxygen_cache
            if cached_key == key and self._wall_seconds - sampled_at < 5:
                return percentage
        open_count = 0
        breathable = 0
        for y in range(world["y"], world["y"] + world["h"]):
            for x in range(world["x"], world["x"] + world["w"]):
                cell = self.inspect(x, y)
                if not cell["explored"] or cell["state"] == "solid":
                    continue
                open_count += 1
                breathable += cell["element"] in ("Oxygen", "ContaminatedOxygen") and cell["mass_kg"] >= 0.05
        percentage = 100.0 * breathable / open_count if open_count else 0.0
        self._oxygen_cache = key, self._wall_seconds, percentage
        return percentage

    def symbol(self, cell: JsonObject, overlay: str) -> str:
        if not cell["explored"]:
            return "?"
        if overlay == "disease":
            count = cell["disease_count"]
            return "." if count <= 0 else str(min(9, max(1, math.floor(math.log10(count)) + 1)))
        if overlay == "radiation":
            rads = cell["radiation_rads"]
            return "." if rads < 1.0 else str(min(9, max(1, math.floor(rads / 50.0) + 1)))
        if overlay == "temperature":
            return (
                " " if cell["state"] == "vacuum"
                else str(min(9, max(0, math.floor((cell["temperature_c"] + 20) * 9 / 120))))
            )
        if overlay == "oxygen":
            if cell["state"] == "solid":
                return "#"
            mass = cell["mass_kg"] if cell["element"] in ("Oxygen", "ContaminatedOxygen") else 0
            return str(min(9, max(0, math.floor(mass / 0.2))))
        if cell["duplicants"]:
            return "@"
        ids = {b["id"] for b in cell["buildings"] if CATALOG[b["id"]].is_structure}
        if "Headquarters" in ids:
            return "P"
        if ids - {"Tile", "Ladder"}:
            return "B"
        if "Tile" in ids:
            return "="
        if "Ladder" in ids:
            return "H"
        order_types = {o["type"] for o in cell.get("orders", ())}
        if any(o["type"] == "build" and CATALOG[o["building"]].is_structure
               for o in cell.get("orders", ())):
            return "+"
        if "dig" in order_types:
            return "x"
        if cell["state"] == "solid":
            return "#"
        if cell["state"] == "liquid":
            return "~"
        if cell["state"] == "vacuum":
            return " "
        return "." if cell["element"] in ("Oxygen", "ContaminatedOxygen") and cell["mass_kg"] >= 0.05 else ","

    def check_method_state(self, method: str) -> None:
        if method not in METHODS:
            raise BridgeError(METHOD_NOT_FOUND, "方法不存在")
        if method not in ("bridge.hello", "bridge.stats", "events.subscribe") and not self.loaded:
            raise BridgeError(NOT_IN_GAME, "当前没有载入存档")

    def _record_stat(self, method: str, elapsed_ms: float) -> None:
        stat = self._method_stats.get(method)
        if stat is None:
            self._method_stats[method] = {
                "count": 1,
                "total_ms": elapsed_ms,
                "max_ms": elapsed_ms,
                "last_ms": elapsed_ms,
            }
        else:
            stat["count"] += 1
            stat["total_ms"] += elapsed_ms
            stat["max_ms"] = max(stat["max_ms"], elapsed_ms)
            stat["last_ms"] = elapsed_ms

    def handle(self, method: str, params: JsonObject) -> JsonObject:
        generation = self._stats_generation
        started = time.perf_counter()
        raw = self._handle(method, params)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if generation == self._stats_generation:
            self._record_stat(method, elapsed_ms)
        return plain_text_message(raw)

    def _handle(self, method: str, params: JsonObject) -> JsonObject:
        self.check_method_state(method)
        if not isinstance(params, dict):
            invalid("params")
        if method in MANAGEMENT_METHODS:
            return self.management.handle(method, params)
        if method == "bridge.hello":
            if not isinstance(params.get("client"), str):
                invalid("client")
            if type(params.get("protocol")) is not int or params["protocol"] != PROTOCOL:
                raise BridgeError(INVALID_REQUEST, "协议号不匹配")
            return dict(
                protocol=PROTOCOL,
                server="oni-ai-bridge",
                server_version="0.4.0",
                game_build=652372,
                in_game=self.loaded,
                capabilities=list(METHODS),
                events=list(self.supported_events),
            )
        if method == "bridge.stats":
            reset = params.get("reset", False)
            if type(reset) is not bool:
                invalid("reset")
            methods = {
                name: {
                    "count": entry["count"],
                    "avg_ms": entry["total_ms"] / entry["count"],
                    "max_ms": entry["max_ms"],
                    "last_ms": entry["last_ms"],
                }
                for name, entry in self._method_stats.items()
            }
            if reset:
                self._method_stats.clear()
                self._stats_generation += 1
            return {
                "uptime_s": time.perf_counter() - self._started_at,
                "methods": methods,
            }
        if method == "events.subscribe":
            events = params.get("events")
            if (
                not isinstance(events, list)
                or any(not isinstance(e, str) for e in events)
                or (events != ["*"] and any(e not in EVENTS for e in events))
            ):
                invalid("events")
            return {"subscribed": list(EVENTS) if events == ["*"] else list(dict.fromkeys(events))}
        if not self.loaded:
            raise BridgeError(NOT_IN_GAME, "当前没有载入存档")
        if method == "game.get_summary":
            world = self.active_world
            pod = next((
                pod for pod in self.printing_pods
                if world["x"] <= pod["x"] < world["x"] + world["w"]
                and world["y"] <= pod["y"] < world["y"] + world["h"]
            ), None)
            oxygen_pct = self.oxygen_percentage()
            return dict(
                colony_name=self.colony_name,
                cycle=self.cycle,
                time_in_cycle=self.elapsed % 600,
                paused=self.paused,
                speed=self.speed,
                world=dict(width=self.width, height=self.height),
                active_world=deepcopy(world),
                printing_pod=deepcopy(pod),
                duplicants=[
                    self.duplicant_summary(d) for d in self.duplicants
                ],
                resources=dict(
                    calories_kcal=self.food_calories_kcal,
                    oxygen_breathable_pct=oxygen_pct,
                ),
                alerts=deepcopy(self.alerts) if self._alert_world_id == world["id"] else [],
                research=self.management.summary_research(),
            )
        if method.startswith("time."):
            before = self.paused, self.speed
            if method == "time.set_speed":
                speed = integer(params, "speed")
                if speed not in (1, 2, 3):
                    invalid("speed")
                self.speed = speed
            else:
                self.paused = method == "time.pause"
            result = dict(paused=self.paused, speed=self.speed)
            if before != (self.paused, self.speed):
                self.emit("event.pause_changed", **result)
            return result
        if method.startswith("db."):
            return self._handle_building_db(method, params)
        if method.startswith("orders."):
            return self._handle_orders(method, params)
        x, y = integer(params, "x"), integer(params, "y")
        if method == "world.inspect":
            return self.inspect(x, y)
        w, h = integer(params, "w"), integer(params, "h")
        if w <= 0:
            invalid("w")
        if h <= 0:
            invalid("h")
        overlay = params.get("overlay", "base")
        if overlay not in ("base", "oxygen", "temperature", "disease", "radiation"):
            invalid("overlay")
        if w * h > 4096:
            raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        if x < 0 or y < 0 or x + w > self.width or y + h > self.height:
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        rows = [
            "".join(self.symbol(self.inspect(cx, cy), overlay) for cx in range(x, x + w))
            for cy in reversed(range(y, y + h))
        ]
        chars = sorted(set("".join(rows)))

        def _legend(c: str) -> str:
            if c == "?":
                return BASE_LEGEND[c]
            if overlay == "disease":
                return "无病菌" if c == "." else "病菌数量级档位 " + c
            if overlay == "radiation":
                return "无辐射" if c == "." else "辐射强度档位 " + c
            if overlay == "base" or c in "# ":
                return BASE_LEGEND[c]
            return ("可呼吸气体质量档位 " if overlay == "oxygen" else "温度档位 ") + c

        legend = {c: _legend(c) for c in chars}
        return dict(x=x, y=y, w=w, h=h, overlay=overlay, rows=rows, legend=legend)

    def _validate_area_syntax(self, params: JsonObject) -> tuple[str, Any]:
        area = params.get("area")
        if not isinstance(area, dict) or len(area) != 1:
            invalid("area")
        if "rect" in area:
            rect = area["rect"]
            if not isinstance(rect, dict):
                invalid("area")
            for k in ("x", "y", "w", "h"):
                if type(rect.get(k)) is not int or not -(2**31) <= rect[k] < 2**31:
                    invalid("area")
            if rect["w"] <= 0 or rect["h"] <= 0:
                invalid("area")
            return "rect", (rect["x"], rect["y"], rect["w"], rect["h"])
        if "cells" in area:
            raw_cells = area["cells"]
            if not isinstance(raw_cells, list) or not raw_cells:
                invalid("area")
            unique: list[tuple[int, int]] = []
            seen: set[tuple[int, int]] = set()
            for item in raw_cells:
                if (
                    not isinstance(item, (list, tuple))
                    or len(item) != 2
                    or type(item[0]) is not int
                    or type(item[1]) is not int
                    or not -(2**31) <= item[0] < 2**31
                    or not -(2**31) <= item[1] < 2**31
                ):
                    invalid("area")
                pt = (item[0], item[1])
                if pt not in seen:
                    seen.add(pt)
                    unique.append(pt)
            return "cells", unique
        invalid("area")
        raise AssertionError("unreachable")

    def _resolve_area_cells(self, parsed: tuple[str, Any]) -> list[tuple[int, int]]:
        kind, value = parsed
        if kind == "rect":
            x, y, w, h = value
            if w * h > 4096:
                raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
            if x < 0 or y < 0 or x + w > self.width or y + h > self.height:
                raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
            return [(x + dx, y + dy) for dy in range(h) for dx in range(w)]
        cells: list[tuple[int, int]] = value
        if len(cells) > 4096:
            raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        for cx, cy in cells:
            if not (0 <= cx < self.width and 0 <= cy < self.height):
                raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        return cells

    @staticmethod
    def _validate_priority(params: JsonObject, *, required: bool) -> int:
        if "priority" not in params:
            if required:
                invalid("priority")
            return 5
        p = integer(params, "priority")
        if not 1 <= p <= 9:
            invalid("priority")
        return p

    @staticmethod
    def _validate_order_types(params: JsonObject) -> set[str]:
        if "types" not in params:
            return set(ORDER_TYPES)
        types = params.get("types")
        if (
            not isinstance(types, list)
            or any(not isinstance(t, str) or t not in ORDER_TYPES for t in types)
        ):
            invalid("types")
        return set(types)

    def _in_active_world(self, x: int, y: int) -> bool:
        w = self.active_world
        return w["x"] <= x < w["x"] + w["w"] and w["y"] <= y < w["y"] + w["h"]

    def active_world_order_count(self) -> int:
        return (
            sum(1 for x, y in self.dig_orders if self._in_active_world(x, y))
            + sum(1 for structure in self.building_orders if self._in_active_world(structure.x, structure.y))
        )

    @staticmethod
    def _string(params: JsonObject, field: str, default: str | None = None) -> str:
        value = params.get(field, default)
        if not isinstance(value, str):
            invalid(field)
        return value

    @staticmethod
    def _boolean(params: JsonObject, field: str, default: bool) -> bool:
        value = params.get(field, default)
        if type(value) is not bool:
            invalid(field)
        return value

    @staticmethod
    def _find_building(id: str) -> Definition:
        if id not in CATALOG:
            raise BridgeError(UNKNOWN_BUILDING, "未知的建筑 ID", {"building": id})
        return CATALOG[id]

    def _material_options(self, definition: Definition) -> list[JsonObject]:
        if not definition.mass:
            return []
        stock = self.material_stock.get(self.active_world["id"], {})
        ids = sorted(MATERIAL_NAMES, key=lambda material: (-stock.get(material, 0.0), material))
        return [{"mass_kg": definition.mass, "options": [
            {"id": material, "name": MATERIAL_NAMES[material], "available_kg": stock.get(material, 0.0)}
            for material in ids
        ]}]

    def _handle_building_db(self, method: str, params: JsonObject) -> JsonObject:
        def info(definition: Definition) -> JsonObject:
            return {"id": definition.id, "name": definition.name, "w": definition.w,
                    "h": definition.h, "available": self.management.building_available(definition)}

        if method == "db.list_buildings":
            only_available = self._boolean(params, "only_available", True)
            query = self._string(params, "query", "").casefold()
            return {"buildings": [
                info(definition) for definition in sorted(CATALOG.values(), key=lambda item: item.id)
                if (self.management.building_available(definition) or not only_available)
                and (query in definition.id.casefold() or query in definition.name.casefold())
            ]}
        definition = self._find_building(self._string(params, "id"))
        return {
            **info(definition), "description": definition.name,
            "placement": definition.placement, "rotations": definition.rotations,
            "is_utility": definition.utility, "materials": self._material_options(definition),
            "power_w": {"consumes": definition.consumes, "generates": definition.generates},
        }

    @staticmethod
    def _skip(result: JsonObject, x: int, y: int, reason: str, detail: str | None = None) -> None:
        result["skipped_total"] += 1
        result["reasons"][reason] = result["reasons"].get(reason, 0) + 1
        if len(result["skipped"]) < 50:
            entry = {"x": x, "y": y, "reason": reason}
            if detail is not None:
                entry["detail"] = detail
            result["skipped"].append(entry)

    def _remember_pending_orders(self) -> None:
        if self._orders_world_id == self.active_world["id"]:
            self._last_orders_count = max(self._last_orders_count, self.active_world_order_count())

    def _build(self, params: JsonObject) -> JsonObject:
        id = self._string(params, "building")
        batch = "area" in params
        if batch and ("x" in params or "y" in params):
            invalid("area")
        area = self._validate_area_syntax(params) if batch else (
            "rect", (integer(params, "x"), integer(params, "y"), 1, 1)
        )
        orientation = self._string(params, "orientation", "Neutral")
        if orientation not in {"Neutral", "R90", "R180", "R270", "FlipH", "FlipV"}:
            invalid("orientation")
        materials = params.get("materials")
        if "materials" in params and (
            not isinstance(materials, list) or not all(isinstance(item, str) for item in materials)
        ):
            invalid("materials")
        priority = self._validate_priority(params, required=False)
        dry_run = self._boolean(params, "dry_run", False)
        definition = CATALOG.get(id)
        if definition is not None:
            if batch and (definition.w, definition.h) != (1, 1):
                invalid("area")
            if orientation not in ORIENTATIONS[definition.rotations]:
                invalid("orientation")
            slots = self._material_options(definition)
            if materials is not None and (
                len(materials) != len(slots) or any(
                    material not in {option["id"] for option in slot["options"]}
                    for material, slot in zip(materials, slots)
                )
            ):
                invalid("materials")
        points = self._resolve_area_cells(area)
        definition = self._find_building(id)
        w, h = definition.w, definition.h
        if orientation in ("R90", "R270"):
            w, h = h, w
        if any(x + w > self.width or y + h > self.height for x, y in points):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        if definition.utility:
            raise BridgeError(UNSUPPORTED_BUILDING, "暂不支持管线类建筑")
        if not self.management.building_available(definition):
            raise BridgeError(BUILDING_LOCKED, "建筑尚未解锁")
        if materials is None:
            materials = [slot["options"][0]["id"] for slot in self._material_options(definition)]
        result: JsonObject = dict(placed=0, dry_run=dry_run, materials=materials,
                                  skipped_total=0, reasons={}, skipped=[])
        pending = set().union(*(
            order.structure.cells() for order in self.building_orders.values()
            if order.type == "build" and CATALOG[order.structure.building].is_structure == definition.is_structure
        ))
        for x, y in points:
            structure = Structure(id, x, y, w, h)
            footprint = structure.cells()
            if not batch:
                result["footprint"] = structure.footprint()
            if not footprint <= self.explored_cells:
                self._skip(result, x, y, "unexplored")
                continue
            occupied = any(
                any(CATALOG[item.building].is_structure == definition.is_structure
                    for item in self._structures_at(cx, cy))
                for cx, cy in footprint
            )
            crosses_world = any(not self._in_active_world(cx, cy) for cx, cy in footprint)
            no_floor = definition.placement == "OnFloor" and (
                y == 0 or any(self.inspect(cx, y - 1).get("state") != "solid" for cx in range(x, x + w))
            )
            if occupied or crosses_world or no_floor or pending & footprint:
                self._skip(result, x, y, "invalid_location", "需要地基" if no_floor else "此处无法放置建筑")
                continue
            if not dry_run:
                self.building_orders[structure] = BuildingOrder(structure, "build", priority, tuple(materials))
            result["placed"] += 1
        if not dry_run and result["placed"]:
            self._remember_pending_orders()
        return result

    def _deconstruct(self, params: JsonObject) -> JsonObject:
        area = self._validate_area_syntax(params)
        include_utilities = self._boolean(params, "include_utilities", False)
        cells = self._resolve_area_cells(area)
        result: JsonObject = dict(affected=0, skipped_total=0, reasons={}, skipped=[])
        marked: set[Structure] = set()
        for x, y in cells:
            if (x, y) not in self.explored_cells:
                self._skip(result, x, y, "unexplored")
                continue
            structures = [
                structure for structure in self._structures_at(x, y)
                if include_utilities or CATALOG[structure.building].is_structure
            ]
            new = {
                structure for structure in structures
                if structure.building != "Headquarters" and structure not in self.building_orders
            }
            if new:
                for structure in new:
                    self.building_orders[structure] = BuildingOrder(structure, "deconstruct", 5)
            elif not marked.intersection(structures):
                if any(structure in self.building_orders for structure in structures):
                    reason = "already_marked"
                else:
                    reason = "not_deconstructable" if structures else "no_building"
                self._skip(result, x, y, reason)
            marked.update(new)
        result["affected"] = len(marked)
        if marked:
            self._remember_pending_orders()
        return result

    def _preview_many(self, params: JsonObject) -> JsonObject:
        id = params.get("building")
        if not isinstance(id, str):
            invalid("building")
        raw_points = params.get("points")
        if not isinstance(raw_points, list) or not raw_points:
            invalid("points")
        points: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for entry in raw_points:
            if (not isinstance(entry, list) or len(entry) != 2
                    or any(type(v) is not int or not -(2**31) <= v < 2**31 for v in entry)):
                invalid("points")
            pt = (entry[0], entry[1])
            if pt not in seen:
                seen.add(pt)
                points.append(pt)
        orientation = params.get("orientation", "Neutral")
        if not isinstance(orientation, str) or orientation not in ("Neutral", "R90", "R180", "R270", "FlipH", "FlipV"):
            invalid("orientation")
        materials = params.get("materials")
        if materials is not None and (not isinstance(materials, list) or any(not isinstance(m, str) for m in materials)):
            invalid("materials")
        definition = CATALOG.get(id)
        if definition is not None:
            if orientation not in ORIENTATIONS[definition.rotations]:
                invalid("orientation")
            slots = self._material_options(definition)
            if materials is not None and (
                len(materials) != len(slots) or any(
                    material not in {option["id"] for option in slot["options"]}
                    for material, slot in zip(materials, slots)
                )
            ):
                invalid("materials")
        if len(points) > 64:
            raise BridgeError(AREA_TOO_LARGE, "请求的区域过大")
        if any(x < 0 or y < 0 or x >= self.width or y >= self.height for x, y in points):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        definition = self._find_building(id)
        w, h = definition.w, definition.h
        if orientation in ("R90", "R270"):
            w, h = h, w
        if any(x + w > self.width or y + h > self.height for x, y in points):
            raise BridgeError(OUT_OF_BOUNDS, "坐标或区域越界")
        if definition.utility:
            raise BridgeError(UNSUPPORTED_BUILDING, "暂不支持管线类建筑")
        if not self.management.building_available(definition):
            raise BridgeError(BUILDING_LOCKED, "建筑尚未解锁")
        selected = materials if materials is not None else [slot["options"][0]["id"] for slot in self._material_options(definition)]
        pending = set().union(*(
            order.structure.cells() for order in self.building_orders.values()
            if order.type == "build" and CATALOG[order.structure.building].is_structure == definition.is_structure
        ))
        results: list[JsonObject] = []
        for x, y in points:
            structure = Structure(id, x, y, w, h)
            footprint = structure.cells()
            row: JsonObject = {"x": x, "y": y, "footprint": structure.footprint()}
            if not footprint <= self.explored_cells:
                row.update(placed=0, reason="unexplored")
                results.append(row)
                continue
            occupied = any(
                any(CATALOG[item.building].is_structure == definition.is_structure
                    for item in self._structures_at(cx, cy))
                for cx, cy in footprint
            )
            crosses_world = any(not self._in_active_world(cx, cy) for cx, cy in footprint)
            no_floor = definition.placement == "OnFloor" and (
                y == 0 or any(self.inspect(cx, y - 1).get("state") != "solid" for cx in range(x, x + w))
            )
            if occupied or crosses_world or no_floor or pending & footprint:
                row.update(placed=0, reason="invalid_location", detail="需要地基" if no_floor else "此处无法放置建筑")
            else:
                row["placed"] = 1
            results.append(row)
        return {"building": id, "orientation": orientation, "materials": selected, "results": results}

    def _handle_orders(self, method: str, params: JsonObject) -> JsonObject:
        if method == "orders.build":
            return self._build(params)
        if method == "orders.preview_many":
            return self._preview_many(params)
        if method == "orders.deconstruct":
            return self._deconstruct(params)
        if method == "orders.dig":
            parsed_area = self._validate_area_syntax(params)
            priority = self._validate_priority(params, required=False)
            cells = self._resolve_area_cells(parsed_area)
            affected = 0
            skipped_total = 0
            reasons: dict[str, int] = {}
            skipped: list[JsonObject] = []
            for x, y in cells:
                reason: str | None = None
                if (x, y) not in self.explored_cells:
                    reason = "unexplored"
                elif (x, y) in self.dig_orders:
                    reason = "already_marked"
                else:
                    cell = self.inspect(x, y)
                    building_ids = {b["id"] for b in cell["buildings"]}
                    if "Tile" in building_ids:
                        reason = "is_building"
                    elif cell["state"] != "solid" or (x, y) in self.undiggable_cells:
                        reason = "not_diggable"
                if reason is not None:
                    skipped_total += 1
                    reasons[reason] = reasons.get(reason, 0) + 1
                    if len(skipped) < 50:
                        skipped.append({"x": x, "y": y, "reason": reason})
                else:
                    self.dig_orders[(x, y)] = {
                        "x": x,
                        "y": y,
                        "priority": priority,
                        "progress_pct": 0.0,
                        "status": None,
                    }
                    affected += 1
            if affected > 0 and self._orders_world_id == self.active_world["id"]:
                self._last_orders_count = max(self._last_orders_count, self.active_world_order_count())
            return {
                "affected": affected,
                "skipped_total": skipped_total,
                "reasons": reasons,
                "skipped": skipped,
            }
        if method == "orders.cancel":
            parsed_area = self._validate_area_syntax(params)
            types = self._validate_order_types(params)
            cells = self._resolve_area_cells(parsed_area)
            cancelled_dig = 0
            if "dig" in types:
                for x, y in cells:
                    if self.dig_orders.pop((x, y), None) is not None:
                        cancelled_dig += 1
            cancelled = {"dig": cancelled_dig, "build": 0, "deconstruct": 0}
            target = set(cells)
            for structure, order in list(self.building_orders.items()):
                if order.type in types and target.intersection(structure.cells()):
                    del self.building_orders[structure]
                    cancelled[order.type] += 1
            return {"cancelled": cancelled}
        if method == "orders.set_priority":
            parsed_area = self._validate_area_syntax(params)
            priority = self._validate_priority(params, required=True)
            cells = self._resolve_area_cells(parsed_area)
            affected = 0
            for x, y in cells:
                if (x, y) in self.dig_orders:
                    self.dig_orders[(x, y)]["priority"] = priority
                    affected += 1
            target = set(cells)
            for structure, order in self.building_orders.items():
                if target.intersection(structure.cells()):
                    order.priority = priority
                    affected += 1
            return {"affected": affected}
        if method == "orders.list":
            types = self._validate_order_types(params)
            limit = 200 if "limit" not in params else integer(params, "limit")
            if not 1 <= limit <= 1000:
                invalid("limit")
            world_digs = [
                order for (x, y), order in self.dig_orders.items() if self._in_active_world(x, y)
            ]
            counts = {"dig": len(world_digs), "build": 0, "deconstruct": 0}
            items: list[JsonObject] = []
            if "dig" in types:
                for order in world_digs:
                    ox, oy = order["x"], order["y"]
                    reachable = self.is_cell_reachable(ox, oy)
                    status = (
                        list(order["status"])
                        if order["status"] is not None
                        else ([] if reachable else ["够不着"])
                    )
                    items.append({
                        "type": "dig",
                        "x": ox,
                        "y": oy,
                        "priority": order["priority"],
                        "progress_pct": float(order["progress_pct"]),
                        "reachable": reachable,
                        "status": status,
                    })
            for structure, order in self.building_orders.items():
                if self._in_active_world(structure.x, structure.y):
                    counts[order.type] += 1
                    if order.type in types:
                        items.append({
                            **order.inspect(), **structure.footprint(),
                            "progress_pct": order.progress_pct, "status": self._building_status(order),
                        })
            type_rank = {"build": 0, "deconstruct": 1, "dig": 2}
            items.sort(key=lambda o: (-o["priority"], type_rank[o["type"]], o["y"], o["x"]))
            truncated = len(items) > limit
            return {
                "counts": counts,
                "orders": items[:limit],
                "truncated": truncated,
            }
        raise BridgeError(METHOD_NOT_FOUND, "方法不存在")
