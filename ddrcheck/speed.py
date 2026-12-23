"""How fast signals travel on each layer and how long vias are, from the stackup."""
import math
from dataclasses import dataclass

from .board import Board, Layer
from .rules import Rules

PS_PER_MM = 3.33564                              # in vacuum


@dataclass
class Speed:
    ps_per_mm: dict[str, float]
    depth: dict[str, float]                      # middle of each copper layer below the top, mm; empty if not known
    via_ps_per_mm: float

    def between(self, a: str, b: str) -> float:
        """Length of a via from one layer to another, mm."""
        return abs(self.depth[a] - self.depth[b]) if self.depth else 0.0

    def span(self, ends: tuple[str, str]) -> list[str]:
        """The copper layers a via passes. Without a stackup, the inner ones are those that have a speed, in that order."""
        names = list(self.depth) or ["F.Cu", *(name for name in self.ps_per_mm if name not in ("F.Cu", "B.Cu")), "B.Cu"]
        if not set(ends) <= set(names):
            return list(ends)
        first, last = sorted(names.index(name) for name in ends)
        return names[first:last + 1]


def speed_of(board: Board, rules: Rules, nets: set[str]) -> Speed:
    """`nets` are the DRAM nets: their most common width on an outer layer sets how fast it is."""
    stack = board.stackup or rules.stackup
    if not stack and not rules.ps_per_mm:
        raise ValueError("the board has no stackup. Set it in KiCad (Board Setup > Physical Stackup), or give stackup or "
                         "ps_per_mm in the rules file")
    depth, below, out = {}, 0.0, {}
    for i, layer in enumerate(stack):
        if layer.copper:
            depth[layer.name] = below + layer.thickness / 2
            out[layer.name] = PS_PER_MM * math.sqrt(_er(stack, i, _width(board, layer.name, nets)))
        below += layer.thickness
    dielectrics = [layer for layer in stack if not layer.copper]
    total = sum(layer.thickness for layer in dielectrics)
    er = sum(layer.er * layer.thickness for layer in dielectrics) / total if total else 1.0
    return Speed(out | rules.ps_per_mm, depth, PS_PER_MM * math.sqrt(er))


def _width(board: Board, layer: str, nets: set[str]) -> float:
    lengths: dict[float, float] = {}
    for track in board.tracks:
        if track.layer == layer and track.net in nets:
            lengths[track.width] = lengths.get(track.width, 0) + track.length()
    return max(lengths, key=lambda width: lengths[width]) if lengths else 0.15


def _er(stack: list[Layer], i: int, width: float) -> float:
    """What the field sees: both dielectrics on an inner layer, dielectric and air on an outer one (Hammerstad)."""
    around = [_dielectric(stack, i, step) for step in (-1, 1)]
    known = [(height, er) for height, er in around if height > 0]
    if len(known) == 2:
        # the field is stronger on the side that is closer
        return sum(er / height for height, er in known) / sum(1 / height for height, _ in known)
    if not known:
        return 1.0
    height, er = known[0]
    return (er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 * height / width)


def _dielectric(stack: list[Layer], i: int, step: int) -> tuple[float, float]:
    """(thickness, er) from a copper layer to the next one."""
    height = weighted = 0.0
    i += step
    while 0 <= i < len(stack) and not stack[i].copper:
        height += stack[i].thickness
        weighted += stack[i].thickness * stack[i].er
        i += step
    return height, weighted / height if height else 1.0
