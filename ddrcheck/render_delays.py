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

PACKAGE, VIA, BAD, GOOD, GREY = "#a3a3a3", "#333333", "#d00000", "#0b7a3b", "#666666"
# all in inch
WIDTH, ROW = 16.0, 0.27                                          # of the picture at least, and of a line in the table
SIDE = 2.6                                                       # height of a side view
BARS = 5.3
CELL: dict[str, Any] = dict(va="center", fontsize=9)
NOTE: dict[str, Any] = dict(va="center", fontsize=7.5, zorder=6, bbox=dict(fc="white", ec="none", pad=0.6))


def draw_all(result: Result, folder: Path) -> None:
    """One picture for every group at every chip."""
    for (group, chip), arrivals in groupby(result.arrivals, key=lambda a: (a.group, a.chip)):
        draw(result, group, chip, list(arrivals), folder / f"delays_{file_name(group, chip)}.png")


def draw(result: Result, group: str, chip: str, arrivals: list[Arrival], path: Path) -> None:
    slots = max(len(in_columns(a.path)) for a in arrivals)
    width = max(WIDTH, sum(_columns(slots)) + BARS + 0.8)
    ways = _ways(arrivals) if result.speed.depth and slots > 1 else []
    across = max(1, min(len(ways), int(width / max(3.6, 1.2 + 0.5 * slots))))                   # side views next to each other
    side = SIDE * -(-len(ways) // across)
    rows = (len(arrivals) + 1) * ROW
    height = 0.9 + side + rows + 0.75
    figure = plt.figure(figsize=(width, height))
    colours = layer_colours(result)
    judged = [a for a in arrivals if a.skew is not None and a.limit is not None]
    good = sum(abs(a.skew or 0) <= (a.limit or 0) for a in judged)
    figure.text(0.3 / width, 1 - 0.35 / height, f"{group.capitalize()} at {chip}: from the FPGA's die to the DRAM ball", fontsize=14,
                fontweight="bold")
    figure.text(0.3 / width, 1 - 0.6 / height, f"{good} of {len(judged)} signals within their limit to {'CK' if group == 'address' else 'DQS'}. "
                "Lengths are in mm, delays in ps.",
                fontsize=10, color=GREY)
    for n, same in enumerate(ways):
        room = (width - 1.0) / across
        at = 0.9 + n % across * room, rows + 1.0 + side - SIDE * (n // across + 1)
        axes = figure.add_axes((at[0] / width, at[1] / height, (room - 1.0) / width, (SIDE - 0.5) / height))
        _side_view(axes, result, colours, same, room - 1.0)
    bottom = 0.55 / height
    table = figure.add_axes((0.3 / width, bottom, 1 - (BARS + 0.8) / width, rows / height))
    bars = figure.add_axes((1 - (BARS + 0.25) / width, bottom, BARS / width, rows / height))
    _table(table, arrivals, width - BARS - 0.8)
    _bars(bars, arrivals, colours)
    figure.savefig(path, dpi=130)
    plt.close(figure)


def _ways(arrivals: list[Arrival]) -> list[list[Arrival]]:
    """Signals that change layers in the same way, the largest group first. The track to the first via may be missing."""
    ways: dict[tuple[tuple[str, str] | None, ...], list[Arrival]] = {}
    for a in arrivals:
        ways.setdefault(tuple((step.layer, step.to) if step else None for step in in_columns(a.path)[1:]), []).append(a)
    return sorted(ways.values(), key=len, reverse=True)


def _columns(slots: int) -> list[float]:
    """Least widths: signal, ball, package, every step, total, skew."""
    return [0.85, 0.5, 0.75, *[1.42] * slots, 0.6, 0.55]


def _side_view(axes: Any, result: Result, colours: dict[str, str], same: list[Arrival], width: float) -> None:
    """Depth is to scale, the way along the board is not. The title names the first few signals."""
    named = 4 if width > 5 else 2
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
            _via(axes, x, step, depth, width, right=n < len(tracks) - 1)
    for at, name, side in ((0.0, "FPGA", "left"), (1.0, same[0].chip, "right")):
        axes.annotate(name, (at, 0), (0, 14), textcoords="offset points", ha=side, fontsize=9, fontweight="bold")
        axes.plot([at], [depth[path[0].layer if at == 0 else path[-1].to]], "s", ms=7, color="black", zorder=5)
    names = [a.port.split("_", 1)[-1] for a in same[:named]] + ["..."] * (len(same) > named)
    axes.set_title(f"{len(same)} signal{'s' * (len(same) > 1)}: {', '.join(names)}", fontsize=9, loc="left", pad=26)
    axes.set_xlim(-0.05, 1.05)
    axes.set_ylim(bottom * 1.15, -bottom * 0.12)
    axes.axis("off")


def _via(axes: Any, x: float, step: Step, depth: dict[str, float], width: float, right: bool) -> None:
    """The part that the signal goes through is solid, the unused ends are hollow."""
    top, low = sorted((depth[step.layer], depth[step.to]))
    wide = 0.06 / width
    axes.add_patch(Rectangle((x - wide / 2, top), wide, low - top, color=VIA, zorder=4))
    above, below = step.unused
    first, last = (depth[end] for end in step.ends)
    apart = "\n" if low - top > 0.3 * max(depth.values()) else ", "
    shift, side = (0.06 / width, "left") if right else (-0.06 / width, "right")
    deepest = max(depth.values())
    y = 1.08 * deepest if low == deepest and low - top < 0.2 * deepest else (top + low) / 2      # too short to write next to it
    axes.text(x + shift, y, f"{step.mm:.2f} mm{apart}{step.ps:.1f} ps", ha=side, **NOTE)
    if 0.12 < x < 0.88:                                          # room on both sides, so the two numbers stay apart
        shift, side = -shift, "right" if side == "left" else "left"
    for start, length in ((first, above), (last - below, below)):
        if length > 0:
            axes.add_patch(Rectangle((x - wide / 2, start), wide, length, fc="white", ec=BAD, lw=1.2, ls=(0, (2, 1)), zorder=4))
            axes.text(x + shift, start + length / 2, f"stub {length:.2f} mm", ha=side, color=BAD, **NOTE)


def _table(axes: Any, arrivals: list[Arrival], width: float) -> None:
    """ps of every step, with its layer and length next to it."""
    slots = max(len(in_columns(a.path)) for a in arrivals)
    columns = _columns(slots)
    edges = [0.0]
    for column in columns:
        edges.append(edges[-1] + column * width / sum(columns))
    heads = ["Signal", "Ball", "Package", *[""] * slots, "Total", "Skew"]
    _stripes(axes, len(arrivals))
    axes.set_xlim(0, width)
    for n, head in enumerate(heads):
        axes.text(edges[n] + 0.04 if n < 2 else edges[n + 1] - 0.04, 0.5, head, ha="left" if n < 2 else "right", **CELL,
                  fontweight="bold")
    for n in range(slots):
        axes.text(edges[n + 3] + 0.2, 0.5, ("Track", "Via")[n % 2], va="center", fontsize=9, fontweight="bold")
    for row, a in enumerate(arrivals, 1):
        y = row + 0.5
        axes.text(edges[0] + 0.04, y, a.port.split("_", 1)[-1], **CELL)
        axes.text(edges[1] + 0.04, y, a.ball, **CELL)
        axes.text(edges[3] - 0.04, y, f"{a.package_ps:.1f}", ha="right", **CELL)
        for n, step in enumerate(in_columns(a.path), 3):
            if step:
                way = "→".join(dict.fromkeys(name.removesuffix(".Cu") for name in (step.layer, step.to)))
                axes.text(edges[n] + 0.2, y, f"{way} {step.mm:.2f}", va="center", fontsize=8, color=GREY)
                axes.text(edges[n + 1] - 0.04, y, f"{step.ps:.1f}", ha="right", **CELL)
        axes.text(edges[-2] - 0.04, y, f"{a.ps:.1f}", ha="right", **CELL, fontweight="bold")
        if a.skew is not None and a.limit is not None:
            bad = abs(a.skew) > a.limit
            axes.text(edges[-1] - 0.04, y, f"{round(a.skew, 1) + 0.0:+.1f}", ha="right", **CELL, color=BAD if bad else "black",
                      fontweight="bold" if bad else "normal")
    axes.axis("off")


def _bars(axes: Any, arrivals: list[Arrival], colours: dict[str, str]) -> None:
    """The same steps, end to end."""
    _stripes(axes, len(arrivals))
    timed = [a.ps - a.skew for a in arrivals if a.skew is not None]
    limits = [a.limit for a in arrivals if a.limit is not None]
    longest = max([a.ps for a in arrivals] + [timed[0] + max(limits)] * bool(limits))
    for row, a in enumerate(arrivals, 1):
        parts = [(a.package_ps, PACKAGE)] + [(step.ps, colours[step.layer] if step.kind == "track" else VIA) for step in a.path]
        start = 0.0
        for ps, colour in parts:
            axes.barh(row + 0.5, ps, left=start, height=0.62, color=colour, edgecolor="white", linewidth=0.5, zorder=2)
            start += ps
    for row, a in enumerate(arrivals, 1):
        if a.skew is None or a.limit is None:
            continue
        low, high = timed[0] - a.limit, timed[0] + a.limit
        axes.add_patch(Rectangle((low, row), high - low, 1, fc=GOOD, alpha=0.3, lw=0, zorder=1))               # behind the bars
        axes.plot([low, low], [row, row + 1], [high, high], [row, row + 1], color=GOOD, lw=1, zorder=4)
        if abs(a.skew) > a.limit:                                # what is too much, or missing
            edge = high if a.skew > 0 else low
            axes.barh(row + 0.5, a.ps - edge, left=edge, height=0.62, color=BAD, zorder=5)
    if limits:
        to = "CK" if arrivals[0].group == "address" else "DQS"
        pair = f", pair ±{min(limits):g}" if min(limits) < max(limits) else ""
        axes.text(longest * 1.04, 0.5, f"allowed: {to} ±{max(limits):g} ps{pair}", ha="right", **CELL, color=GOOD, fontweight="bold")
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
