"""Pin swaps, and writing the pinout back."""
import pytest

from ddrcheck import board
from ddrcheck.board import Board, Pad
from ddrcheck.cli import main
from ddrcheck.model import Layout
from ddrcheck.names import pin_role, port_role
from ddrcheck.pinout import Interface, interfaces
from ddrcheck.wiring import as_built, check
from helpers import PINOUT, found, judge, make_board, text


def swap(a, b):
    plan = make_board.planned()
    return {a: plan[b], b: plan[a]}


def test_the_planned_board_is_clean(tmp_path):
    result = judge(tmp_path, text())
    assert result.findings == [] and len(result.arrivals) == 22 + 2 * 28


def test_dq_bits_and_whole_bytes_may_be_swapped(tmp_path):
    assert judge(tmp_path, text(swap("ddr3_dq[1]", "ddr3_dq[6]"))).findings == []
    plan = make_board.planned()
    bytes_swapped = {f"ddr3_{name}": plan[f"ddr3_{other}"] for a, b in ((0, 1), (1, 0)) for name, other in
                     [(f"{n}[{a}]", f"{n}[{b}]") for n in ("dqs_p", "dqs_n", "dm")]
                     + [(f"dq[{8 * a + i}]", f"dq[{8 * b + i}]") for i in range(8)]}
    assert not [f for f in judge(tmp_path, text(bytes_swapped)).findings if f.level == "error"]


@pytest.mark.parametrize("a, b, rule", [
    ("ddr3_addr[3]", "ddr3_addr[4]", "SHARED_SWAP"), ("ddr3_ck_p[0]", "ddr3_ck_n[0]", "SHARED_SWAP"),
    ("ddr3_dqs_p[0]", "ddr3_dqs_n[0]", "BYTE_SWAP"), ("ddr3_dq[2]", "ddr3_dm[0]", "BYTE_SWAP"),
    ("ddr3_dq[2]", "ddr3_dq[10]", "BYTE_SWAP")])
def test_other_swaps_are_errors(tmp_path, a, b, rule):
    findings = judge(tmp_path, text(swap(a, b))).findings
    assert {f.rule for f in findings if f.level == "error"} == {rule}
    assert {a, b} == {port for f in findings for port in f.ports}


def test_timing_uses_the_real_clock_when_the_pinout_is_wrong(tmp_path):
    findings = found(judge(tmp_path, text(swap("ddr3_ck_p[0]", "ddr3_addr[4]"))))
    assert set(findings) == {"SHARED_SWAP"}


def test_sync_writes_what_the_board_has(tmp_path, capsys):
    path = tmp_path / "board.kicad_pcb"
    path.write_text(text(swap("ddr3_addr[3]", "ddr3_addr[4]") | swap("ddr3_dq[2]", "ddr3_dm[0]") | swap("ddr3_dq[1]", "ddr3_dq[6]")))
    new = tmp_path / "new/pinout.csv"
    assert main(["sync", str(path), str(PINOUT), "-o", str(new)]) == 0
    plan, synced = (interfaces(p)[0] for p in (PINOUT / "pinout.csv", new))
    changed = {plan.ports[role] for role in plan.ports if plan.balls[role] != synced.balls[role]}
    assert changed == {"ddr3_addr[3]", "ddr3_addr[4]", "ddr3_dq[2]", "ddr3_dm[0]"}        # dq 1 and 6 were fine as they were
    assert check(Layout.find(board.load(path), synced)) == []
    assert new.read_text().count("\n") == (PINOUT / "pinout.csv").read_text().count("\n")
    assert "ballout check" in capsys.readouterr().out


def test_ballout_accepts_the_synced_pinout(tmp_path):
    outputs = pytest.importorskip("ballout.outputs")
    path, new = tmp_path / "board.kicad_pcb", tmp_path / "pinout.csv"
    path.write_text(text(swap("ddr3_addr[3]", "ddr3_addr[4]")))
    assert main(["sync", str(path), str(PINOUT), "-o", str(new)]) == 0
    assert outputs.read_pinout(new)["ddr3_addr[3]"] == make_board.planned()["ddr3_addr[4]"]


def x16(edit=None):
    """One x16 DDR4 chip on two bytes. `edit` changes {DRAM pin: ball}."""
    pins = {f"DQ{i}": f"D{i}" for i in range(16)} | {"LDQS_t": "S0", "LDQS_c": "S1", "UDQS_t": "S2", "UDQS_c": "S3",
            "LDM_n/LDBI_n": "M0", "UDM_n/UDBI_n": "M1", "CK_t": "K0", "CK_c": "K1", "ACT_n": "C0", "WE_n/A14": "C1"}
    ports = {f"m_dq[{i}]": f"D{i}" for i in range(16)} | {"m_dqs_t[0]": "S0", "m_dqs_c[0]": "S1", "m_dqs_t[1]": "S2",
             "m_dqs_c[1]": "S3", "m_dm_dbi_n[0]": "M0", "m_dm_dbi_n[1]": "M1", "m_ck_t[0]": "K0", "m_ck_c[0]": "K1",
             "m_act_n": "C0", "m_adr[14]": "C1"}
    pins |= edit or {}
    interface = Interface("m")
    for port, ball in ports.items():
        role = port_role(port)[1]
        interface.ports[role], interface.balls[role] = port, ball

    def pad(ref, number, net, function):
        return Pad(ref, number, net, function, (0, 0), (1, 1), 0, "circle", frozenset({"F.Cu"}))
    pads = [pad("U1", ball, ball, "") for ball in ports.values()] + [pad("U2", pin, ball, pin) for pin, ball in pins.items()]
    return Layout.find(Board(pads=[*pads, pad("U2", "ZQ", "", "ZQ")]), interface)


def test_x16_ddr4():
    layout = x16()
    assert layout.interface.ddr4 and check(layout) == [] and (layout.home(0), layout.home(1)) == (("U2", 0), ("U2", 1))
    across = x16({"DQ1": "D9", "DQ9": "D1"})
    assert {f.rule for f in check(across)} == {"BYTE_SWAP"}
    built = as_built(across)
    assert built["m_dq[1]"] == "D9" and built["m_dq[9]"] == "D1" and built["m_adr[14]"] == "C1"


@pytest.mark.parametrize("name, role", [
    ("DQ3", ("DQ", 0, 3)), ("DQ11", ("DQ", 1, 3)), ("DQU3", ("DQ", 1, 3)), ("DQSL_t", ("DQS_P", 0)), ("DQS#", ("DQS_N", 0)),
    ("~{UDQS}", ("DQS_N", 1)), ("LDQS_c", ("DQS_N", 0)), ("DM/TDQS", ("DM", 0)), ("DM_n/DBI_n/TDQS_t", ("DM", 0)),
    ("NF/TDQS#", None), ("A10/AP", ("A", 10)), ("A12/BC#", ("A", 12)), ("WE_n/A14", ("A", 14)), ("WE#", ("WE_N",)),
    ("~{CK}", ("CK_N",)), ("CK_t", ("CK_P",)), ("BG0", ("BG", 0)), ("RESET#", ("RESET_N",)), ("ZQ", ("ZQ",)), ("VDDQ", None)])
def test_pin_names(name, role):
    assert pin_role(name) == role


@pytest.mark.parametrize("port, role", [
    ("ddr4_dqs_c[2]", ("ddr4", ("DQS_N", 2))), ("ch0_ddr3_dq[11]", ("ch0_ddr3", ("DQ", 1, 3))), ("m_dm_dbi_n[1]", ("m", ("DM", 1))),
    ("ddr4_adr[16]", ("ddr4", ("A", 16))), ("ddr4_act_n", ("ddr4", ("ACT_N",))), ("uart_tx", None), ("ddr3_sys_clk_p", None)])
def test_port_names(port, role):
    assert port_role(port) == role
