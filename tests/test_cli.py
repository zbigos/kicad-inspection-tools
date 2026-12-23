"""The commands, the files they read and write, and the repo itself."""
import json
import re

import pytest

from ddrcheck import rules
from ddrcheck.cli import main
from ddrcheck.pinout import interfaces, read_delays
from helpers import EXAMPLE, PINOUT, ROOT, make_board, text


def test_example(tmp_path, capsys):
    assert main(["check", str(EXAMPLE / "board.kicad_pcb"), str(PINOUT), "-o", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "ddr3_addr[3] (R2) goes to A4" in out and "2 error(s), 0 warning(s)" in out
    pictures = {path.name for path in (tmp_path / "ddr3").glob("*.png") if path.stat().st_size > 10_000}
    assert pictures == {"map.png", "delays_byte0_U2.png", "delays_byte1_U3.png", "delays_address_U2.png", "delays_address_U3.png"}
    report = (tmp_path / "ddr3/report.md").read_text()
    assert "## Address at U3" in report and "too far" in report and "F.Cu to In4.Cu, 0.84 mm: 5.7 ps" in report
    assert all(f"({name})" in report for name in pictures - {"map.png"})
    skews = (tmp_path / "ddr3/skews.csv").read_text().splitlines()
    assert len(skews) == 1 + 22 + 2 * 28 and skews[0].startswith("group,chip,port")


def test_json_for_other_tools(tmp_path):
    main(["check", str(EXAMPLE / "board.kicad_pcb"), str(PINOUT), "-o", str(tmp_path)])
    data = json.loads((tmp_path / "ddr3/check.json").read_text())
    assert data["format"] == 1 and data["type"] == "ddr3" and data["limits"]["dq_dqs"] == 5
    dq5 = next(s for s in data["signals"] if s["port"] == "ddr3_dq[5]")
    assert dq5["group"] == "byte 0" and dq5["skew_ps"] == pytest.approx(11.6, abs=0.1) and set(dq5["length_mm"]) == {"F.Cu"}
    assert dq5["path"] == [dict(kind="track", layer="F.Cu", mm=pytest.approx(37, abs=0.1), ps=pytest.approx(dq5["board_ps"], abs=0.01))]
    ck = next(s for s in data["signals"] if s["port"] == "ddr3_ck_p[0]")
    assert ck["path"][1] == dict(kind="via", layer="F.Cu", to="In2.Cu", mm=0.37, ps=pytest.approx(2.53, abs=0.01), stub_mm=0.605)
    nets = {signal["net"] for signal in data["signals"]}
    assert {track["net"] for track in data["copper"]["tracks"]} == {pad["net"] for pad in data["copper"]["pads"]} == nets
    keys = set(re.findall(r"^\| `(\w+)`", (ROOT / "docs/output.md").read_text(), re.M))
    assert set(data) <= keys


def test_example_is_up_to_date():
    plan = make_board.planned()
    wired = {port: plan[make_board.SWAPPED.get(port, port)] for port in plan}
    detour = make_board.matched(wired)
    detour["ddr3_dq[5]"] += 2.0
    assert make_board.board(wired, detour) == (EXAMPLE / "board.kicad_pcb").read_text()


def test_json_and_exit_codes(tmp_path, capsys):
    board = tmp_path / "board.kicad_pcb"
    board.write_text(text())
    assert main(["check", str(board), str(PINOUT), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["interfaces"][0]["chips"] == ["U2", "U3"]
    assert main(["check", str(tmp_path / "none"), str(PINOUT), "--json"]) == 2
    assert not json.loads(capsys.readouterr().out)["ok"]


def test_without_package_delays(tmp_path, capsys):
    (tmp_path / "pinout.csv").write_text((PINOUT / "pinout.csv").read_text())
    assert main(["check", str(EXAMPLE / "board.kicad_pcb"), str(tmp_path)]) == 1
    assert "PACKAGE_DELAY: no package delays" in capsys.readouterr().out


def test_vivado_delays(tmp_path):
    path = tmp_path / "vivado.csv"
    path.write_text("# Part: xc7a100tfgg484-2\n\nPin Number,Min Trace Delay (ps),Max Trace Delay (ps)\nA1,10,12\nA2,,\n")
    assert read_delays(path) == {"A1": 11}
    path.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="neither"):
        read_delays(path)


def test_pinout_errors(tmp_path):
    path = tmp_path / "pinout.csv"
    for content, message in (("a,b\n1,2\n", "needs the columns"), ("port,ball\nx,A1\nx,A2\n", "listed twice"), ("port,ball\nled,A1\n", "no DRAM")):
        path.write_text(content)
        with pytest.raises(ValueError, match=message):
            interfaces(path)


def test_rules_file(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text("limits: {dq_dqs: 3, ck_dqs: [0, 900]}\nstackup: [{F.Cu: 0.035}, {er: 4.2, mm: 0.1}, {B.Cu: 0.035}]\n")
    loaded = rules.load(path)
    assert loaded.limits_for(False).dq_dqs == 3 and loaded.limits_for(False).addr_ck == 25 and loaded.limits_for(True).addr_ck == 8
    assert [layer.copper for layer in loaded.stackup] == [True, False, True]
    for text_, message in (("limit: {}", "unknown key limit"), ("limits: {dq: 1}", "unknown key dq"), ("stackup: [{mm: 1}]", "stackup entry"),
                           ("widths: {F.Cu: 0.1}", "single and pair"), ("- a", "expected keys")):
        path.write_text(text_)
        with pytest.raises(ValueError, match=message):
            rules.load(path)


def test_every_rule_is_documented():
    code = "".join((ROOT / f"ddrcheck/{name}.py").read_text() for name in ("check", "wiring", "topology", "timing"))
    used = set(re.findall(r'"(?:error|warning)", "([A-Z_]+)"|(?:layout|_limit|dq_dqs|addr_ck), "([A-Z_]+)"|level, "([A-Z_]+)"', code))
    names = {name for groups in used for name in groups if name}
    docs = (ROOT / "docs/rules.md").read_text()
    assert len(names) >= 23 and not [name for name in names if f"`{name}`" not in docs]
