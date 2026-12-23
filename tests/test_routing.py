"""One test per rule that breaks it, and the lengths."""
import math

import matplotlib.pyplot as plt
import pytest

from ddrcheck.board import Layer
from ddrcheck.path import Step, in_columns
from ddrcheck.render_delays import draw_all
from helpers import add, drop, found, judge, net, text


def segment(number, layer, a, b, width=0.1):
    return f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {width}) (layer "{layer}") (net {number}))'


@pytest.fixture(scope="module")
def clean():
    return text()


def row(board_text, port):
    """The y of a net in the example."""
    number = net(board_text, port)
    line = next(line for line in board_text.split("\n") if line.startswith("  (segment (start 0 ") and f"(net {number}))" in line)
    return float(line.split(")")[0].split()[-1])


def test_lengths_and_vias(tmp_path, clean):
    result = judge(tmp_path, clean)
    ck = next(a for a in result.arrivals if a.port == "ddr3_ck_p[0]" and a.chip == "U3")
    speed = result.speed
    assert ck.route.vias == 2 and ck.route.layers == ["F.Cu", "In2.Cu"]
    down = speed.between("F.Cu", "In2.Cu")
    assert down == pytest.approx(0.035 / 2 + 0.1 + 0.035 + 0.2 + 0.035 / 2)
    tracks = 1.7 * speed.ps_per_mm["F.Cu"] + (ck.route.mm - 1.7) * speed.ps_per_mm["In2.Cu"]
    assert ck.route.ps == pytest.approx(tracks + 2 * down * speed.via_ps_per_mm)
    assert ck.ps == pytest.approx(ck.route.ps + ck.package_ps) and ck.package_ps > 100


def test_every_step_of_a_path(tmp_path, clean):
    """Package, track, via, track, via: with what each adds, and what is left over of the vias."""
    result = judge(tmp_path, clean)
    for port, inner, deep, stub in (("ddr3_ck_p[0]", "In2.Cu", 0.37, 0.605), ("ddr3_ba[0]", "In4.Cu", 0.84, 0.135)):
        a = next(a for a in result.arrivals if a.port == port and a.chip == "U3")
        assert [(s.kind, s.layer, s.to) for s in a.path] == [("track", "F.Cu", "F.Cu"), ("via", "F.Cu", inner), ("track", inner, inner),
                                                             ("via", inner, "F.Cu"), ("track", "F.Cu", "F.Cu")]
        assert a.package_ps + sum(step.ps for step in a.path) == pytest.approx(a.ps)
        vias = a.path[1::2]
        assert [v.mm for v in vias] == [pytest.approx(deep)] * 2 and [v.stub_mm for v in vias] == [pytest.approx(stub)] * 2
        assert vias[0].ps == pytest.approx(deep * result.speed.via_ps_per_mm)


def test_more_layer_changes(tmp_path, clean):
    """One net hops In4, In2, B, In4 through vias from top to bottom, another In4, In2, In4 through buried ones."""
    board_text = clean
    for port, hops in (("ddr3_ba[0]", ["In2.Cu", "B.Cu"]), ("ddr3_ba[1]", ["In2.Cu"])):
        number, y = net(clean, port), row(clean, port)
        ends = '"F.Cu" "B.Cu"' if len(hops) == 2 else '"In2.Cu" "In4.Cu"'
        stops = [25 + n for n in range(len(hops) + 1)]
        board_text = add(drop(board_text, "segment", port, lambda line: "(start 25 " in line), "\n".join(
            [f"  (via (at {x} {y}) (size 0.3) (drill 0.15) (layers {ends}) (net {number}))" for x in stops]
            + [segment(number, layer, (x, y), (x + 1, y)) for x, layer in zip(stops, hops)]
            + [segment(number, "In4.Cu", (stops[-1], y), (50, y))]))
    result = judge(tmp_path, board_text)
    found_paths = {a.port: a for a in result.arrivals if a.chip == "U3"}
    three, buried = found_paths["ddr3_ba[0]"], found_paths["ddr3_ba[1]"]
    assert [s.to for s in three.path if s.kind == "via"] == ["In4.Cu", "In2.Cu", "B.Cu", "In4.Cu", "F.Cu"]
    assert [s.unused for s in buried.path if s.kind == "via"][1:3] == [(0, 0)] * 2
    assert three.path[3].unused == (pytest.approx(0.37), pytest.approx(0.135))
    for a in (three, buried):
        assert sum(step.ps for step in a.path) == pytest.approx(a.route.ps)
    draw_all(result, tmp_path)
    (tmp_path / "plain").mkdir()
    draw_all(judge(tmp_path, clean), tmp_path / "plain")
    plain, hopping = (plt.imread(folder / "delays_address_U3.png").shape for folder in (tmp_path / "plain", tmp_path))
    assert hopping[0] > plain[0] and hopping[1] > plain[1]       # more side views, and more columns


def test_vias_right_at_a_ball_leave_a_gap():
    a, b = Step("via", "F.Cu", "B.Cu", 1, 7), Step("via", "B.Cu", "F.Cu", 1, 7)
    track, nothing = Step("track", "B.Cu", "B.Cu", 5, 30), Step("track", "F.Cu", "F.Cu", 0.001, 0.006)
    assert in_columns([nothing, a, track, b]) == [None, a, track, b]
    assert in_columns([track, a, b]) == [track, a, None, b]


def test_signal_speed(tmp_path, clean):
    speed = judge(tmp_path, clean).speed
    assert speed.ps_per_mm["In2.Cu"] == pytest.approx(3.33564 * math.sqrt(4.2))
    assert 5.5 < speed.ps_per_mm["F.Cu"] < 6.0


def test_skew(tmp_path):
    findings = found(judge(tmp_path, text(detour={"ddr3_dq[5]": 2, "ddr3_dqs_p[1]": 1, "ddr3_addr[7]": -5})))
    assert findings["DQ_SKEW"].ports == ("ddr3_dq[5]",) and findings["PAIR_SKEW"].ports == ("ddr3_dqs_p[1]", "ddr3_dqs_n[1]")
    assert findings["ADDR_SKEW"].ports == ("ddr3_addr[7]",)


def test_clock_before_strobe(tmp_path):
    ck = {"ddr3_ck_p[0]": -10, "ddr3_ck_n[0]": -10}
    assert found(judge(tmp_path, text(detour=ck)))["CK_DQS"].level == "warning"
    late = {f"ddr3_dqs_{end}[0]": 40 for end in "pn"}
    assert found(judge(tmp_path, text(detour=late)))["CK_DQS"].level == "error"


def test_limits_can_be_changed(tmp_path):
    board_text = text(detour={"ddr3_dq[5]": 0.5})
    assert judge(tmp_path, board_text).findings == []
    assert "DQ_SKEW" in found(judge(tmp_path, board_text, limits={"dq_dqs": 2}))


def test_unrouted_and_unconnected(tmp_path, clean):
    assert found(judge(tmp_path, drop(clean, "segment", "ddr3_dq[3]")))["UNROUTED"].ports == ("ddr3_dq[3]",)
    first = drop(clean, "segment", "ddr3_addr[2]", lambda line: "(start 0 " in line)
    finding = found(judge(tmp_path, first))["UNCONNECTED"]
    assert finding.ports == ("ddr3_addr[2]",) and "2 pieces" in finding.message


def test_loose_copper_and_loops(tmp_path, clean):
    number, y = net(clean, "ddr3_dq[3]"), row(clean, "ddr3_dq[3]")
    dead = add(clean, segment(number, "F.Cu", (26, y + 0.5), (28, y + 0.5)))
    assert set(found(judge(tmp_path, dead))) == {"DEAD_COPPER"}
    spur = add(clean, segment(number, "F.Cu", (26, y), (26, y + 0.7)))
    assert found(judge(tmp_path, spur))["DANGLING"].at == ((26.0, y + 0.7),)
    loop = add(spur, segment(number, "F.Cu", (26, y + 0.7), (28, y)))
    assert set(found(judge(tmp_path, loop))) == {"LOOP"}


def test_a_track_may_end_anywhere_inside_a_pad(tmp_path, clean):
    number, y = net(clean, "ddr3_dq[3]"), row(clean, "ddr3_dq[3]")
    cut = clean.replace(f"(end 30 {y:g}) (width 0.1) (layer \"F.Cu\") (net {number})", f"(end 29.85 {y + 0.08:g}) (width 0.1) (layer \"F.Cu\") (net {number})")
    assert cut != clean and judge(tmp_path, cut).findings == []


def test_fly_by_stubs(tmp_path, clean):
    y, number = row(clean, "ddr3_ba[1]"), net(clean, "ddr3_ba[1]")
    stub = add(drop(clean, "via", "ddr3_ba[1]", lambda line: "(at 44.3 " in line),
               f'  (via (at 41 {y}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net {number}))\n'
               f'  (via (at 41 {y + 0.5}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net {net(clean, "GND")}))\n'
               + segment(number, "F.Cu", (41, y), (45, y)))
    assert found(judge(tmp_path, stub))["FLY_BY_STUB"].ports == ("ddr3_ba[1]",)


def test_order_of_the_chips(tmp_path, clean):
    """One net goes to U3 first and comes back to U2 on the bottom layer."""
    y, number = row(clean, "ddr3_ba[1]"), net(clean, "ddr3_ba[1]")
    cut = drop(clean, "segment", "ddr3_ba[1]", lambda line: "(start 25 " in line or "(start 50 " in line)
    back = add(cut, "\n".join([
        segment(number, "In4.Cu", (25, y), (25, y + 0.3)), segment(number, "In4.Cu", (25, y + 0.3), (44.3, y + 0.3)),
        segment(number, "In4.Cu", (44.3, y + 0.3), (44.3, y)), segment(number, "B.Cu", (44.3, y), (29.3, y)),
        segment(number, "F.Cu", (30, y), (30, y - 0.4)), segment(number, "F.Cu", (30, y - 0.4), (51, y - 0.4)),
        segment(number, "F.Cu", (51, y - 0.4), (51, y))]))
    assert found(judge(tmp_path, back))["FLY_BY_ORDER"].ports == ("ddr3_ba[1]",)


def test_termination(tmp_path, clean):
    number, other = net(clean, "ddr3_odt[0]"), net(clean, "GND")
    pad = f'(net {number} "ddr3_odt[0]") (pinfunction ""))\n  )'
    parts = clean.split(pad)
    grounded = pad.replace(f'{number} "ddr3_odt[0]"', f'{other} "GND"').join([pad.join(parts[:-1]), parts[-1]])
    assert found(judge(tmp_path, grounded))["NO_TERMINATION"].ports == ("ddr3_odt[0]",)


def test_vias(tmp_path, clean):
    assert "up to 0.60 mm" in found(judge(tmp_path, clean, via_stub_mm=0.1))["VIA_STUB"].message
    no_ground = drop(clean, "via", "GND")
    finding = found(judge(tmp_path, no_ground))["NO_RETURN_VIA"]
    assert len(finding.ports) == 28 and finding.level == "warning"
    assert "NO_RETURN_VIA" in found(judge(tmp_path, clean, ground="VSS"))


def test_bytes_stay_together(tmp_path, clean):
    number, y = net(clean, "ddr3_dq[3]"), row(clean, "ddr3_dq[3]")
    moved = clean.replace(f'(start 24 {y:g}) (end 30 {y:g}) (width 0.1) (layer "F.Cu") (net {number})',
                          f'(start 24 {y:g}) (end 30 {y:g}) (width 0.1) (layer "In2.Cu") (net {number})')
    vias = "".join(f'  (via (at {x} {y}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net {number}))\n' for x in (24, 30))
    findings = found(judge(tmp_path, add(moved, vias)))
    assert findings["BYTE_LAYERS"].ports == findings["BYTE_VIAS"].ports == ("ddr3_dq[3]",)


def test_layers_widths_and_zones(tmp_path, clean):
    assert len(found(judge(tmp_path, clean, layers=["F.Cu"]))["LAYER"].ports) == 28
    widths = found(judge(tmp_path, clean, widths={"F.Cu": {"single": 0.1, "pair": 0.12}}))
    assert set(widths["WIDTH"].ports) == {f"ddr3_{pair}" for pair in ("dqs_p[0]", "dqs_n[0]", "dqs_p[1]", "dqs_n[1]", "ck_p[0]", "ck_n[0]")}
    assert not judge(tmp_path, clean, widths={"F.Cu": {"single": 0.1, "pair": 0.12}}, neck_mm=60).findings
    zone = f'  (zone (net {net(clean, "ddr3_dq[3]")}) (net_name "ddr3_dq[3]") (layer "F.Cu"))'
    assert found(judge(tmp_path, add(clean, zone)))["ZONE"].ports == ("ddr3_dq[3]",)


def test_a_board_without_stackup(tmp_path, clean):
    start = clean.index("  (setup")
    bare = clean[:start] + clean[clean.index("  (net 0"):]
    with pytest.raises(ValueError, match="no stackup"):
        judge(tmp_path, bare)
    speeds = {"F.Cu": 5.8, "In2.Cu": 6.84, "In4.Cu": 6.84}
    result = judge(tmp_path, bare, ps_per_mm=speeds)
    assert set(found(result)) <= {"NO_VIA_LENGTH", "ADDR_SKEW"}
    draw_all(result, tmp_path)                                   # nothing to show from the side, but the table still works
    assert len(list(tmp_path.glob("delays_*.png"))) == 4
    names = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
    layers = [layer for name, below in zip(names, (0.1, 0.2, 0.2, 0.2, 0.1, 0))
              for layer in (Layer(name, True, 0.035), Layer("d", False, below, 4.2))][:-1]
    assert judge(tmp_path, bare, stackup=layers).findings == []
