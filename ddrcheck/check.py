"""Run all checks on one interface."""
from dataclasses import dataclass, replace

from . import timing, topology, wiring
from .board import Board
from .copper import Net, net_of
from .model import Finding, Layout
from .names import Role
from .pinout import Interface
from .rules import Limits, Rules
from .speed import Speed, speed_of
from .timing import Arrival


@dataclass
class Result:
    layout: Layout
    findings: list[Finding]
    arrivals: list[Arrival]
    nets: dict[Role, Net]
    speed: Speed
    limits: Limits

    @property
    def errors(self) -> int:
        return sum(finding.level == "error" for finding in self.findings)

    @property
    def warnings(self) -> int:
        return len(self.findings) - self.errors


def check(board: Board, interface: Interface, delays: dict[str, float], rules: Rules) -> Result:
    layout = Layout.find(board, interface)
    findings = wiring.check(layout)
    if findings:                         # time CK as CK even if the pinout has it elsewhere
        built = wiring.as_built(layout)
        balls = {role: built.get(port, "") for role, port in interface.ports.items()}
        interface = replace(interface, ports={r: p for r, p in interface.ports.items() if balls[r]},
                            balls={r: ball for r, ball in balls.items() if ball})
        layout = replace(layout, interface=interface)
    names = {role: net for role in interface.ports if (net := layout.net(role))}
    speed = speed_of(board, rules, set(names.values()))
    nets = {role: net_of(board, name, speed) for role, name in names.items()}
    findings += topology.check(layout, nets, rules)
    if lacking := sorted({ball for ball in interface.balls.values() if ball not in delays}):
        what = "no package delays" if len(lacking) == len(interface.balls) else f"no package delay for {', '.join(lacking)}"
        findings.append(Finding("warning", "PACKAGE_DELAY", f"{what}, so skews leave them out. AMD requires them: see "
                                "Package delays in the README", balls=tuple(lacking)))
    if not speed.depth:
        findings.append(Finding("warning", "NO_VIA_LENGTH", "without a stackup, vias count as having no length"))
    limits = rules.limits_for(interface.ddr4)
    arrivals = timing.arrivals(layout, nets, delays)
    findings += timing.check(layout, arrivals, limits)
    findings.sort(key=lambda finding: finding.level != "error")
    order = {role: n for n, role in enumerate(interface.ports)}
    ranked = sorted(arrivals.items(), key=lambda item: (item[1].group == "address", item[1].group, item[0][1], order[item[0][0]]))
    return Result(layout, findings, [arrival for _, arrival in ranked], nets, speed, limits)
