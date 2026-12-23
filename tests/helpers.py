"""The example board, wired as planned or with faults."""
import importlib.util
import re
from pathlib import Path

from ddrcheck import board, rules
from ddrcheck.check import check
from ddrcheck.pinout import interfaces, read_delays

ROOT = Path(__file__).parents[1]
EXAMPLE = ROOT / "examples/two_chips"
PINOUT = EXAMPLE / "pinout"

spec = importlib.util.spec_from_file_location("make_board", EXAMPLE / "make_board.py")
make_board = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_board)


def text(wired=None, detour=None):
    """The board file. `wired` and `detour` change what is planned and matched: {port: ball} and {port: extra mm}."""
    ports = make_board.planned()
    ports |= wired or {}
    extra = make_board.matched(ports)
    for port, mm in (detour or {}).items():
        extra[port] += mm
    return make_board.board(ports, extra)


def net(board_text, port):
    return re.search(rf'\(net (\d+) "{re.escape(port)}"\)', board_text)[1]


def drop(board_text, kind, port, which=lambda line: True):
    """Without the lines of a kind (segment, via) of a net."""
    number = net(board_text, port)
    return "\n".join(line for line in board_text.split("\n")
                     if not (line.startswith(f"  ({kind} ") and line.endswith(f"(net {number}))") and which(line)))


def add(board_text, item):
    return board_text.rstrip()[:-1] + item + "\n)\n"


def judge(tmp_path, board_text, **rule_keys):
    path = tmp_path / "board.kicad_pcb"
    path.write_text(board_text)
    interface = interfaces(PINOUT / "pinout.csv")[0]
    return check(board.load(path), interface, read_delays(PINOUT / "delays.csv"), rules.Rules(**rule_keys))


def found(result):
    return {finding.rule: finding for finding in result.findings}
