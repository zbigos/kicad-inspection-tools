"""Files written for a checked board: the skew table, a report, and JSON for other tools."""
import csv
import hashlib
import json
import re
from itertools import groupby
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .check import Result
from .path import Step, in_columns
from .timing import Arrival


def summary(result: Result) -> dict[str, Any]:
    return dict(interface=result.layout.interface.name, ok=not result.errors, errors=result.errors, warnings=result.warnings,
                fpga=result.layout.fpga, chips=list(result.layout.chips), findings=[f.as_dict() for f in result.findings])


def text(result: Result) -> str:
    """For people: every finding, then the totals."""
    lines = [f"{f.level:7} {f.rule}: {f.message}" for f in result.findings]
    verdict = "OK" if not result.errors else "NOT OK"
    lines.append(f"{result.layout.interface.name}: {verdict}, {result.errors} error(s), {result.warnings} warning(s)")
    return "\n".join(lines)


def write_json(result: Result, board: Path, path: Path) -> None:
    """Everything another tool needs without reading the board again. docs/output.md describes it."""
    layout, interface = result.layout, result.layout.interface
    kind = "ddr4" if interface.ddr4 else "ddr3"
    signals = [dict(port=a.port, net=a.net, ball=a.ball, chip=a.chip, group=a.group, package_ps=round(a.package_ps, 3),
                    board_ps=round(a.route.ps, 3), skew_ps=None if a.skew is None else round(a.skew, 3), limit_ps=a.limit,
                    length_mm={layer: round(mm, 4) for layer, mm in a.route.lengths.items()}, vias=a.route.vias,
                    path=[step.as_dict() for step in a.path])
               for a in result.arrivals]
    copper = [dict(net=t.net, layer=t.layer, width=t.width, points=[[round(x, 4), round(y, 4)] for x, y in t.points])
              for net in result.nets.values() for t in net.tracks]
    vias = [dict(net=v.net, at=v.at, size=v.size, ends=v.ends) for net in result.nets.values() for v in net.vias]
    pads = [dict(net=p.net, ref=p.ref, number=p.number, at=[round(x, 4) for x in p.at], layers=sorted(p.layers))
            for net in result.nets.values() for p in net.pads]
    data = dict(format=1, board=board.name, board_sha256=hashlib.sha256(board.read_bytes()).hexdigest(), type=kind,
                **summary(result), limits=asdict(result.limits), signals=signals,
                speed=dict(ps_per_mm=result.speed.ps_per_mm, via_ps_per_mm=result.speed.via_ps_per_mm, depth_mm=result.speed.depth),
                copper=dict(tracks=copper, vias=vias, pads=pads))
    path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")


def _verdict(arrival: Arrival) -> str:
    if arrival.skew is None or arrival.limit is None:
        return ""
    return "ok" if abs(arrival.skew) <= arrival.limit else "too far"


def write_skews(result: Result, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["group", "chip", "port", "ball", "net", "package_ps", "board_ps", "total_ps", "skew_ps", "limit_ps",
                         "length_mm", "vias", "layers"])
        for a in result.arrivals:
            writer.writerow([a.group, a.chip, a.port, a.ball, a.net, f"{a.package_ps:.2f}", f"{a.route.ps:.2f}", f"{a.ps:.2f}",
                             "" if a.skew is None else f"{a.skew:.2f}", "" if a.limit is None else a.limit,
                             f"{a.route.mm:.3f}", a.route.vias, " ".join(a.route.layers)])


def file_name(group: str, chip: str) -> str:
    """byte0_U2, for the files of one group at one chip."""
    return re.sub(r"[^\w-]+", "", f"{group}_{chip}".replace("byte ", "byte"))


def _cell(step: Step | None) -> str:
    if step is None:
        return ""
    way = step.layer if step.kind == "track" else f"{step.layer} to {step.to}"
    return f"{way}, {step.mm:.2f} mm: {step.ps:.1f} ps"


def write_report(result: Result, board: str, path: Path) -> None:
    layout = result.layout
    md = [f"# {layout.interface.name} on {board}", "",
          f"FPGA {layout.fpga}, DRAM {', '.join(layout.chips)}. {result.errors} error(s), {result.warnings} warning(s).", ""]
    if result.findings:
        md += ["## Findings", "", *(f"{n}. **{f.level} {f.rule}**: {f.message}" for n, f in enumerate(result.findings, 1)), "",
               "The numbers are on `map.png`.", ""]
    md += ["## Signal speed", "", ", ".join(f"{layer} {ps:.2f}" for layer, ps in result.speed.ps_per_mm.items()
                                            if any(layer in a.route.layers for a in result.arrivals)) + " ps/mm; vias "
           + (f"{result.speed.via_ps_per_mm:.2f} ps/mm." if result.speed.depth else "not timed."), ""]
    for (group, chip), rows in groupby(result.arrivals, key=lambda a: (a.group, a.chip)):
        md += [f"## {group.capitalize()} at {chip}", "",
               f"![](delays_{file_name(group, chip)}.png)", ""]
        members = list(rows)
        slots = max(len(in_columns(a.path)) for a in members)
        heads = ["Port", "Ball", "Package", *(("Track", "Via")[n % 2] for n in range(slots)), "Total ps", "Skew ps", "Longest stub", ""]
        md += [f"| {' | '.join(heads)} |", "|---|---|" + "--:|" * (len(heads) - 3) + "---|"]
        for a in members:
            way = [_cell(step) for step in in_columns(a.path)]
            stub = max((step.stub_mm for step in a.path), default=0.0)
            cells = [a.port, a.ball, f"{a.package_ps:.1f} ps", *way, *[""] * (slots - len(way)), f"**{a.ps:.1f}**",
                     "" if a.skew is None else f"{round(a.skew, 1) + 0.0:+.1f}", f"{stub:.2f} mm" if stub else "", _verdict(a)]
            md.append(f"| {' | '.join(cells)} |")
        md.append("")
    path.write_text("\n".join(md), encoding="utf-8")
