"""Pin swaps: does the board connect every FPGA ball to the DRAM pin that the pinout means it for?

DQ bits may be swapped within a byte, and whole bytes between chips. Nothing else may.
"""
import csv
from pathlib import Path

from .model import Finding, Layout
from .names import Role, label
from .pinout import read_rows


def check(layout: Layout) -> list[Finding]:
    return _check_present(layout) + _check_shared(layout) + _check_bytes(layout)


def _found(layout: Layout, rule: str, message: str, roles: list[Role], level: str = "error") -> Finding:
    i = layout.interface
    pads = [layout.balls[i.balls[role]] for role in roles if i.balls[role] in layout.balls]
    return Finding(level, rule, message, tuple(i.ports[role] for role in roles), tuple(i.balls[role] for role in roles),
                   tuple(pad.at for pad in pads))


def _check_present(layout: Layout) -> list[Finding]:
    """Every port has a ball, and its net goes to a DRAM."""
    i, out = layout.interface, []
    if absent := [role for role in i.ports if i.balls[role] not in layout.balls]:
        out.append(_found(layout, "NO_BALL", f"{layout.fpga} has no ball {', '.join(i.balls[role] for role in absent)}", absent))
    nets = {pad.net for chip in layout.chips.values() for pad in chip.pads.values() if pad.net}
    if loose := [role for role in i.ports if role not in absent and layout.net(role) not in nets]:
        names = ", ".join(f"{i.ports[role]} ({i.balls[role]})" for role in loose)
        # a DM pin may be tied to ground on the board, and must then be left out of the pinout
        out.append(_found(layout, "NOT_CONNECTED", f"not connected to any DRAM: {names}", loose))
    return out


def _check_shared(layout: Layout) -> list[Finding]:
    """Clock, address, command and control go to the pin of the same name on every chip."""
    i, out = layout.interface, []
    wrong, short = {}, {}
    for role in i.shared_roles():
        seen = {ref: chip.by_net[net] for ref, chip in layout.chips.items() if (net := layout.net(role)) in chip.by_net}
        if other := [pin for pin in seen.values() if pin != role]:
            wrong[role] = other[0]
        elif seen and len(seen) < len(layout.chips):
            short[role] = sorted(set(layout.chips) - set(seen))
    if wrong:
        pairs = ", ".join(f"{i.ports[role]} ({i.balls[role]}) goes to {label(pin)}" for role, pin in wrong.items())
        out.append(_found(layout, "SHARED_SWAP", f"{len(wrong)} clock, address or command ball(s) do not match the board: "
                          f"{pairs}. These can't be swapped freely, so change the pinout (ddrcheck sync) or the board",
                          list(wrong)))
    if short:
        names = ", ".join(f"{i.ports[role]} misses {'/'.join(refs)}" for role, refs in short.items())
        out.append(_found(layout, "CHIP_MISSED", f"not connected to every DRAM: {names}", list(short)))
    return out


def _check_bytes(layout: Layout) -> list[Finding]:
    i, out = layout.interface, []
    used: dict[tuple[str, int], int] = {}
    for byte in i.bytes:
        home = layout.home(byte)
        if not home:
            continue                                             # reported as NOT_CONNECTED
        chip = layout.chips[home[0]]
        if home in used:
            out.append(_found(layout, "BYTE_CLASH", f"bytes {used[home]} and {byte} both go to {home[0]}", i.byte_roles(byte)))
        used.setdefault(home, byte)
        wrong = {}
        for role in i.byte_roles(byte):
            net = layout.net(role)
            pins = [(ref, pin) for ref, other in layout.chips.items() if (pin := other.by_net.get(net))]
            if pins and not (pins[0][0] == chip.ref and pins[0][1][:2] == (role[0], home[1])):
                wrong[role] = pins[0]
        if wrong:
            pairs = ", ".join(f"{i.ports[role]} ({i.balls[role]}) goes to {ref} {label(pin)}" for role, (ref, pin) in wrong.items())
            out.append(_found(layout, "BYTE_SWAP", f"byte {byte} belongs to {chip.ref}, but {pairs}. Only DQ bits of the same "
                              "byte may be swapped", list(wrong)))
    return out


def as_built(layout: Layout) -> dict[str, str]:
    """{port: ball} as the board is wired. Ports keep their ball where it is still right."""
    i = layout.interface
    ball_of = {pad.net: ball for ball, pad in layout.balls.items() if pad.net}
    out = {}
    first = next(iter(layout.chips.values()))
    for role in i.shared_roles():
        if role in first.pads and (ball := ball_of.get(first.pads[role].net)):
            out[i.ports[role]] = ball
    free = [(ref, byte) for ref, chip in layout.chips.items() for byte in chip.bytes]
    homes: dict[int, tuple[str, int]] = {}
    for byte in i.bytes:
        if (home := layout.home(byte)) in free and home:
            homes[byte] = home
            free.remove(home)
    for byte in i.bytes:
        if byte not in homes and free:
            homes[byte] = free.pop(0)
        if byte in homes:
            out |= _byte_as_built(layout, byte, homes[byte], ball_of)
    return out


def _byte_as_built(layout: Layout, byte: int, home: tuple[str, int], ball_of: dict[str, str]) -> dict[str, str]:
    i, (ref, half) = layout.interface, home
    pads, out = layout.chips[ref].pads, {}
    for kind in ("DQS_P", "DQS_N", "DM"):
        if (kind, byte) in i.ports and (kind, half) in pads and (ball := ball_of.get(pads[kind, half].net)):
            out[i.ports[kind, byte]] = ball
    there = {bit: ball for bit in range(8) if (pad := pads.get(("DQ", half, bit))) and (ball := ball_of.get(pad.net))}
    left = [bit for bit in range(8) if ("DQ", byte, bit) in i.ports]
    for bit in list(left):
        if (ball := i.balls["DQ", byte, bit]) in there.values():
            out[i.ports["DQ", byte, bit]] = ball
            left.remove(bit)
    spare = {bit: ball for bit, ball in there.items() if ball not in out.values()}
    for bit in list(left):
        if bit in spare:
            out[i.ports["DQ", byte, bit]] = spare.pop(bit)
            left.remove(bit)
    out |= {i.ports["DQ", byte, bit]: ball for bit, ball in zip(left, spare.values())}
    return out


def write_pinout(source: Path, balls: dict[str, str], target: Path) -> list[tuple[str, str, str]]:
    """Copy a pinout.csv with new balls. Returns [(port, old ball, new ball)] of what changed."""
    header, rows = read_rows(source)
    changed = []
    for row in rows:
        port, old = row["port"].strip(), row["ball"].strip().upper()
        if (new := balls.get(port, old)) != old:
            changed.append((port, old, new))
            row |= {"ball": new} | {key: "" for key in ("bank", "function") if key in header}     # ballout render fills them
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return changed
