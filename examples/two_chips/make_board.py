#!/usr/bin/env python3
"""Write board.kicad_pcb: an FPGA, two x8 DDR3 chips and a termination for every address net.

Not a layout to copy: every net has its own row, and there is no supply and little ground. It is the smallest board that has
everything the checks look at. The balls come from ballout's example a7_ddr3, except that two address balls were swapped "in layout".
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
DATA, ADDRESS = 0.6, 2.0                                     # mm between rows. The data nets are close enough for crosstalk
CHIPS = {"U2": (30.0, 0), "U3": (45.0, 1)}                   # {reference: (x, byte)}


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


def longer(net: str, layer: str, x: float, y: float, extra: float) -> str:
    """From x to x + 24 with meanders that add `extra` mm."""
    high, wide = (0.3, 0.8) if layer == "F.Cu" else (1.2, 1.2)
    teeth = min(max(1, math.ceil(extra / 2 / high)), int(22 / wide))
    height = extra / 2 / teeth
    points = [(x, y)]
    for k in range(teeth if extra else 0):
        left = x + 1 + wide * k
        points += [(left, y), (left, y - height), (left + wide / 2, y - height), (left + wide / 2, y)]
    points.append((x + 24, y))
    return "".join(track(net, layer, a, b) for a, b in zip(points, points[1:]))


def board(ports: dict[str, str], detour: dict[str, float]) -> str:
    """`ports` is {port: ball} as wired, `detour` the extra length of a net in mm."""
    place, y = {}, 0.0
    for port in ports:
        place[port] = y
        y += ADDRESS if pin_of(port)[1] is None else DATA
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
        # address: down to In2, past both chips with a via at each, and up to the resistor
        copper += track(port, "F.Cu", (0, y), (1, y)) + via(port, 1, y) + longer(port, "In2.Cu", 1, y, 18 + detour.get(port, 0.0))
        copper += track(port, "In2.Cu", (25, y), (50, y)) + via(port, 50, y) + track(port, "F.Cu", (50, y), (51, y))
        copper += "".join(via(port, x, y) for x, _ in CHIPS.values()) + "".join(via("GND", x, y + 0.5) for x in (1, 30, 45, 50))
        parts += part(f"R{number}", 51, [("1", 0.0, y, port, "")], nets)
    net("GND", nets)
    copper = re.sub(r'\(net "(.+?)"\)', lambda match: f"(net {net(match[1], nets)})", copper)
    names = "".join(f'  (net {n} "{name}")\n' for n, name in enumerate(["", *nets]))
    return """(kicad_pcb (version 20221018) (generator make_board)
  (general (thickness 0.8))
  (paper "A3")
  (layers (0 "F.Cu" signal) (1 "In1.Cu" power) (2 "In2.Cu" signal) (31 "B.Cu" power) (37 "F.SilkS" user)
    (39 "F.Mask" user) (44 "Edge.Cuts" user))
  (setup
    (stackup
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "prepreg") (thickness 0.1) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
      (layer "In1.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 2" (type "core") (thickness 0.4) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
      (layer "In2.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 3" (type "prepreg") (thickness 0.1) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))
    )
  )
""" + names + parts + copper + ")\n"


def planned() -> dict[str, str]:
    """{port: ball} from the pinout that ballout wrote."""
    with open(HERE / "pinout/pinout.csv", newline="") as f:
        return {row["port"]: row["ball"] for row in csv.DictReader(f) if row["port"].startswith("ddr3_")}


def matched(ports: dict[str, str]) -> dict[str, float]:
    """The detours that make up for the different package delays."""
    with open(HERE / "pinout/delays.csv", newline="") as f:
        delay = {row["ball"]: float(row["mean_ps"]) for row in csv.DictReader(f)}
    slowest = max(delay[ball] for ball in ports.values())
    return {port: (slowest - delay[ball]) / (5.8 if pin_of(port)[1] is not None else 6.836) for port, ball in ports.items()}


if __name__ == "__main__":
    plan = planned()
    wired = {port: plan[SWAPPED.get(port, port)] for port in plan}
    detour = matched(wired)
    detour["ddr3_dq[5]"] += 2.0                              # and one data line that is too long
    (HERE / "board.kicad_pcb").write_text(board(wired, detour))
