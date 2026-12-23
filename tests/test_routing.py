"""One test per rule that breaks it, and the lengths."""
import math

import pytest

from ddrcheck.board import Layer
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
    assert down == pytest.approx(0.035 / 2 + 0.1 + 0.035 + 0.4 + 0.035 / 2)
    tracks = 1 * speed.ps_per_mm["F.Cu"] + (ck.route.mm - 1) * speed.ps_per_mm["In2.Cu"]
    assert ck.route.ps == pytest.approx(tracks + 2 * down * speed.via_ps_per_mm)
    assert ck.ps == pytest.approx(ck.route.ps + ck.package_ps) and ck.package_ps > 100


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
    stub = add(drop(clean, "via", "ddr3_ba[1]", lambda line: "(at 45 " in line),
               f'  (via (at 41 {y}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net {number}))\n'
               f'  (via (at 41 {y + 0.5}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net {net(clean, "GND")}))\n'
               + segment(number, "F.Cu", (41, y), (45, y)))
    assert found(judge(tmp_path, stub))["FLY_BY_STUB"].ports == ("ddr3_ba[1]",)


def test_order_of_the_chips(tmp_path, clean):
    """One net goes to U3 first and comes back to U2 on the bottom layer."""
    y, number = row(clean, "ddr3_ba[1]"), net(clean, "ddr3_ba[1]")
    cut = drop(clean, "segment", "ddr3_ba[1]", lambda line: "(start 25 " in line or "(start 50 " in line)
    back = add(cut, "\n".join([
        segment(number, "In2.Cu", (25, y), (25, y + 0.3)), segment(number, "In2.Cu", (25, y + 0.3), (45, y + 0.3)),
        segment(number, "In2.Cu", (45, y + 0.3), (45, y)), segment(number, "B.Cu", (45, y), (30, y)),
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
    assert "VIA_STUB" in found(judge(tmp_path, clean, via_stub_mm=0.1))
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
    speeds = {"F.Cu": 5.8, "In2.Cu": 6.84}
    assert "NO_VIA_LENGTH" in found(judge(tmp_path, bare, ps_per_mm=speeds))
    layers = [Layer("F.Cu", True, 0.035), Layer("d", False, 0.1, 4.2), Layer("In1.Cu", True, 0.035), Layer("d", False, 0.4, 4.2),
              Layer("In2.Cu", True, 0.035), Layer("d", False, 0.1, 4.2), Layer("B.Cu", True, 0.035)]
    assert judge(tmp_path, bare, stackup=layers).findings == []
