# Agent guide

`ddrcheck` compares the DDR3 or DDR4 routing of a KiCad board with the pinout that
[ballout](https://github.com/zbigos/xilinx-ballout-tools) planned. It reads files only: it needs neither KiCad nor ballout.

## Checking a board

1. **Find the inputs.** The `.kicad_pcb`, and ballout's output folder with `pinout.csv` and `delays.csv`. No
   `delays.csv`: see "Getting package delays" in ballout's AGENTS.md. Never estimate delays.
2. **Run `ddrcheck check board.kicad_pcb out/ -o checked`.** If it says there is no stackup, ask the user for the one from
   the board house and put it in a rules file (`docs/rules.md`). Never make one up.
3. **Fix `SHARED_SWAP`, `BYTE_SWAP` and `NOT_CONNECTED` first.** Ask which side is right:
   - pins were swapped on purpose in layout: run `ddrcheck sync`, then `ballout check` and `ballout render`. If
     ballout refuses the new pinout, the swap itself is not allowed and the board has to change.
   - the board is wrong: say which nets.
4. **Then the rest**, errors before warnings. Look at `map.png`: it has the numbers of the findings in `report.md`.
5. **Report** the errors, the largest skew of every group from `skews.csv`, and what is missing (`PACKAGE_DELAY`,
   `NO_VIA_LENGTH`). Skews without these are not final.

Never raise a limit to make an error go away. A limit may only change if the user or the memory's data sheet says so.

This does not replace KiCad's DRC (clearances, shorts) or a simulation (crosstalk, eye).

Exit codes: 0 no errors, 1 errors found, 2 could not check. `--json` has the same fields for a finding as ballout, plus `at`:
the places on the board, in mm.

## The code

In `ddrcheck/`:

| File | Holds |
|---|---|
| `cli.py`, `check.py` | the commands, and the order of the checks |
| `sexpr.py`, `board.py` | reading `.kicad_pcb` files |
| `names.py` | one vocabulary for ballout's ports and the pin names in DRAM symbols |
| `pinout.py`, `rules.py` | reading ballout's files and the rules file, and the default limits |
| `model.py` | findings, and which part is what |
| `wiring.py` | swaps, and `sync` |
| `speed.py`, `copper.py` | signal speed, and a net as a graph with its shortest routes |
| `topology.py`, `timing.py` | the rules on routing and on skew |
| `path.py` | a route as steps for people: track, via, track |
| `report.py`, `render.py`, `render_delays.py` | the files written: tables and JSON, the map, the delays |

- If the pinout is wrong, `check.py` goes on with the balls as wired. So the timing is that of the board, not of the mistake.
- `wiring.py` must accept everything AMD allows to be swapped and nothing else.
- `check.json` is read by other tools. Adding a key is fine; if one changes its meaning or goes, raise `format`.
- Every rule needs a test that breaks it and a line in `docs/rules.md`.
- A limit needs its AMD document next to it, in the code and in the docs.
- No Python file over 350 lines, tests and examples included: `tests/test_file_length.py` and CI fail on it; aim for 250. `mypy ddrcheck` and `pytest` have to pass.
- After changing the example, run `make_board.py` again and copy the map and `delays_address_U2.png` to `docs/img/`.
