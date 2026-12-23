"""Delays from the FPGA die to the DRAM balls, and whether they are matched."""
from dataclasses import dataclass

from .board import Point
from .copper import Net, Route
from .model import Finding, Layout
from .names import Role
from .path import Step, steps
from .rules import Limits


@dataclass
class Arrival:
    """One signal at one chip."""
    port: str
    ball: str
    net: str
    chip: str
    group: str                                   # byte 0, or address
    package_ps: float
    route: Route
    path: list[Step]                             # the route in steps, for people
    at: Point                                    # the DRAM ball
    skew: float | None = None                    # to DQS or CK, ps; None if it is not matched
    limit: float | None = None

    @property
    def ps(self) -> float:
        return self.package_ps + self.route.ps


def arrivals(layout: Layout, nets: dict[Role, Net], delays: dict[str, float]) -> dict[tuple[Role, str], Arrival]:
    """{(role, chip): arrival} of everything that is routed."""
    i, out = layout.interface, {}
    for role, net in nets.items():
        ball = i.balls[role]
        routes = net.routes(layout.balls[ball])
        shared = role[0] not in ("DQ", "DQS_P", "DQS_N", "DM")
        for number, route in routes.items():
            pad = net.pads[number]
            if pad.ref in layout.chips:
                out[role, pad.ref] = Arrival(i.ports[role], ball, layout.net(role), pad.ref,
                                             "address" if shared else f"byte {role[1]}", delays.get(ball, 0.0), route,
                                             steps(net, route), pad.at)
    return out


def check(layout: Layout, found: dict[tuple[Role, str], Arrival], limits: Limits) -> list[Finding]:
    """Also fills in the skew of every arrival."""
    out: list[Finding] = []
    strobes: dict[int, tuple[str, float]] = {}
    for byte in layout.interface.bytes:
        home = layout.home(byte)
        if not home:
            continue
        members = {role: found[role, home[0]] for role in layout.interface.byte_roles(byte) if (role, home[0]) in found}
        middle = _pair(members, ("DQS_P", byte), ("DQS_N", byte), limits, out)
        if middle is not None:
            strobes[byte] = home[0], middle
            _match(members, middle, limits.dq_dqs, "DQ_SKEW", f"byte {byte} at {home[0]}", "DQS", out)
    for ref in layout.chips:
        members = {role: found[role, ref] for role in layout.interface.shared_roles()
                   if (role, ref) in found and role != ("RESET_N",)}                 # reset is not timed
        middle = _pair(members, ("CK_P",), ("CK_N",), limits, out)
        if middle is None:
            continue
        _match(members, middle, limits.addr_ck, "ADDR_SKEW", f"address and command at {ref}", "CK", out)
        for byte, (chip, strobe) in strobes.items():
            if chip == ref:
                _check_ck_dqs(layout, byte, ref, middle - strobe, limits, out)
    return out


def _pair(members: dict[Role, Arrival], p: Role, n: Role, limits: Limits, out: list[Finding]) -> float | None:
    """Check the two halves of a pair against each other. Returns their mean delay."""
    if p not in members or n not in members:
        return None
    a, b = members[p], members[n]
    middle, skew = (a.ps + b.ps) / 2, a.ps - b.ps
    a.skew, b.skew, a.limit, b.limit = skew / 2, -skew / 2, limits.pair / 2, limits.pair / 2
    if abs(skew) > limits.pair:
        out.append(Finding("error", "PAIR_SKEW", f"{a.port} and {b.port} are {abs(skew):.1f} ps apart at {a.chip}; the limit "
                           f"is {limits.pair:g} ps", (a.port, b.port), (a.ball, b.ball), (a.at, b.at)))
    return middle


def _match(members: dict[Role, Arrival], middle: float, limit: float, rule: str, where: str, to: str, out: list[Finding]) -> None:
    bad = []
    for arrival in members.values():
        if arrival.skew is None:
            arrival.skew, arrival.limit = arrival.ps - middle, limit
            if abs(arrival.skew) > limit:
                bad.append((arrival, arrival.skew))
    if bad:
        bad.sort(key=lambda item: -abs(item[1]))
        names = ", ".join(f"{arrival.port} {skew:+.1f}" for arrival, skew in bad)
        out.append(Finding("error", rule, f"{where}: {len(bad)} signal(s) more than {limit:g} ps from {to}: {names}",
                           tuple(a.port for a, _ in bad), tuple(a.ball for a, _ in bad),
                           tuple(a.at for a, _ in bad)))


def _check_ck_dqs(layout: Layout, byte: int, ref: str, skew: float, limits: Limits, out: list[Finding]) -> None:
    for level, (low, high), word in (("error", limits.ck_dqs, "must"), ("warning", limits.ck_dqs_advised, "should")):
        if not low <= skew <= high:
            ports = layout.interface.ports
            out.append(Finding(level, "CK_DQS", f"CK reaches {ref} {skew:+.0f} ps after DQS{byte}; it {word} be {low:g} to "
                               f"{high:g} ps", (ports["CK_P",], ports["DQS_P", byte]),
                               at=(layout.chips[ref].pads["CK_P",].at,)))
            return
