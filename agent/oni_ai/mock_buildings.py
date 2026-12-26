"""Deterministic building definitions and pending orders for the simulator."""

from dataclasses import dataclass

from .protocol import JsonObject


@dataclass(frozen=True)
class Definition:
    id: str
    name: str
    w: int
    h: int
    placement: str = "Anywhere"
    rotations: str = "Unrotatable"
    available: bool = True
    utility: bool = False
    mass: float = 100.0
    consumes: float = 0.0
    generates: float = 0.0

    @property
    def is_structure(self) -> bool:
        return not self.utility and self.id != "Backwall"


CATALOG = {
    definition.id: definition for definition in (
        Definition("Backwall", "背景墙", 1, 1),
        Definition("Headquarters", "打印舱", 3, 3, available=False, mass=0),
        Definition("Ladder", "梯子", 1, 1),
        Definition("Outhouse", "户外厕所", 2, 3, "OnFloor", "FlipH", mass=200),
        Definition("Tile", "砖块", 1, 1, "Tile"),
        Definition("Wire", "电线", 1, 1, utility=True, mass=25),
        Definition("GasConduit", "气体管道", 1, 1, utility=True),
        Definition("LiquidConduit", "液体管道", 1, 1, utility=True),
        Definition("LogicWire", "自动化线", 1, 1, utility=True),
        Definition("SolidConduit", "运输轨道", 1, 1, utility=True),
        Definition("Cot", "床铺", 2, 1, "OnFloor"),
        Definition("StorageLocker", "储物箱", 1, 2, "OnFloor"),
        Definition("ManualGenerator", "人力发电机", 2, 2, "OnFloor", generates=400),
        Definition("Battery", "电池", 1, 2, "OnFloor"),
        Definition("ResearchCenter", "研究站", 2, 2, "OnFloor", "FlipH", consumes=60),
        Definition("MicrobeMusher", "食物压制器", 2, 3, "OnFloor", consumes=240),
        Definition("GasFilter", "气体过滤器", 3, 1, "Anywhere", consumes=120),
        Definition("PlanterBox", "种植箱", 1, 1, "OnFloor"),
        Definition("BatterySmart", "智能电池", 2, 2, "OnFloor"),
        Definition("LogicTemperatureSensor", "温度传感器", 1, 1, "Anywhere"),
        Definition("GasValve", "气体调节阀", 1, 2, "Anywhere"),
        Definition("LogicSwitch", "信号开关", 1, 1, "Anywhere"),
        Definition("HydrogenGenerator", "氢气发电机", 4, 3, "OnFloor", available=False, generates=800),
        Definition("StorageTile", "储物砖", 1, 1, "Tile", "R360", available=False),
    )
}
MATERIAL_NAMES = {"SandStone": "砂岩", "Granite": "花岗岩"}
ORIENTATIONS = {
    "Unrotatable": {"Neutral"},
    "R90": {"Neutral", "R90"},
    "R360": {"Neutral", "R90", "R180", "R270"},
    "FlipH": {"Neutral", "FlipH"},
    "FlipV": {"Neutral", "FlipV"},
}


@dataclass(frozen=True)
class Structure:
    building: str
    x: int
    y: int
    w: int = 1
    h: int = 1

    def cells(self) -> set[tuple[int, int]]:
        return {(x, y) for y in range(self.y, self.y + self.h) for x in range(self.x, self.x + self.w)}

    def footprint(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


@dataclass
class BuildingOrder:
    structure: Structure
    type: str
    priority: int
    materials: tuple[str, ...] = ()
    progress_pct: float = 0.0

    def inspect(self) -> JsonObject:
        return {"type": self.type, "priority": self.priority, "building": self.structure.building}
