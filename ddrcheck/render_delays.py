"""Draw how every signal of a group gets its delay: a side view of the layers and vias, and a table with bars."""
from itertools import groupby
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from .check import Result
from .path import Step, in_columns
from .render import layer_colours
from .report import file_name
from .timing import Arrival

PACKAGE, VIA, BAD, GREY = "#a3a3a3", "#333333", "#d00000", "#666666"
WIDTH, ROW = 16.0, 0.27                                          # inch
SIDE = 2.6                                                       # inch, height of the side view
CELL: dict[str, Any] = dict(va="center", fontsize=9)
NOTE: dict[str, Any] = dict(va="center", fontsize=7.5, zorder=6, bbox=dict(fc="white", ec="none", pad=0.6))
MOST = 4                                                         # different ways that are drawn from the side


def draw_all(result: Result, folder: Path) -> None:
    """One picture for every group at every chip."""
    for (group, chip), arrivals in groupby(result.arrivals, key=lambda a: (a.group, a.chip)):
        draw(result, group, chip, list(arrivals), folder / f"delays_{file_name(group, chip)}.png")


def draw(result: Result, group: str, chip: str, arrivals: list[Arrival], path: Path) -> None:
    side = SIDE if result.speed.depth and any(step.kind == "via" for a in arrivals for step in a.path) else 0.0
    rows = (len(arrivals) + 1) * ROW
    height = 0.9 + side + rows + 0.75
    figure = plt.figure(figsize=(WIDTH, height))
    colours = layer_colours(result)
    judged = [a for a in arrivals if a.skew is not None and a.limit is not None]
    good = sum(abs(a.skew or 0) <= (a.limit or 0) for a in judged)
    figure.text(0.02, 1 - 0.35 / height, f"{group.capitalize()} at {chip}: from the FPGA's die to the DRAM ball", fontsize=14,
                fontweight="bold")
    figure.text(0.02, 1 - 0.6 / height, f"{good} of {len(judged)} signals within their limit to {'CK' if group == 'address' else 'DQS'}. "
                "Lengths are in mm, delays in ps.",
                fontsize=10, color=GREY)
    if side:
        ways: dict[tuple[tuple[str, str] | None, ...], list[Arrival]] = {}
        for a in arrivals:
            ways.setdefault(tuple((step.layer, step.to) if step else None for step in in_columns(a.path)[1:]), []).append(a)
        most = sorted(ways.values(), key=len, reverse=True)[:MOST]
        for n, same in enumerate(most):
            axes = figure.add_axes((0.055 + n * 0.94 / len(most), (rows + 1.0) / height, 0.94 / len(most) - 0.06, (side - 0.5) / height))
            _side_view(axes, result, colours, same, 4 if len(most) < 3 else 2)
    bottom = 0.55 / height
    table = figure.add_axes((0.02, bottom, 0.62, rows / height))
    bars = figure.add_axes((0.655, bottom, 0.33, rows / height))
    _table(table, arrivals)
    _bars(bars, arrivals, colours)
    figure.savefig(path, dpi=130)
    plt.close(figure)


def _side_view(axes: Any, result: Result, colours: dict[str, str], same: list[Arrival], named: int) -> None:
    """Depth is to scale, the way along the board is not. The title names the first few signals."""
    depth, path = result.speed.depth, same[0].path
    bottom = max(depth.values())
    for name, d in depth.items():
        axes.plot([-0.04, 1.04], [d, d], color="#dddddd", lw=3, solid_capstyle="butt", zorder=1)
        axes.text(-0.055, d, name, ha="right", va="center", fontsize=8, color="black" if name in {s.layer for s in path} else GREY)
    tracks = [step for step in in_columns(path)[::2]]
    shares = [0.0 if step is None else 1.0 + step.mm**0.5 for step in tracks]
    x, n = 0.0, 0
    for step in in_columns(path):
        if step is None or step.kind == "track":
            end = x + shares[n] / sum(shares)
            if step:
                axes.plot([x, end], [depth[step.layer]] * 2, color=colours[step.layer], lw=5, solid_capstyle="butt", zorder=3)
                outer = not 0.05 < depth[step.layer] / bottom < 0.7                       # where there is room for the name
                axes.annotate(step.layer, ((x + end) / 2, depth[step.layer]), (0, 5 if outer else -5), textcoords="offset points",
                              ha="center", va="bottom" if outer else "top", fontsize=8, fontweight="bold", zorder=5)
            x, n = end, n + 1
        else:
            _via(axes, x, step, depth, right=n < len(tracks) - 1)
    for at, name, side in ((0.0, "FPGA", "left"), (1.0, same[0].chip, "right")):
        axes.annotate(name, (at, 0), (0, 14), textcoords="offset points", ha=side, fontsize=9, fontweight="bold")
        axes.plot([at], [depth[path[0].layer if at == 0 else path[-1].to]], "s", ms=7, color="black", zorder=5)
    names = [a.port.split("_", 1)[-1] for a in same[:named]] + ["..."] * (len(same) > named)
    axes.set_title(f"{len(same)} signals: {', '.join(names)}", fontsize=9, loc="left", pad=26)
    axes.set_xlim(-0.05, 1.05)
    axes.set_ylim(bottom * 1.12, -bottom * 0.12)
    axes.axis("off")


def _via(axes: Any, x: float, step: Step, depth: dict[str, float], right: bool) -> None:
    """The part that the signal goes through is solid, the unused ends are hollow."""
    top, low = sorted((depth[step.layer], depth[step.to]))
    wide = 0.014
    axes.add_patch(Rectangle((x - wide / 2, top), wide, low - top, color=VIA, zorder=4))
    above, below = step.unused
    first, last = (depth[end] for end in step.ends)
    apart = "\n" if low - top > 0.3 * max(depth.values()) else ", "
    shift, side = (0.014, "left") if right else (-0.014, "right")
    axes.text(x + shift, (top + low) / 2, f"{step.mm:.2f} mm{apart}{step.ps:.1f} ps", ha=side, **NOTE)
    if 0.12 < x < 0.88:                                          # room on both sides, so the two numbers stay apart
        shift, side = -shift, "right" if side == "left" else "left"
    for start, length in ((first, above), (last - below, below)):
        if length > 0:
            axes.add_patch(Rectangle((x - wide / 2, start), wide, length, fc="white", ec=BAD, lw=1.2, ls=(0, (2, 1)), zorder=4))
            axes.text(x + shift, start + length / 2, f"stub {length:.2f} mm", ha=side, color=BAD, **NOTE)


def _table(axes: Any, arrivals: list[Arrival]) -> None:
    """ps of every step, with its layer and length next to it."""
    slots = max(len(in_columns(a.path)) for a in arrivals)
    shares = [1.0, 0.6, 0.9, *(1.65 for _ in range(slots)), 0.75, 0.7]
    edges = [0.0]
    for share in shares:
        edges.append(edges[-1] + share / sum(shares))
    heads = ["Signal", "Ball", "Package", *[""] * slots, "Total", "Skew"]
    _stripes(axes, len(arrivals))
    axes.set_xlim(0, 1)
    for n, head in enumerate(heads):
        axes.text(edges[n] + 0.004 if n < 2 else edges[n + 1] - 0.004, 0.5, head, ha="left" if n < 2 else "right", **CELL,
                  fontweight="bold")
    for n in range(slots):
        axes.text(edges[n + 3] + 0.02, 0.5, ("Track", "Via")[n % 2], va="center", fontsize=9, fontweight="bold")
    for row, a in enumerate(arrivals, 1):
        y = row + 0.5
        axes.text(edges[0] + 0.004, y, a.port.split("_", 1)[-1], **CELL)
        axes.text(edges[1] + 0.004, y, a.ball, **CELL)
        axes.text(edges[3] - 0.004, y, f"{a.package_ps:.1f}", ha="right", **CELL)
        for n, step in enumerate(in_columns(a.path), 3):
            if step:
                way = "→".join(dict.fromkeys(name.removesuffix(".Cu") for name in (step.layer, step.to)))
                axes.text(edges[n] + 0.02, y, f"{way} {step.mm:.2f}", va="center", fontsize=8, color=GREY)
                axes.text(edges[n + 1] - 0.004, y, f"{step.ps:.1f}", ha="right", **CELL)
        axes.text(edges[-2] - 0.004, y, f"{a.ps:.1f}", ha="right", **CELL, fontweight="bold")
        if a.skew is not None and a.limit is not None:
            bad = abs(a.skew) > a.limit
            axes.text(edges[-1] - 0.004, y, f"{round(a.skew, 1) + 0.0:+.1f}", ha="right", **CELL, color=BAD if bad else "black",
                      fontweight="bold" if bad else "normal")
    axes.axis("off")


def _bars(axes: Any, arrivals: list[Arrival], colours: dict[str, str]) -> None:
    """The same steps, end to end."""
    _stripes(axes, len(arrivals))
    longest = max(a.ps for a in arrivals)
    for row, a in enumerate(arrivals, 1):
        parts = [(a.package_ps, PACKAGE)] + [(step.ps, colours[step.layer] if step.kind == "track" else VIA) for step in a.path]
        start = 0.0
        for ps, colour in parts:
            axes.barh(row + 0.5, ps, left=start, height=0.62, color=colour, edgecolor="white", linewidth=0.5, zorder=2)
            start += ps
    timed = [a.ps - a.skew for a in arrivals if a.skew is not None]
    if timed:
        axes.plot([timed[0]] * 2, [1, len(arrivals) + 1], color="black", lw=1, ls="--", zorder=3)
        axes.text(timed[0], 0.5, f"{'CK' if arrivals[0].group == 'address' else 'DQS'} {timed[0]:.1f} ps", ha="right", **CELL,
                  fontweight="bold")
    layers = [name for name in colours if any(step.kind == "track" and step.layer == name for a in arrivals for step in a.path)]
    marks = [("package", PACKAGE), *((name, colours[name]) for name in layers)]
    marks += [("via", VIA)] if any(step.kind == "via" for a in arrivals for step in a.path) else []
    axes.legend([Rectangle((0, 0), 1, 1, color=colour) for _, colour in marks], [name for name, _ in marks], ncol=len(marks), fontsize=8.5,
                frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.1, handlelength=1.0, columnspacing=1.2)
    axes.set_xlim(0, longest * 1.04)
    axes.set_yticks([])
    axes.tick_params(labelsize=8)
    axes.set_xlabel("ps from the die", fontsize=8.5)
    for name in ("top", "right", "left"):
        axes.spines[name].set_visible(False)


def _stripes(axes: Any, count: int) -> None:
    axes.set_ylim(count + 1, 0)
    for row in range(1, count + 1, 2):
        axes.axhspan(row, row + 1, color="#f5f5f5", lw=0, zorder=0)
