#!/usr/bin/env python3
"""Write board.kicad_pcb: an FPGA, two x8 DDR3 chips and a termination for every address net.

Not a layout to copy: every net has its own row, and there is no supply and little ground. It is the smallest board that has
everything the checks look at: six layers, with DQ on F.Cu, CK and address on In2 and the commands on In4. The balls come from
ballout's example a7_ddr3, except that two address balls were swapped "in layout".
"""
import csv
import math
import re
from pathlib import Path

HERE = Path(__file__).parent
SWAPPED = {"ddr3_addr[3]": "ddr3_addr[4]", "ddr3_addr[4]": "ddr3_addr[3]"}
PINS = ([f"DQ{i}" for i in range(8)] + ["DQS", "DQS#", "DM/TDQS", "CK", "CK#"] + [f"A{i}" for i in range(16)]
        + ["BA0", "BA1", "BA2", "RAS#", "CAS#", "WE#", "CS#", "ODT", "CKE", "RESET#", "ZQ"])
PLAIN = {"ras_n": "RAS#", "cas_n": "CAS#", "we_n": "WE#", "cs_n[0]": "CS#", "odt[0]": "ODT", "cke[0]": "CKE",
         "reset_n": "RESET#", "ck_p[0]": "CK", "ck_n[0]": "CK#"}
DATA, ADDRESS, GAP = 0.6, 1.0, 1.5                           # mm between rows, and between the groups
COPPER, FR4 = 0.035, 4.2
# copper layers, and the mm of FR4 below each
STACK = [("F.Cu", 0.1), ("In1.Cu", 0.2), ("In2.Cu", 0.2), ("In3.Cu", 0.2), ("In4.Cu", 0.1), ("B.Cu", 0.0)]
INNER_PS_PER_MM, OUTER_PS_PER_MM = 6.836, 5.8
CHIPS = {"U2": (30.0, 0), "U3": (45.0, 1)}                   # {reference: (x, byte)}
DOG_BONE = 0.7                                               # mm from a DRAM ball to its via


def pin_of(port: str) -> tuple[str, int | None]:
    """(DRAM pin, byte) that a port goes to. The byte is None for what goes to every chip."""
    name = port.removeprefix("ddr3_")
    if name in PLAIN:
        return PLAIN[name], None
    index = int(name[name.index("[") + 1:-1])
    kind = name[:name.index("[")]
    if kind in ("addr", "ba"):
        return f"{'A' if kind == 'addr' else 'BA'}{index}", None
    if kind == "dq":
        return f"DQ{index % 8}", index // 8
    return {"dqs_p": "DQS", "dqs_n": "DQS#", "dm": "DM/TDQS"}[kind], index


def net(name: str, nets: list[str]) -> int:
    """KiCad 7 numbers its nets. New names are added to the list."""
    if name not in nets:
        nets.append(name)
    return nets.index(name) + 1


def part(ref: str, x: float, pads: list[tuple[str, float, float, str, str]], nets: list[str]) -> str:
    """Pads are (number, x, y, net, pin name)."""
    body = "".join(f'    (pad "{number}" smd circle (at {dx:g} {y:g}) (size 0.4 0.4) (layers "F.Cu" "F.Mask") '
                   f'(net {net(name, nets)} "{name}") (pinfunction "{function}"))\n' for number, dx, y, name, function in pads)
    return (f'  (footprint "demo:{ref}" (layer "F.Cu") (at {x:g} 0)\n    (attr smd)\n    (fp_text reference "{ref}" '
            f'(at 0 -2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))\n{body}  )\n')


def track(net: str, layer: str, a: tuple[float, float], b: tuple[float, float]) -> str:
    return (f'  (segment (start {a[0]:.6g} {a[1]:.6g}) (end {b[0]:.6g} {b[1]:.6g}) (width 0.1) (layer "{layer}") '
            f'(net "{net}"))\n')


def via(net: str, x: float, y: float) -> str:
    return f'  (via (at {x:.6g} {y:.6g}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net "{net}"))\n'


def layer_of(port: str) -> str:
    if pin_of(port)[1] is not None:
        return "F.Cu"
    return "In2.Cu" if port.startswith(("ddr3_ck_", "ddr3_addr")) else "In4.Cu"


def depth(layer: str) -> float:
    """From the middle of F.Cu to the middle of a layer, mm: how far a signal goes through a via."""
    return sum(COPPER + below for name, below in STACK[:[name for name, _ in STACK].index(layer)])


def longer(net: str, layer: str, x: float, y: float, extra: float) -> str:
    """From x to x + 24 with meanders that add `extra` mm. Their corners are cut."""
    high, wide, corner = (0.3 if layer == "F.Cu" else 0.75), 0.8, 0.1
    lost = 4 * corner * (2 - math.sqrt(2))                       # what the cut corners of one meander save
    teeth = min(max(1, math.ceil(extra / (2 * high - lost))), int(22 / wide))
    height = (extra / teeth + lost) / 2
    points = [(x, y)]
    for k in range(teeth if extra else 0):
        left, right = x + 1 + wide * k, x + 1 + wide * k + wide / 2
        points += [(left - corner, y), (left, y - corner), (left, y - height + corner), (left + corner, y - height),
                   (right - corner, y - height), (right, y - height + corner), (right, y - corner), (right + corner, y)]
    points.append((x + 24, y))
    return "".join(track(net, layer, a, b) for a, b in zip(points, points[1:]))


def rows(ports: dict[str, str]) -> dict[str, float]:
    """{port: y}. Every net has its own row, and every group its own block."""
    place: dict[str, float] = {}
    y, last = 0.0, None
    for port in ports:
        group = pin_of(port)[1], layer_of(port)
        if last is not None:
            y += (ADDRESS if group[0] is None else DATA) + (GAP if group != last else 0.0)
        place[port], last = round(y, 3), group
    return place


def board(ports: dict[str, str], detour: dict[str, float]) -> str:
    """`ports` is {port: ball} as wired, `detour` the extra length of a net in mm."""
    place = rows(ports)
    row = {(pin, byte): place[port] for port in ports for pin, byte in [pin_of(port)]}
    fpga = [(ball, 0.0, place[port], port, "") for port, ball in ports.items()]
    ground = {byte: [row[pin, byte] + DATA / 2 for pin in ("DQS", "DQ1", "DQ4", "DQ7")] for byte in (0, 1)}
    fpga += [(f"GND{n}", -0.9, y, "GND", "GND") for n, y in enumerate(ground[0] + ground[1])]
    nets: list[str] = []
    parts, copper = part("U1", 0, fpga, nets), ""
    for ref, (x, mine) in CHIPS.items():
        pads = []
        for n, pin in enumerate(PINS):
            byte = mine if (pin, mine) in row else None
            y = row.get((pin, byte), -2.0 - n)
            name = next((port for port in ports if pin_of(port) == (pin, byte)), f"{ref}-{pin}")
            pads.append((f"{'ABCDEFGHJKLMN'[n % 13]}{n // 13 + 1}", 0.0, y, name, pin))
        pads += [(f"GND{n}", 0.9, y, "GND", "VSS") for n, y in enumerate(ground[mine])]
        parts += part(ref, x, pads, nets)
    copper += "".join(via("GND", -0.9, y) for y in ground[0] + ground[1])
    copper += "".join(via("GND", x + 0.9, y) for x, mine in CHIPS.values() for y in ground[mine])
    for number, port in enumerate(ports):
        y, byte = place[port], pin_of(port)[1]
        if byte is not None:
            copper += longer(port, "F.Cu", 0, y, detour.get(port, 0.0))
            copper += track(port, "F.Cu", (24, y), ([x for x, mine in CHIPS.values() if mine == byte][0], y))
            continue
        # address: down to an inner layer, past both chips with a via next to each ball, and up to the resistor
        copper += track(port, "F.Cu", (0, y), (1, y)) + via(port, 1, y) + longer(port, layer_of(port), 1, y, 18 + detour.get(port, 0.0))
        copper += track(port, layer_of(port), (25, y), (50, y)) + via(port, 50, y) + track(port, "F.Cu", (50, y), (51, y))
        ups = [x - DOG_BONE for x, _ in CHIPS.values()]
        copper += "".join(via(port, x, y) + track(port, "F.Cu", (x, y), (x + DOG_BONE, y)) for x in ups)
        copper += "".join(via("GND", x, y + 0.5) for x in (1, *ups, 50))
        parts += part(f"R{number}", 51, [("1", 0.0, y, port, "")], nets)
    net("GND", nets)
    copper = re.sub(r'\(net "(.+?)"\)', lambda match: f"(net {net(match[1], nets)})", copper)
    names = "".join(f'  (net {n} "{name}")\n' for n, name in enumerate(["", *nets]))
    kinds = {"In1.Cu": "power", "In3.Cu": "power", "B.Cu": "power"}
    layers = " ".join(f'({31 if name == "B.Cu" else n} "{name}" {kinds.get(name, "signal")})' for n, (name, _) in enumerate(STACK))
    stackup = "".join(f'      (layer "{name}" (type "copper") (thickness {COPPER}))\n' + (
        f'      (layer "dielectric {n}" (type "core") (thickness {below}) (material "FR4") (epsilon_r {FR4}) (loss_tangent 0.02))\n'
        if below else "") for n, (name, below) in enumerate(STACK, 1))
    return f"""(kicad_pcb (version 20221018) (generator make_board)
  (general (thickness {sum(COPPER + below for _, below in STACK):g}))
  (paper "A3")
  (layers {layers} (37 "F.SilkS" user) (39 "F.Mask" user) (44 "Edge.Cuts" user))
  (setup
    (stackup
{stackup}    )
  )
""" + names + parts + copper + ")\n"


def planned() -> dict[str, str]:
    """{port: ball} from the pinout that ballout wrote."""
    with open(HERE / "pinout/pinout.csv", newline="") as f:
        return {row["port"]: row["ball"] for row in csv.DictReader(f) if row["port"].startswith("ddr3_")}


def matched(ports: dict[str, str]) -> dict[str, float]:
    """The detours in mm that make up for the package delays, and for how deep the vias go."""
    with open(HERE / "pinout/delays.csv", newline="") as f:
        package = {row["ball"]: float(row["mean_ps"]) for row in csv.DictReader(f)}
    fixed = {port: package[ball] + 2 * depth(layer_of(port)) * INNER_PS_PER_MM for port, ball in ports.items()}
    data = {port for port in ports if layer_of(port) == "F.Cu"}
    slowest = {kind: max(ps for port, ps in fixed.items() if (port in data) == kind) for kind in (True, False)}
    return {port: (slowest[port in data] - ps) / (OUTER_PS_PER_MM if port in data else INNER_PS_PER_MM) for port, ps in fixed.items()}


if __name__ == "__main__":
    plan = planned()
    wired = {port: plan[SWAPPED.get(port, port)] for port in plan}
    detour = matched(wired)
    detour["ddr3_dq[5]"] += 2.0                              # and one data line that is too long
    (HERE / "board.kicad_pcb").write_text(board(wired, detour))
