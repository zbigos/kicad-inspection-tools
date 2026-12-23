# check.json

`ddrcheck check ... -o out` writes `out/<interface>/check.json`, for reports and scripts. `ddrcheck check --json` prints only
the findings.

Lengths are in mm, delays in ps, and places are KiCad's coordinates with y pointing down.

| Key | Holds |
|---|---|
| `format` | 1. It goes up when a key changes its meaning or is removed |
| `board` | name of the board file |
| `board_sha256` | checksum of the board file, to tell whether two results are of the same layout |
| `interface` | ballout's name for the memory interface |
| `type` | `ddr3` or `ddr4` |
| `ok` | true if there are no errors |
| `errors` | how many |
| `warnings` | how many |
| `fpga` | its reference on the board |
| `chips` | references of the DRAMs, in the order of the board file |
| `findings` | `level`, `rule`, `message`, `ports`, `balls`, and `at`: a list of places |
| `limits` | the skew limits that were used |
| `signals` | one entry for every signal at every chip, see below |
| `speed` | `ps_per_mm` of each layer, `via_ps_per_mm`, and `depth_mm` of each copper layer |
| `copper` | the DRAM nets: `tracks` (arcs as many short pieces), `vias` and `pads` |

A signal has:

| Field | Holds |
|---|---|
| port, net, ball, chip | the names on both sides |
| group | `byte 0`, `byte 1`, ... or `address` |
| package_ps, board_ps | delay inside the FPGA's package, and from there to the DRAM ball |
| skew_ps, limit_ps | to DQS for a byte and to CK for the address group. For P and N of a pair, half their distance. Empty for RESET |
| length_mm, vias | the way that was timed: length on each layer, and the number of layer changes |
| path | the same way step by step, from the FPGA ball to the DRAM ball, see below |

The steps of a `path` add up to `board_ps`. Each has `kind` (`track` or `via`), `layer`, `mm` and `ps`. A via also has `to`, the
layer where the signal leaves it, and `stub_mm`, the longer of its unused ends. A stub is no part of the delay.
