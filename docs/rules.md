# Rules

## What is checked

| Rule | Level | Meaning |
|---|---|---|
| `NO_BALL` | error | the FPGA on the board does not have a ball of the pinout |
| `NOT_CONNECTED` | error | a ball that goes to no DRAM |
| `SHARED_SWAP` | error | clock, address, command or control on the wrong DRAM pin. These must be one to one |
| `CHIP_MISSED` | error | a shared signal that does not go to every DRAM |
| `BYTE_SWAP` | error | a signal of a byte on the wrong pin. DQ bits may be swapped within their byte, DQS and DM may not |
| `BYTE_CLASH` | error | two bytes on the same DRAM byte |
| `UNROUTED`, `UNCONNECTED` | error | no copper at all, or a net in several pieces |
| `FLY_BY_ORDER` | error | a shared signal that passes the chips in another order than the rest |
| `PAIR_SKEW` | error | P and N of DQS or CK too far apart |
| `DQ_SKEW` | error | DQ or DM too far from the DQS of its byte |
| `ADDR_SKEW` | error | address, command or control too far from CK, at each chip. RESET is not timed |
| `CK_DQS` | error or warning | CK arrives too early or too late after DQS, at each chip |
| `LAYER`, `WIDTH` | error | not as the rules file asks. Not checked without one |
| `PACKAGE_DELAY` | warning | package delays are missing, so the skews are not complete |
| `NO_VIA_LENGTH` | warning | there is no stackup, so vias are not timed |
| `BYTE_LAYERS`, `BYTE_VIAS` | warning | a signal of a byte on other layers, or with another number of vias, than its DQS |
| `NO_TERMINATION` | warning | a shared signal that goes to nothing but the FPGA and the DRAMs |
| `FLY_BY_STUB` | warning | too far from the fly-by line to a DRAM ball |
| `VIA_STUB` | warning | the unused end of a via is too long |
| `NO_RETURN_VIA` | warning | a layer change without a ground via nearby |
| `DEAD_COPPER`, `DANGLING`, `LOOP` | warning | copper that leads nowhere, or a net that is routed twice |
| `ZONE` | warning | a DRAM net with a zone, whose copper is not counted |

## Skew limits

In ps, with the package of the FPGA included:

| | DDR3, 7 series | DDR4, UltraScale |
|---|---|---|
| DQ and DM to DQS | ±5 | ±10 |
| P to N | 2 | 2 |
| Address, command and control to CK | ±25 | ±8 |
| CK after DQS | 0 to 1600, better 150 or more | -149 to 1796 |
| Source | UG586, DDR3 trace lengths | UG583, tables 2-17 and 2-18 |

P to N on 7 series is UG583's number; UG586 gives none. UG586 calls 8 ps the best target for address to CK, and lets the DQ
limit grow when the memory runs slower than the FPGA's maximum.

## The rules file

Optional, given with `--rules`. All keys are optional too:

| Key | Default | Meaning |
|---|---|---|
| `limits` | the table above | `dq_dqs`, `pair`, `addr_ck` in ps, and `ck_dqs`, `ck_dqs_advised` as `[from, to]` |
| `stackup` | | the layers from top to bottom, if the board file has none |
| `ps_per_mm` | from the stackup | signal speed per layer, such as `{F.Cu: 5.79}` |
| `layers` | any | layers that DRAM signals may use |
| `widths` | any | `{F.Cu: {single: 0.09, pair: 0.09}}`, in mm |
| `neck_mm` | 1 | narrower tracks are fine this close to an FPGA or DRAM ball |
| `ground` | `GND` | regular expression for the ground net |
| `stub_mm`, `via_stub_mm`, `return_via_mm` | 2, 1, 1 | limits of `FLY_BY_STUB`, `VIA_STUB` and `NO_RETURN_VIA` |

```yaml
limits: {dq_dqs: 2, addr_ck: 8}
stackup:
  - {F.Cu: 0.035}            # copper: thickness in mm
  - {mm: 0.071, er: 3.99}    # dielectric
  - {In1.Cu: 0.035}
  # and so on
```

## How delays are worked out

The shortest copper from the middle of the FPGA pad to the middle of the DRAM pad, plus the package delay of the ball. On
inner layers the speed follows from the dielectric constant. On outer layers part of the field is in air (Hammerstad's
formula, with the width most of the DRAM tracks have there). Vias count from the middle of one copper layer to the middle of
the other. The package of the DRAM is not counted, as AMD asks.

Meanders count at their full length, although real ones are a little faster.
