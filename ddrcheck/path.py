"""The way of a signal, step by step: track, via, track, ... Every step has its share of the delay."""
from dataclasses import dataclass
from typing import Any

from .copper import Net, Route

NOTHING = 0.01                                   # mm


@dataclass
class Step:
    kind: str                                    # track or via
    layer: str
    to: str                                      # the same layer for a track, the other end for a via
    mm: float
    ps: float
    ends: tuple[str, str] = ("", "")             # of a via: the layers it was drilled between
    unused: tuple[float, float] = (0.0, 0.0)     # of a via: mm above and below what is connected. No part of the delay

    @property
    def stub_mm(self) -> float:
        return max(self.unused)

    def as_dict(self) -> dict[str, Any]:
        """For check.json."""
        same = dict(kind=self.kind, layer=self.layer, mm=round(self.mm, 4), ps=round(self.ps, 3))
        return same | (dict(to=self.to, stub_mm=round(self.stub_mm, 4)) if self.kind == "via" else {})


def steps(net: Net, route: Route) -> list[Step]:
    """From the FPGA ball to the DRAM ball. Together they take exactly as long as the route."""
    out: list[Step] = []
    inside: int | None = None                    # the via of the last step
    for edge, start, end in zip(route.edges, route.nodes, route.nodes[1:]):
        last = out[-1] if out else None
        if edge.kind == "via":
            if last and inside == start[1]:
                last.to, last.mm, last.ps = end[2], last.mm + edge.mm, last.ps + edge.ps
            else:
                inside = start[1]
                out.append(Step("via", start[2], end[2], edge.mm, edge.ps, net.vias[start[1]].ends, net.stubs(start[1])))
        elif edge.mm:
            inside = None
            if last and last.kind == "track" and last.layer == edge.layer:
                last.mm, last.ps = last.mm + edge.mm, last.ps + edge.ps
            else:
                out.append(Step("track", edge.layer, edge.layer, edge.mm, edge.ps))
    return out


def in_columns(path: list[Step]) -> list[Step | None]:
    """The steps as track, via, track, ..., with None where a via is right at a ball or at the next via.

    A via that is off the middle of its ball by less than NOTHING counts as right at it."""
    out: list[Step | None] = []
    for step in path:
        if step.kind == "track" and step.mm < NOTHING and len(path) > 1:
            continue
        if (step.kind == "via") != (len(out) % 2 == 1):
            out.append(None)
        out.append(step)
    return out
