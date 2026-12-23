"""Draw the DRAM copper with the numbered findings on it."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

from .check import Result

COLOURS = ["#c0392b", "#2e86de", "#16a085", "#e67e22", "#8e44ad", "#7f8c8d", "#b7950b", "#34495e"]
LEVELS = {"error": "#d00000", "warning": "#c77700"}
MOST = 8                                                         # marks per finding, so that the map stays readable


def draw(result: Result, path: Path) -> None:
    layout = result.layout
    figure, axes = plt.subplots(figsize=(13, 9))
    pads = [*layout.balls.values(), *(pad for net in result.nets.values() for pad in net.pads)]
    axes.scatter([pad.at[0] for pad in pads], [pad.at[1] for pad in pads], s=5, color="#cccccc", zorder=1, linewidths=0)
    tracks = [track for net in result.nets.values() for track in net.tracks]
    for colour, layer in zip(COLOURS * 4, [name for name in result.speed.ps_per_mm if any(t.layer == name for t in tracks)]):
        axes.add_collection(LineCollection([t.points for t in tracks if t.layer == layer], colors=colour, linewidths=0.8,
                                           alpha=0.75, label=layer, zorder=2))
    vias = [via.at for net in result.nets.values() for via in net.vias]
    axes.scatter([x for x, _ in vias], [y for _, y in vias], s=7, color="#333333", zorder=3, linewidths=0)
    spots = [*(pad.at for net in result.nets.values() for pad in net.pads), *(p for t in tracks for p in t.points)]
    low, high = [min(p[k] for p in spots) - 1 for k in (0, 1)], [max(p[k] for p in spots) + 1 for k in (0, 1)]
    axes.set_xlim(low[0], high[0])
    axes.set_ylim(high[1], low[1])                               # KiCad's y points down
    axes.set_aspect("equal")
    for number, finding in enumerate(result.findings, 1):
        for x, y in finding.at[:MOST]:
            axes.annotate(str(number), (x, y), fontsize=8, fontweight="bold", color="white", ha="center", va="center", zorder=5,
                          bbox=dict(boxstyle="circle,pad=0.25", fc=LEVELS[finding.level], ec="white", lw=0.6))
    axes.set_title(f"{layout.interface.name}: {result.errors} error(s), {result.warnings} warning(s)")
    axes.legend(loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    axes.set_xlabel("mm")
    figure.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(figure)
