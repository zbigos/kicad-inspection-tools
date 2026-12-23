"""Draw the DRAM copper with the numbered findings on it."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle

from .check import Result

COLOURS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
UNUSED = "#c9c9c9"                                               # layers without DRAM tracks
LEVELS = {"error": "#d00000", "warning": "#c77700"}
MOST = 8                                                         # numbers per finding. The rest get only a ring


def layer_colours(result: Result) -> dict[str, str]:
    """Every copper layer, top to bottom. Those with DRAM tracks have a colour of their own."""
    used = {track.layer for net in result.nets.values() for track in net.tracks}
    colours = iter(COLOURS * 4)
    names = list(result.speed.depth) or list(result.speed.ps_per_mm)
    return {name: next(colours) if name in used else UNUSED for name in names}


def draw(result: Result, path: Path) -> None:
    layout = result.layout
    figure, axes = plt.subplots(figsize=(13, 9))
    pads = [*layout.balls.values(), *(pad for net in result.nets.values() for pad in net.pads)]
    axes.scatter([pad.at[0] for pad in pads], [pad.at[1] for pad in pads], s=5, color="#cccccc", zorder=1, linewidths=0)
    tracks = [track for net in result.nets.values() for track in net.tracks]
    for layer, colour in layer_colours(result).items():
        lines = [track.points for track in tracks if track.layer == layer]
        axes.add_collection(LineCollection(lines, colors=colour, linewidths=1.0, zorder=2,
                                           label=layer if colour != UNUSED else f"{layer} (no DRAM tracks)"))
    vias = [via.at for net in result.nets.values() for via in net.vias]
    axes.scatter([x for x, _ in vias], [y for _, y in vias], s=7, color="#333333", zorder=3, linewidths=0, label="via")
    spots = [*(pad.at for net in result.nets.values() for pad in net.pads), *(p for t in tracks for p in t.points)]
    low, high = [min(p[k] for p in spots) - 2.5 for k in (0, 1)], [max(p[k] for p in spots) + 1.5 for k in (0, 1)]
    for ref in (layout.fpga, *layout.chips):
        at = [pad.at for pad in pads if pad.ref == ref]
        left, top = min(x for x, _ in at) - 0.8, min(y for _, y in at) - 0.8
        size = max(x for x, _ in at) + 0.8 - left, max(y for _, y in at) + 0.8 - top
        middle = (max(left, low[0]) + min(left + size[0], high[0])) / 2                  # of what is in the picture
        axes.add_patch(Rectangle((left, top), *size, fc="#f3f3f3", ec="#999999", lw=0.8, zorder=0))
        axes.annotate(ref, (middle, max(top, low[1])), (0, 4), textcoords="offset points", ha="center", fontsize=10,
                      fontweight="bold")
    axes.set_xlim(low[0], high[0])
    axes.set_ylim(high[1], low[1])                               # KiCad's y points down
    axes.set_aspect("equal")
    for number, finding in enumerate(result.findings, 1):
        axes.scatter([x for x, _ in finding.at], [y for _, y in finding.at], s=70, facecolors="none", zorder=4,
                     edgecolors=LEVELS[finding.level], linewidths=1.2)
        for x, y in finding.at[:MOST]:
            axes.annotate(str(number), (x, y), (9, 9), textcoords="offset points", fontsize=8, fontweight="bold", color="white",
                          ha="center", va="center", zorder=5,
                          bbox=dict(boxstyle="circle,pad=0.25", fc=LEVELS[finding.level], ec="white", lw=0.6))
    axes.set_title(f"{layout.interface.name}: {result.errors} error(s), {result.warnings} warning(s)")
    axes.legend(loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    axes.set_xlabel("mm")
    figure.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(figure)
