"""The limits, and what the board does not say itself. docs/rules.md explains every key."""
import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .board import Layer


@dataclass
class Limits:
    """Skew limits in ps. The defaults are AMD's, for the family that ballout supports the memory type on."""
    dq_dqs: float
    pair: float
    addr_ck: float
    ck_dqs: tuple[float, float]                  # CK after DQS, outside this is an error
    ck_dqs_advised: tuple[float, float]          # and outside this a warning


SEVEN_SERIES = Limits(5, 2, 25, (0, 1600), (150, 1600))              # UG586, DDR3 trace lengths
ULTRASCALE = Limits(10, 2, 8, (-149, 1796), (-149, 1796))            # UG583, tables 2-17 and 2-18


@dataclass
class Rules:
    limits: dict[str, Any] = field(default_factory=dict)             # overrides of the numbers above
    ground: str = "GND"                                              # regular expression
    stackup: list[Layer] = field(default_factory=list)               # if the board file has none
    ps_per_mm: dict[str, float] = field(default_factory=dict)        # overrides per layer
    layers: list[str] = field(default_factory=list)                  # allowed for DRAM signals; empty: all
    widths: dict[str, dict[str, float]] = field(default_factory=dict)       # {layer: {single, pair}} in mm; empty: any
    neck_mm: float = 1.0                                             # narrower tracks are fine this close to a chip
    stub_mm: float = 2.0                                             # from the fly-by line to a DRAM ball
    via_stub_mm: float = 1.0                                         # unused end of a via
    return_via_mm: float = 1.0                                       # farthest ground via from a layer change

    def limits_for(self, ddr4: bool) -> Limits:
        return dataclasses.replace(ULTRASCALE if ddr4 else SEVEN_SERIES, **self.limits)


def load(path: str | Path | None) -> Rules:
    if path is None:
        return Rules()
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected keys and values")
    _known(data, Rules, str(path))
    _known(data.get("limits") or {}, Limits, f"{path}, limits")
    data["stackup"] = [_layer(entry, path) for entry in data.get("stackup") or []]
    for key in ("ck_dqs", "ck_dqs_advised"):
        if key in data.get("limits", {}):
            low, high = data["limits"][key]
            data["limits"][key] = (float(low), float(high))
    for layer, widths in data.get("widths", {}).items():
        if not isinstance(widths, dict) or not set(widths) <= {"single", "pair"}:
            raise ValueError(f"{path}: widths of {layer} are single and pair, in mm")
    rules = Rules(**data)
    re.compile(rules.ground)
    return rules


def _known(data: dict[str, Any], kind: type[Any], where: str) -> None:
    names = {f.name for f in dataclasses.fields(kind)}
    if unknown := sorted(set(data) - names):
        raise ValueError(f"{where}: unknown key {', '.join(unknown)}; there are {', '.join(sorted(names))}")


def _layer(entry: Any, path: str | Path) -> Layer:
    """{F.Cu: 0.035} is copper, {er: 4.2, mm: 0.071} a dielectric."""
    if isinstance(entry, dict) and set(entry) == {"er", "mm"}:
        return Layer("dielectric", False, float(entry["mm"]), float(entry["er"]))
    if isinstance(entry, dict) and len(entry) == 1 and str(next(iter(entry))).endswith(".Cu"):
        name, thickness = next(iter(entry.items()))
        return Layer(str(name), True, float(thickness))
    raise ValueError(f"{path}: a stackup entry is {{F.Cu: 0.035}} or {{er: 4.2, mm: 0.071}}, not {entry}")
