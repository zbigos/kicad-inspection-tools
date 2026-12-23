# ddrcheck

Checks the DDR3 or DDR4 routing of a KiCad board against the pinout that
[ballout](https://github.com/zbigos/xilinx-ballout-tools) planned: pin swaps, connections, fly-by order, vias, and
length matching with the FPGA's package delays.

![Delay of every address signal, step by step](docs/img/delays.png)

*Where the delay of the address signals comes from. The tracks differ in length on purpose: they make up for the FPGA's package
and for how deep the vias go. Red outlines are the unused ends of the vias.*

![The example with two planted faults](docs/img/two_chips.png)

*The example board from above. 1: two address balls were swapped in layout. 2: a data line is 2 mm too long. It is made by a
script, with one net per row, and is not a layout to copy.*

**Jump to:** [quick start](#quick-start) · [with ballout](#with-ballout) · [what is checked](docs/rules.md) · [output](docs/output.md) ·
[package delays](#package-delays) · [limits](#limits)

## Quick start

Python 3.10 or newer. KiCad is not needed.

```console
$ pip install -e .
$ ddrcheck check examples/two_chips/board.kicad_pcb examples/two_chips/pinout -o out
error   SHARED_SWAP: 2 clock, address or command ball(s) do not match the board: ddr3_addr[3] (R2) goes to A4, ddr3_addr[4] (W2) goes to A3. ...
error   DQ_SKEW: byte 0 at U2: 1 signal(s) more than 5 ps from DQS: ddr3_dq[5] +11.6
ddr3: NOT OK, 2 error(s), 0 warning(s)
```

The first argument is the board, the second the folder that `ballout plan` or `ballout render` wrote. `-o` also writes, for
every memory interface:

| File | Holds |
|---|---|
| `map.png` | the DRAM copper, with the numbers of the findings |
| `delays_*.png` | for every byte and the address group, at every chip: package, tracks and vias of each signal, and the layers from the side |
| `report.md` | the findings, and the same delays as tables |
| `skews.csv` | the totals, for a spreadsheet |
| `check.json` | all of that and the DRAM copper, for other tools: [docs/output.md](docs/output.md) |

`--json` prints the findings for scripts and agents. The exit code is 0 without errors, 1 with errors, and 2 if the board
could not be checked.

The FPGA and the DRAMs are found by their pins, so net names and references do not matter. If the board has no stackup, or
you want tighter limits, add `--rules rules.yaml`: see [docs/rules.md](docs/rules.md).

## With ballout

`ballout` decides which ball does what. In layout, pins get swapped to untangle the routing, and then the XDC is wrong.
`sync` brings the two back together:

```bash
ballout plan spec.yaml -o out                         # 1. plan the pinout, draw the schematic, route the board
ddrcheck check board.kicad_pcb out                    # 2. what no longer matches?
ddrcheck sync board.kicad_pcb out -o new/pinout.csv   # 3. write the pinout as the board is wired
ballout check spec.yaml new/pinout.csv                # 4. is that still legal for the FPGA?
ballout render spec.yaml new/pinout.csv -o new        # 5. new XDC, ball map and delays
```

DQ bits swapped within a byte, and whole bytes swapped between chips, are fine as they are. `sync` leaves them alone.

## Package delays

The traces inside the FPGA's package differ by tens of picoseconds, and AMD wants them included. `ballout` writes them to
`delays.csv` when it has them, and that file is used by itself. Otherwise, give Vivado's export with `--delays`; ballout's
AGENTS.md says how to get it. Without them, the skews are those of the board alone, and a warning says so.

## Limits

- One rank, with x8 or x16 chips in a fly-by chain. No clamshell or DIMM.
- Zones on DRAM nets are not counted as copper.
- Pads other than round ones are taken as their rectangle.
- Clearances and shorts are for KiCad's DRC, crosstalk and eyes for a simulation such as
  [kicad-openEMS-tools](https://github.com/zbigos/kicad-openEMS-tools).
