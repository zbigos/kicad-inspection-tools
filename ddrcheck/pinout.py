"""The files that ballout writes: pinout.csv says which ball carries which port, delays.csv how long its package trace is."""
import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .names import Role, port_role

BALL, LOW, HIGH = "Pin Number", "Min Trace Delay (ps)", "Max Trace Delay (ps)"


@dataclass
class Interface:
    """One memory controller."""
    name: str                                                    # the ballout block, such as ddr3
    ports: dict[Role, str] = field(default_factory=dict)
    balls: dict[Role, str] = field(default_factory=dict)

    @property
    def bytes(self) -> list[int]:
        return sorted({int(role[1]) for role in self.ports if role[0] == "DQ"})

    @property
    def ddr4(self) -> bool:
        return ("ACT_N",) in self.ports

    def byte_roles(self, byte: int) -> list[Role]:
        return [role for role in self.ports if role[0] in ("DQ", "DQS_P", "DQS_N", "DM") and role[1] == byte]

    def shared_roles(self) -> list[Role]:
        """Clock, address, command and control: everything that goes to all chips."""
        return [role for role in self.ports if role[0] not in ("DQ", "DQS_P", "DQS_N", "DM")]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8-sig") as f:      # Excel writes a byte order mark
        reader = csv.DictReader(f, restval="")
        rows = list(reader)
    if not {"port", "ball"} <= set(reader.fieldnames or []):
        raise ValueError(f"{path}: needs the columns port and ball, as ballout writes them")
    if twice := sorted(port for port, n in Counter(row["port"].strip() for row in rows).items() if n > 1):
        raise ValueError(f"{path}: listed twice: {', '.join(twice)}")
    return list(reader.fieldnames or []), rows


def interfaces(path: Path) -> list[Interface]:
    """Every DRAM interface in a pinout.csv."""
    found: dict[str, Interface] = {}
    for row in read_rows(path)[1]:
        port, ball = row["port"].strip(), row["ball"].strip().upper()
        if ball and (known := port_role(port)):
            interface = found.setdefault(known[0], Interface(known[0]))
            interface.ports[known[1]], interface.balls[known[1]] = port, ball
    out = [i for i in found.values() if i.bytes and ("CK_P",) in i.ports]
    if not out:
        raise ValueError(f"{path} has no DRAM interface")
    return out


def read_delays(path: Path) -> dict[str, float]:
    """{ball: ps}, the middle of min and max, from ballout's delays.csv or straight from Vivado's write_csv."""
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.startswith("#")]
    rows = list(csv.DictReader(lines))
    columns = set(rows[0]) if rows else set()
    for ball, low, high in (("ball", "min_ps", "max_ps"), (BALL, LOW, HIGH)):
        if {ball, low, high} <= columns:
            return {row[ball]: (float(row[low]) + float(row[high])) / 2 for row in rows if row[low] and row[high]}
    raise ValueError(f"{path}: neither ballout's delays.csv nor Vivado's write_csv output")
