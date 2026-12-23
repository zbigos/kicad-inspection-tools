"""Read the copper of a KiCad board (v6 or newer). Coordinates are KiCad's: mm, y pointing down."""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .sexpr import Node, child, children, numbers, parse, values

Point = tuple[float, float]


@dataclass
class Track:
    net: str
    layer: str
    width: float
    points: list[Point]              # two for a segment, more for an arc

    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))


@dataclass
class Via:
    net: str
    at: Point
    size: float
    ends: tuple[str, str] = ("F.Cu", "B.Cu")     # the outermost copper layers it reaches


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    function: str                    # the symbol's pin name, such as DQ3
    at: Point
    size: Point
    angle: float
    shape: str
    layers: frozenset[str]           # copper layers; *.Cu stays as it is

    def on(self, layer: str) -> bool:
        return layer in self.layers or "*.Cu" in self.layers or ("F&B.Cu" in self.layers and layer in ("F.Cu", "B.Cu"))

    def holds(self, point: Point) -> bool:
        """Whether a point is on the pad. Shapes other than circles count as their rectangle."""
        dx, dy = point[0] - self.at[0], point[1] - self.at[1]
        if self.shape == "circle":
            return math.hypot(dx, dy) <= self.size[0] / 2 + 1e-6
        c, s = math.cos(math.radians(self.angle)), math.sin(math.radians(self.angle))
        return abs(dx * c - dy * s) <= self.size[0] / 2 + 1e-6 and abs(dx * s + dy * c) <= self.size[1] / 2 + 1e-6


@dataclass
class Layer:
    """One copper or dielectric layer of the stackup."""
    name: str
    copper: bool
    thickness: float                 # mm
    er: float = 1.0


@dataclass
class Board:
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    pads: list[Pad] = field(default_factory=list)
    zone_nets: set[str] = field(default_factory=set)
    stackup: list[Layer] = field(default_factory=list)        # top to bottom; empty if the board has none

    def parts(self) -> dict[str, list[Pad]]:
        out: dict[str, list[Pad]] = {}
        for pad in self.pads:
            out.setdefault(pad.ref, []).append(pad)
        return out


def load(path: str | Path) -> Board:
    root = parse(Path(path).read_text(encoding="utf-8"))
    if root[0] != "kicad_pcb":
        raise ValueError(f"{path} is not a KiCad board")
    names = {str(net[1]): str(net[2]) for net in children(root, "net") if len(net) > 2}
    board = Board(stackup=_stackup(root))
    for node in children(root, "segment"):
        board.tracks.append(_track(node, names, [_point(node, "start"), _point(node, "end")]))
    for node in children(root, "arc"):
        points = arc_points(_point(node, "start"), _point(node, "mid"), _point(node, "end"))
        board.tracks.append(_track(node, names, points))
    for node in children(root, "via"):
        layers = values(node, "layers")
        ends = (layers[0], layers[-1]) if len(layers) > 1 else ("F.Cu", "B.Cu")
        board.vias.append(Via(_net(node, names), _point(node, "at"), numbers(node, "size")[0], ends))
    board.zone_nets = {net for node in children(root, "zone") if (net := _net(node, names))}
    for node in children(root, "footprint"):
        _add_footprint(board, node, names)
    return board


def _point(node: Node, name: str) -> Point:
    x, y = numbers(node, name)[:2]
    return x, y


def _net(node: Node, names: dict[str, str]) -> str:
    """The net name: (net 5 "DQ0") on pads, (net 5) on tracks, or just (net "DQ0") from KiCad 10 on."""
    found = values(node, "net")
    if not found:
        return ""
    return found[1] if len(found) > 1 else names.get(found[0], found[0])


def _track(node: Node, names: dict[str, str], points: list[Point]) -> Track:
    return Track(_net(node, names), values(node, "layer")[0], numbers(node, "width")[0], points)


def _add_footprint(board: Board, node: Node, names: dict[str, str]) -> None:
    x, y, *rest = numbers(node, "at")
    angle = rest[0] if rest else 0.0
    texts = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
    texts |= {str(t[1]).capitalize(): str(t[2]) for t in children(node, "fp_text") if len(t) > 2 and str(t[1]) != "user"}
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for pad in children(node, "pad"):
        copper = frozenset(layer for layer in values(pad, "layers") if layer.endswith(".Cu"))
        if not copper:
            continue                                   # paste or mask only
        px, py, *pad_angle = numbers(pad, "at")
        width, height = numbers(pad, "size")[:2]
        number, function = str(pad[1]), (values(pad, "pinfunction") or [""])[0]
        # KiCad 10 writes DQ3_C8 for pin DQ3 on ball C8, older versions just DQ3
        board.pads.append(Pad(texts.get("Reference", "?"), number, _net(pad, names), function.removesuffix(f"_{number}"),
                              (x + px * c + py * s, y - px * s + py * c), (width, height),
                              pad_angle[0] if pad_angle else 0.0, str(pad[3]), copper))


def _stackup(root: Node) -> list[Layer]:
    """Copper and dielectric layers from Board Setup > Physical Stackup; mask, paste and silkscreen are left out."""
    setup = child(root, "setup")
    stackup = child(setup, "stackup") if setup else None
    out = []
    for node in children(stackup, "layer") if stackup else []:
        name, kind = str(node[1]), values(node, "type")[0].lower()
        if kind == "copper":
            out.append(Layer(name, True, numbers(node, "thickness")[0]))
        elif re.search(r"core|prepreg|dielectric", kind):
            out.append(Layer(name, False, numbers(node, "thickness")[0], (numbers(node, "epsilon_r") or [4.5])[0]))
    return out


def arc_points(start: Point, mid: Point, end: Point, step: float = 0.02) -> list[Point]:
    """Points along the arc through three points, at most `step` mm apart."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, end]
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ox = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    oy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    radius = math.hypot(ax - ox, ay - oy)
    first, middle, last = (math.atan2(y - oy, x - ox) for x, y in (start, mid, end))
    turn = (last - first) % (2 * math.pi)
    if (middle - first) % (2 * math.pi) > turn:         # the middle point lies the other way round
        turn -= 2 * math.pi
    n = max(2, math.ceil(abs(turn) * radius / step))
    inner = [(ox + radius * math.cos(first + turn * k / n), oy + radius * math.sin(first + turn * k / n)) for k in range(1, n)]
    return [start, *inner, end]
