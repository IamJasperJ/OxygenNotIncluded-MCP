"""Shared global-cell geometry for client workflows."""

from collections.abc import Iterator
from dataclasses import dataclass

from .protocol import JsonObject


@dataclass(frozen=True)
class Rectangle:
    x: int
    y: int
    w: int
    h: int

    @classmethod
    def parse(cls, value: JsonObject) -> "Rectangle":
        keys = ("x", "y", "w", "h")
        if not isinstance(value, dict) or any(type(value.get(key)) is not int for key in keys):
            raise ValueError("rect 的 x、y、w、h 必须为整数")
        rect = cls(*(value[key] for key in keys))
        if rect.w <= 0 or rect.h <= 0:
            raise ValueError("rect 的宽高必须为正整数")
        return rect

    @property
    def size(self) -> int:
        return self.w * self.h

    def as_dict(self) -> JsonObject:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    def contains(self, x: int, y: int) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def contains_rect(self, other: "Rectangle") -> bool:
        return self.contains(other.x, other.y) and self.contains(other.x + other.w - 1, other.y + other.h - 1)

    def cells(self) -> Iterator[tuple[int, int]]:
        for y in range(self.y, self.y + self.h):
            for x in range(self.x, self.x + self.w):
                yield x, y

    def tiles(self, limit: int = 4096) -> Iterator["Rectangle"]:
        width = min(self.w, limit)
        height = max(1, limit // width)
        for y in range(self.y, self.y + self.h, height):
            for x in range(self.x, self.x + self.w, width):
                yield Rectangle(x, y, min(width, self.x + self.w - x), min(height, self.y + self.h - y))


def area_cells(area: JsonObject, *, limit: int = 64) -> list[tuple[int, int]]:
    if not isinstance(area, dict) or len(area) != 1:
        raise ValueError("area 必须且只能包含 rect 或 cells")
    if "rect" in area:
        rect = Rectangle.parse(area["rect"])
        if rect.size > limit:
            raise ValueError(f"一次最多处理 {limit} 个格子")
        return list(rect.cells())
    raw = area.get("cells")
    if not isinstance(raw, list) or not raw:
        raise ValueError("cells 必须是非空坐标数组")
    seen: set[tuple[int, int]] = set()
    cells: list[tuple[int, int]] = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or any(type(value) is not int for value in pair):
            raise ValueError("cells 中每项必须为两个整数")
        cell = (pair[0], pair[1])
        if cell not in seen:
            seen.add(cell)
            cells.append(cell)
        if len(cells) > limit:
            raise ValueError(f"一次最多处理 {limit} 个格子")
    return cells


def world_rect(summary: JsonObject) -> Rectangle:
    return Rectangle(0, 0, summary["world"]["width"], summary["world"]["height"])


def check_bounds(cells: list[tuple[int, int]], summary: JsonObject) -> None:
    world = world_rect(summary)
    if any(not world.contains(x, y) for x, y in cells):
        raise ValueError("区域超出全局 world 的范围")
