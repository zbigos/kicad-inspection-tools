"""What all checks work on: the board, an interface, and which part is what."""
from dataclasses import asdict, dataclass, field
from typing import Any

from .board import Board, Pad, Point
from .names import Role, pin_role
from .pinout import Interface


@dataclass(frozen=True)
class Finding:
    """The same fields as ballout's findings, plus the place on the board."""
    level: str                                   # error, warning
    rule: str
    message: str
    ports: tuple[str, ...] = ()
    balls: tuple[str, ...] = ()
    at: tuple[Point, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Chip:
    """One DRAM."""
    ref: str
    pads: dict[Role, Pad]
    by_net: dict[str, Role] = field(init=False)

    def __post_init__(self) -> None:
        self.by_net = {pad.net: role for role, pad in self.pads.items() if pad.net}

    @property
    def bytes(self) -> list[int]:
        return sorted({int(role[1]) for role in self.pads if role[0] == "DQ"})


@dataclass
class Layout:
    """An interface as it is on the board."""
    board: Board
    interface: Interface
    fpga: str
    balls: dict[str, Pad]                        # of the FPGA
    chips: dict[str, Chip]

    @classmethod
    def find(cls, board: Board, interface: Interface) -> "Layout":
        parts = board.parts()
        wanted = set(interface.balls.values())
        fpga = max(parts, key=lambda ref: (len(wanted & {pad.number for pad in parts[ref]}), len(parts[ref])), default="")
        balls = {pad.number: pad for pad in parts.get(fpga, [])}
        if not wanted & set(balls):
            raise ValueError(f"no part on the board has the balls of {interface.name}")
        nets = {balls[ball].net for ball in wanted if ball in balls}
        chips = {}
        for ref, pads in parts.items():
            named = {role: pad for pad in pads if (role := pin_role(pad.function))}
            if ref != fpga and ("ZQ",) in named and ("DQS_P", 0) in named and nets & {pad.net for pad in pads}:
                chips[ref] = Chip(ref, named)
        if not chips:
            raise ValueError(f"no DRAM is connected to {interface.name}. Chips are found by their pin names (ZQ, DQS), which "
                             "the board file only has after Update PCB from Schematic")
        return cls(board, interface, fpga, balls, chips)

    def net(self, role: Role) -> str:
        """The net on the ball that the pinout gives a role; empty if there is none."""
        pad = self.balls.get(self.interface.balls.get(role, ""))
        return pad.net if pad else ""

    def home(self, byte: int) -> tuple[str, int] | None:
        """(chip, its byte) that most signals of a byte go to."""
        votes: dict[tuple[str, int], int] = {}
        for role in self.interface.byte_roles(byte):
            for chip in self.chips.values():
                pin = chip.by_net.get(self.net(role))
                if pin and pin[0] in ("DQ", "DQS_P", "DQS_N", "DM"):
                    slot = chip.ref, int(pin[1])
                    votes[slot] = votes.get(slot, 0) + 1
        return max(votes, key=lambda slot: votes[slot]) if votes else None
