"""The copper of one net as a graph, to find what is connected and the shortest way between two pads."""
import heapq
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .board import Board, Pad, Point, Track, Via
from .speed import Speed

Node = tuple[Any, ...]                # ("pad", i), ("via", i, layer) or ("track", i, how far along)
SAME = 1e-3                          # mm; closer than this is the same point


@dataclass
class Edge:
    a: Node
    b: Node
    mm: float
    ps: float
    kind: str                        # track, via, or join: between the middles of two things that overlap
    layer: str = ""


@dataclass
class Route:
    """The way from one pad to another."""
    nodes: list[Node]
    edges: list[Edge]

    @property
    def ps(self) -> float:
        return sum(edge.ps for edge in self.edges)

    @property
    def mm(self) -> float:
        return sum(edge.mm for edge in self.edges if edge.kind != "via")

    @property
    def lengths(self) -> dict[str, float]:
        """{layer: mm}, with what lies inside pads and vias."""
        out: dict[str, float] = {}
        for edge in self.edges:
            if edge.kind != "via" and edge.mm:
                out[edge.layer] = out.get(edge.layer, 0) + edge.mm
        return out

    @property
    def layers(self) -> list[str]:
        """In the order they are used, ignoring what is shorter than a millimetre."""
        return [layer for layer, mm in self.lengths.items() if mm >= 1] or list(self.lengths)

    @property
    def vias(self) -> int:
        """Layer changes."""
        return len({edge.a[1] for edge in self.edges if edge.kind == "via"})


@dataclass
class Net:
    tracks: list[Track]
    vias: list[Via]
    pads: list[Pad]
    speed: Speed
    edges: dict[Node, list[Edge]] = field(default_factory=lambda: defaultdict(list))
    place: dict[Node, Point] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._add_pads_and_vias()
        touches = [self._touching(i) for i in range(len(self.tracks))]
        stops = [self._add_track(i, [along for along, _ in touching]) for i, touching in enumerate(touches)]
        ends: dict[Node, Node] = {("end", i, end): stops[i][along] for i, track in enumerate(self.tracks)
                for end, along in ((0, 0.0), (1, track.length()))}
        for i, touching in enumerate(touches):
            for along, thing in touching:
                self._join(stops[i][along], ends.get(thing, thing), self.tracks[i].layer)

    def _add_pads_and_vias(self) -> None:
        for i, pad in enumerate(self.pads):
            self.place["pad", i] = pad.at
        for i, via in enumerate(self.vias):
            span = self.speed.span(via.ends)
            for layer in span:
                self.place["via", i, layer] = via.at
                for p, pad in enumerate(self.pads):
                    if pad.on(layer) and pad.holds(via.at):
                        self._join(("via", i, layer), ("pad", p), layer)
            for a, b in zip(span, span[1:]):
                mm = self.speed.between(a, b)
                self._link(Edge(("via", i, a), ("via", i, b), mm, mm * self.speed.via_ps_per_mm, "via"))

    def _touching(self, i: int) -> list[tuple[float, Node]]:
        """[(how far along the track, what touches it there)]: vias, pads, and the ends of other tracks."""
        track = self.tracks[i]
        points: list[tuple[Point, Node]] = [(via.at, ("via", v, track.layer)) for v, via in enumerate(self.vias)
                                            if track.layer in self.speed.span(via.ends)]
        points += [(point, ("end", j, end)) for j, other in enumerate(self.tracks) if j != i and other.layer == track.layer
                   for end, point in enumerate((other.points[0], other.points[-1]))]
        pads = [(pad, ("pad", p)) for p, pad in enumerate(self.pads) if pad.on(track.layer)]
        points += [(pad.at, node) for pad, node in pads]
        out = []
        (left, low), (right, high) = [[f(p[k] for p in track.points) for k in (0, 1)] for f in (min, max)]
        reach = track.width / 2 + SAME
        points = [(p, thing) for p, thing in points                      # most are far away, which is quick to tell
                  if left - reach <= p[0] <= right + reach and low - reach <= p[1] <= high + reach]
        for point, thing in points:
            distance, along = nearest(track.points, point)
            if distance <= reach:
                out.append((along, thing))
        reached = {thing for _, thing in out}
        for along, end in ((0.0, track.points[0]), (track.length(), track.points[-1])):      # ends off the pad's middle
            out += [(along, node) for pad, node in pads if node not in reached and pad.holds(end)]
        return out

    def _add_track(self, i: int, touched: list[float]) -> dict[float, Node]:
        """Nodes at both ends and wherever something touches, with edges in between. Returns {how far along: node}."""
        track, out = self.tracks[i], {}
        last: tuple[float, Node] | None = None
        for along in sorted({0.0, track.length(), *touched}):
            if last is None or along - last[0] > SAME:
                node = ("track", i, along)
                self.place[node] = _at(track.points, along)
                if last is not None:
                    mm = along - last[0]
                    self._link(Edge(last[1], node, mm, mm * self._ps(track.layer), "track", track.layer))
                last = along, node
            out[along] = last[1]
        return out

    def _link(self, edge: Edge) -> None:
        self.edges[edge.a].append(edge)
        self.edges[edge.b].append(edge)

    def _join(self, a: Node, b: Node, layer: str) -> None:
        mm = math.dist(self.place[a], self.place[b])
        self._link(Edge(a, b, mm, mm * self._ps(layer), "join", layer))

    def _ps(self, layer: str) -> float:
        if layer not in self.speed.ps_per_mm:
            raise ValueError(f"no signal speed for {layer}: it is neither in the stackup nor in ps_per_mm")
        return self.speed.ps_per_mm[layer]

    def used(self, via: int) -> list[str]:
        """The layers on which something is connected to a via, top to bottom."""
        return [layer for layer in self.speed.span(self.vias[via].ends)
                if any(edge.kind != "via" for edge in self.edges["via", via, layer])]

    def stubs(self, via: int) -> tuple[float, float]:
        """How much of a via is unused above and below what is connected to it, mm."""
        used, (top, bottom) = self.used(via), self.vias[via].ends
        return (self.speed.between(top, used[0]), self.speed.between(used[-1], bottom)) if used else (0.0, 0.0)

    def pieces(self) -> list[set[Node]]:
        """The nodes of each connected piece of copper, pads included."""
        left, out = set(self.place), []
        while left:
            piece, todo = set(), [left.pop()]
            while todo:
                node = todo.pop()
                piece.add(node)
                todo += [other for edge in self.edges[node] for other in (edge.a, edge.b) if other not in piece]
            left -= piece
            out.append(piece)
        return out

    def routes(self, start: Pad) -> dict[int, Route]:
        """The shortest route from a pad to every other pad that can be reached, by its number in `pads`."""
        source = ("pad", self.pads.index(start))
        best: dict[Node, float] = {source: 0.0}
        back: dict[Node, Edge] = {}
        queue: list[tuple[float, int, Node]] = [(0.0, 0, source)]
        count = 0
        while queue:
            ps, _, node = heapq.heappop(queue)
            if ps > best[node]:
                continue
            for edge in self.edges[node]:
                other = edge.b if edge.a == node else edge.a
                if ps + edge.ps < best.get(other, math.inf):
                    best[other], back[other] = ps + edge.ps, edge
                    count += 1
                    heapq.heappush(queue, (best[other], count, other))
        return {i: _trace(back, ("pad", i)) for i in range(len(self.pads)) if ("pad", i) in back}


def _trace(back: dict[Node, Edge], node: Node) -> Route:
    nodes, edges = [node], []
    while node in back:
        edge = back[node]
        node = edge.a if edge.b == node else edge.b
        nodes.append(node)
        edges.append(edge)
    return Route(nodes[::-1], edges[::-1])


def _at(points: list[Point], along: float) -> Point:
    """The point this far along a line."""
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        if along <= length:
            t = along / length if length else 0.0
            return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
        along -= length
    return points[-1]


def nearest(points: list[Point], p: Point) -> tuple[float, float]:
    """(distance, how far along) of the point of a line that is nearest to p."""
    best, walked = (math.inf, 0.0), 0.0
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        t = 0.0 if length == 0 else ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / length**2
        t = min(1.0, max(0.0, t))
        foot = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
        if (distance := math.dist(foot, p)) < best[0] - 1e-9:
            best = distance, walked + t * length
        walked += length
    return best


def net_of(board: Board, name: str, speed: Speed) -> Net:
    return Net([t for t in board.tracks if t.net == name and t.length() > SAME], [v for v in board.vias if v.net == name],
               [p for p in board.pads if p.net == name], speed)
