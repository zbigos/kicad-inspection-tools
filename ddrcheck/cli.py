"""Command line. Exit codes, like ballout's: 0 = no errors, 1 = errors found, 2 = could not check."""
import argparse
import json
import sys
from pathlib import Path

from . import report, wiring
from . import rules as rules_file
from .board import load
from .check import check
from .model import Layout
from .pinout import interfaces, read_delays


def _pinout(path: Path) -> Path:
    """pinout.csv itself, or the folder that ballout wrote."""
    return path / "pinout.csv" if path.is_dir() else path


def cmd_check(args: argparse.Namespace) -> int:
    pinout = _pinout(args.pinout)
    delays_file = args.delays or pinout.with_name("delays.csv")
    delays = read_delays(delays_file) if args.delays or delays_file.exists() else {}
    rules, board = rules_file.load(args.rules), load(args.board)
    results = [check(board, interface, delays, rules) for interface in interfaces(pinout)]
    if args.out:
        from .render import draw                 # matplotlib is slow to import
        from .render_delays import draw_all
        for result in results:
            folder = args.out / result.layout.interface.name
            folder.mkdir(parents=True, exist_ok=True)
            report.write_skews(result, folder / "skews.csv")
            report.write_report(result, args.board.name, folder / "report.md")
            report.write_json(result, args.board, folder / "check.json")
            draw(result, folder / "map.png")
            draw_all(result, folder)
    ok = not any(result.errors for result in results)
    if args.json:
        print(json.dumps(dict(ok=ok, interfaces=[report.summary(result) for result in results]), indent=1))
    else:
        print("\n\n".join(report.text(result) for result in results))
        if args.out:
            print(f"wrote {args.out}/")
    return 0 if ok else 1


def cmd_sync(args: argparse.Namespace) -> int:
    pinout, board = _pinout(args.pinout), load(args.board)
    balls: dict[str, str] = {}
    for interface in interfaces(pinout):
        balls |= wiring.as_built(Layout.find(board, interface))
    changed = wiring.write_pinout(pinout, balls, args.out)
    if args.json:
        print(json.dumps(dict(out=str(args.out), changed=[dict(port=p, old=a, new=b) for p, a, b in changed]), indent=1))
        return 0
    for port, old, new in changed:
        print(f"{port}: {old} -> {new}")
    print(f"wrote {args.out} ({len(changed)} change(s)). Now let ballout judge it:\n"
          f"  ballout check spec.yaml {args.out}\n  ballout render spec.yaml {args.out} -o {args.out.parent}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ddrcheck", description="Check the DRAM routing of a KiCad board against a ballout "
                                 "pinout. Exit codes: 0 no errors, 1 errors found, 2 could not check.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, help in (("check", cmd_check, "check swaps, routing and skew"),
                           ("sync", cmd_sync, "write the pinout as the board is wired, after swaps in layout")):
        p = sub.add_parser(name, help=help)
        p.add_argument("board", type=Path, help=".kicad_pcb")
        p.add_argument("pinout", type=Path, help="ballout's output folder, or a pinout.csv")
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(fn=fn)
    p = sub.choices["check"]
    p.add_argument("--rules", type=Path, help="limits and board facts, see docs/rules.md")
    p.add_argument("--delays", type=Path, help="package delays, if not in delays.csv next to the pinout")
    p.add_argument("-o", "--out", type=Path, help="also write report.md, skews.csv, check.json and map.png here")
    sub.choices["sync"].add_argument("-o", "--out", type=Path, required=True, help="the pinout.csv to write")
    args = ap.parse_args(argv)
    try:
        return int(args.fn(args))
    except (ValueError, OSError) as e:
        print(json.dumps(dict(ok=False, error=str(e))) if args.json else f"error: {e}",
              file=sys.stdout if args.json else sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
