"""Is everything connected, in the right order, on the right layers, with clean vias?"""
import math
import re
from collections import defaultdict

from .board import Point, Via
from .copper import Edge, Net, Node, Route
from .model import Finding, Layout
from .names import Role
from .rules import Rules


def check(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    out = []
    for part in (_unconnected, _loose_copper, _fly_by, _layers_and_vias, _tracks, _via_stubs, _return_vias, _zones):
        out += part(layout, nets, rules)
    return out


def _list(layout: Layout, level: str, rule: str, message: str, places: dict[Role, list[Point]]) -> list[Finding]:
    """One finding for all signals with the same problem, or none."""
    if not places:
        return []
    i = layout.interface
    return [Finding(level, rule, f"{message}: {', '.join(i.ports[role] for role in places)}",
                    tuple(i.ports[role] for role in places), tuple(i.balls[role] for role in places),
                    tuple(point for points in places.values() for point in points))]


def _unconnected(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    bare, broken = {}, []
    for role, net in nets.items():
        islands = [[net.pads[node[1]] for node in piece if node[0] == "pad"]
                   for piece in net.pieces()]
        islands = [pads for pads in islands if pads]
        if not net.tracks and not net.vias:
            bare[role] = [layout.balls[layout.interface.balls[role]].at]
        elif len(islands) > 1:
            parts = " | ".join(" ".join(sorted(f"{pad.ref}.{pad.number}" for pad in pads)) for pads in islands)
            port = layout.interface.ports[role]
            broken.append(Finding("error", "UNCONNECTED", f"{port} is in {len(islands)} pieces: {parts}", (port,),
                                  (layout.interface.balls[role],), tuple(pads[0].at for pads in islands)))
    return _list(layout, "error", "UNROUTED", "not routed at all", bare) + broken


def _loose_copper(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    dead, dangling, loops = {}, {}, {}
    for role, net in nets.items():
        pieces = [piece for piece in net.pieces() if not any(node[0] == "pad" for node in piece)]
        if spots := [net.place[next(iter(piece))] for piece in pieces]:
            dead[role] = spots
        loose = {node for piece in pieces for node in piece}
        if spots := [net.place[node] for node, edges in net.edges.items()
                     if len(edges) == 1 and node[0] == "track" and node not in loose and not _landed(net, node)]:
            dangling[role] = spots
        if spot := _loop(net):
            loops[role] = [spot]
    return (_list(layout, "warning", "DEAD_COPPER", "copper that connects to no pad", dead)
            + _list(layout, "warning", "DANGLING", "tracks that end nowhere", dangling)
            + _list(layout, "warning", "LOOP", "routed twice, so in a loop; the shorter way is timed", loops))


def _landed(net: Net, node: Node) -> bool:
    """Whether a track end is inside a pad or via, past the point where it was joined."""
    at, layer = net.place[node], net.tracks[node[1]].layer
    return (any(pad.on(layer) and pad.holds(at) for pad in net.pads)
            or any(math.dist(via.at, at) <= via.size / 2 and layer in net.speed.span(via.ends) for via in net.vias))


def _loop(net: Net, shortest: float = 0.3) -> Point | None:
    """A place where the net still hangs together without that piece of track."""
    seen: set[int] = set()
    for edges in list(net.edges.values()):
        for edge in edges:
            if edge.kind == "track" and edge.mm > shortest and id(edge) not in seen:
                seen.add(id(edge))
                if _still_connected(net, edge):
                    return net.place[edge.a]
    return None


def _still_connected(net: Net, without: Edge) -> bool:
    seen, todo = {without.a}, [without.a]
    while todo:
        node = todo.pop()
        for edge in net.edges[node]:
            if edge is not without:
                for other in (edge.a, edge.b):
                    if other == without.b:
                        return True
                    if other not in seen:
                        seen.add(other)
                        todo.append(other)
    return False


def _fly_by(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    """The shared signals pass every chip in the same order, on short stubs, and end at a termination."""
    unterminated: dict[Role, list[Point]] = {}
    long_stubs: dict[Role, list[Point]] = {}
    orders: dict[tuple[str, ...], dict[Role, list[Point]]] = defaultdict(dict)
    for role in layout.interface.shared_roles():
        if role not in nets or role == ("RESET_N",):
            continue
        net = nets[role]
        routes = net.routes(layout.balls[layout.interface.balls[role]])
        ends = [route for n, route in routes.items() if net.pads[n].ref not in (*layout.chips, layout.fpga)]
        chips = {net.pads[n].ref: route for n, route in routes.items() if net.pads[n].ref in layout.chips}
        if len(chips) < len(layout.chips):
            continue                                             # reported as UNCONNECTED or CHIP_MISSED
        if not ends:
            unterminated[role] = [layout.balls[layout.interface.balls[role]].at]
        line = max(ends or chips.values(), key=lambda route: route.ps)
        taps = {ref: _tap(line, route) for ref, route in chips.items()}
        orders[tuple(sorted(chips, key=lambda ref: taps[ref][0]))][role] = [net.pads[0].at]
        if far := [net.place[route.nodes[-1]] for ref, route in chips.items() if taps[ref][1] > rules.stub_mm]:
            long_stubs[role] = far
    out = _list(layout, "warning", "NO_TERMINATION", "no termination on the net", unterminated)
    out += _list(layout, "warning", "FLY_BY_STUB", f"more than {rules.stub_mm:g} mm from the fly-by line to a DRAM", long_stubs)
    usual = max(orders, key=lambda order: len(orders[order]), default=())
    for order, places in orders.items():
        if order != usual:
            out += _list(layout, "error", "FLY_BY_ORDER", f"goes {' > '.join(order)} while the others go {' > '.join(usual)}",
                         places)
    return out


def _tap(line: Route, route: Route) -> tuple[float, float]:
    """(where a route leaves the line, how long it is from there), mm."""
    on_line, along = {line.nodes[0]: 0.0}, 0.0
    for node, edge in zip(line.nodes[1:], line.edges):
        along += edge.mm
        on_line[node] = along
    left, total = 0.0, 0.0
    lengths = {route.nodes[0]: 0.0}
    for node, edge in zip(route.nodes[1:], route.edges):
        total += edge.mm
        lengths[node] = total
    for node in route.nodes:
        if node in on_line:
            left = lengths[node]
            place = on_line[node]
    return place, total - left


def _layers_and_vias(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    """The signals of a byte should share the layers and the number of vias of their DQS."""
    other_layer, other_vias = {}, {}
    for byte in layout.interface.bytes:
        home = layout.home(byte)
        ways = {}
        for role in layout.interface.byte_roles(byte):
            if home and role in nets:
                net = nets[role]
                for n, route in net.routes(layout.balls[layout.interface.balls[role]]).items():
                    if net.pads[n].ref == home[0]:
                        ways[role] = set(route.layers), route.vias
        if ("DQS_P", byte) not in ways:
            continue
        layers, vias = ways["DQS_P", byte]
        for role, way in ways.items():
            place = [layout.balls[layout.interface.balls[role]].at]
            if way[0] != layers:
                other_layer[role] = place
            if way[1] != vias:
                other_vias[role] = place
    return (_list(layout, "warning", "BYTE_LAYERS", "not on the layers of its DQS", other_layer)
            + _list(layout, "warning", "BYTE_VIAS", "not as many vias as its DQS", other_vias))


def _tracks(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    """Allowed layers and widths, if the rules file has any."""
    chips = [pad.at for chip in layout.chips.values() for pad in chip.pads.values()] + [p.at for p in layout.balls.values()]
    layer_bad: dict[Role, list[Point]] = defaultdict(list)
    width_bad: dict[Role, list[Point]] = defaultdict(list)
    for role, net in nets.items():
        kind = "pair" if role[0] in ("DQS_P", "DQS_N", "CK_P", "CK_N") else "single"
        for track in net.tracks:
            middle = track.points[len(track.points) // 2]
            if rules.layers and track.layer not in rules.layers:
                layer_bad[role].append(middle)
            want = rules.widths.get(track.layer, {}).get(kind)
            if want is None or abs(track.width - want) < 1e-3:
                continue
            near = all(min(math.dist(point, pad) for pad in chips) <= rules.neck_mm for point in (track.points[0], track.points[-1]))
            if track.width > want or not near:
                width_bad[role].append(middle)
    return (_list(layout, "error", "LAYER", f"not on {', '.join(rules.layers)}", dict(layer_bad))
            + _list(layout, "error", "WIDTH", "not the width that the rules ask for", dict(width_bad)))


def _used(net: Net, number: int, via: Via) -> list[str]:
    """The layers on which something is connected to a via, top to bottom."""
    return [layer for layer in net.speed.span(via.ends)
            if any(edge.kind != "via" for edge in net.edges[("via", number, layer)])]


def _via_stubs(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    places: dict[Role, list[Point]] = defaultdict(list)
    for role, net in nets.items():
        for number, via in enumerate(net.vias):
            used = _used(net, number, via)
            if used and max(net.speed.between(via.ends[0], used[0]), net.speed.between(used[-1], via.ends[1])) > rules.via_stub_mm:
                places[role].append(via.at)
    return _list(layout, "warning", "VIA_STUB", f"vias with more than {rules.via_stub_mm:g} mm unused", dict(places))


def _return_vias(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    ground = [via.at for via in layout.board.vias if re.fullmatch(rules.ground, via.net)]
    places: dict[Role, list[Point]] = defaultdict(list)
    for role, net in nets.items():
        for number, via in enumerate(net.vias):
            if len(_used(net, number, via)) > 1 and min((math.dist(via.at, at) for at in ground), default=math.inf) > rules.return_via_mm:
                places[role].append(via.at)
    return _list(layout, "warning", "NO_RETURN_VIA", f"changes layer with no ground via within {rules.return_via_mm:g} mm",
                 dict(places))


def _zones(layout: Layout, nets: dict[Role, Net], rules: Rules) -> list[Finding]:
    filled = {role: [layout.balls[layout.interface.balls[role]].at] for role in nets if layout.net(role) in layout.board.zone_nets}
    return _list(layout, "warning", "ZONE", "has a copper zone, which is not counted", filled)
