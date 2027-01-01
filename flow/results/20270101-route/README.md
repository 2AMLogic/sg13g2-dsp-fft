# dsp_chain place and route: floorplan record and first route submission, 2027-01-01 UTC

**There is no routed `dsp_chain` yet.** This record holds the floorplan and
power-delivery stage on the [mapped netlist](../20270101/README.md), a
harness check of the later steps on a small netlist, and the reference of
the full route submitted to the batch fleet. Routed timing, routed area and
the artifact hashes for #20 and #21 are open.

Both local runs used [`route.py`](../../route.py) at commit
`c49beef9a40ef0ef59a866c2085c49ab66027988`, klt
`0a912b9a152e0dcf5902f8574f8946d224d39102`, OpenROAD `26Q3-1510-g6cb3f2b704`
from the container image
`openroad/orfs@sha256:bb7f31697fb8466ab61852fc796376cc16d9df38f762ccb733218b8a5e55824b`,
and the IHP-Open-PDK `e73adb4045731ddec21634146d536380057f6a26` views whose
SHA-256 hashes are in each `summary.json`. The
[flow guide](../../README.md#place-route-and-time-dsp_chain) describes the
runner, the grid and the gates.

## Floorplan and power delivery on the mapped netlist

```sh
PATH="$PWD/flow/build/klt-env/bin:$PATH" python3 flow/route.py flow/build/floorplan --stage floorplan --threads 1
```

The run downloaded the PDK views and took 65 s. Its
[request](floorplan/par.json), [response](floorplan/par-response.json),
[summary](floorplan/summary.json), [row script](floorplan/rows.tcl),
[row DEF](floorplan/rows.def) and [klt warnings](floorplan/par-stderr.log)
are recorded. All eight floorplan gates passed.

| Item | Value |
|---|---|
| Netlist SHA-256 | `4a9e832eef8acb2c8d95a768c201919c8bf304565ddd0499fe4a65f0d1352804` |
| Request SHA-256 | `1c3d208eb81c83f6921826e67e97b8b1008d0ea2247897907f097c80f6c51722` |
| Row DEF SHA-256 | `ad4e442dc4ca677b54f971b0237c519bb7e562e221c005358317c94026cdabd8` |
| `status`, `stage_reached` | `ok`, `floorplan` |
| Die | 2,681.28 × 2,698.92 µm, 7,236,560 µm² |
| Core bounding box | (10.08, 11.34) to (2,671.20, 2,687.58) µm, 7,121,796 µm² |
| Rows after the SRAM cut | 786 segments, 3,824,298 sites |
| Mapped standard-cell area | 2,901,942.33 µm² |
| SRAM footprint | 2 × 70,849.89 = 141,699.79 µm² |
| `utilization_pct`, cells and SRAMs over the core | 42.74 |
| `power.pdn`, `power.global_connect`, `power.tapless` | `true` |
| `power.tapcell_master` | `null` |
| `power.unconnected_supplies.count`, `power.crossed_supplies.count` | 0, 0 |
| SRAM signal pins off the routing tracks | 0 of 266 per bank |

These are floorplan values. The placed standard-cell area and the placement
utilization after buffering and clock-tree synthesis need the route.

klt writes no DEF at this stage, so `power.placed.status` is `unknown` and
`power.macro_pg_pins.status` is `unmeasured` here. Only a routed run can
report them.

### Supply wiring in the floorplan database

OpenROAD wrote the floorplan database as DEF for the two checks below.
Three runs gave the same bytes, SHA-256
`63b6af85fd94a33cfb0e5cf773660f1147f0b9e2829adc85e57dffa8125a31db`.

```sh
cd flow/build/floorplan
printf 'read_db par/dsp_chain_floorplan.odb\nwrite_def floorplan.def\n' > dumpdef.tcl
openroad -no_init -exit dumpdef.tcl
cd ../../..
python3 flow/sram_power.py flow/build/floorplan/floorplan.def \
    flow/build/floorplan/pdk/ihp-sg13g2/libs.ref/sg13g2_sram/lef/RM_IHPSG13_1P_256x48_c2_bm_bist.lef
```

`SPECIALNETS` binds `VDD`, `VDD!` and `VDDARRAY!` to `VDD`, and `VSS` and
`VSS!` to `VSS`. The [counts](floorplan/special-nets.json) are:

| Supply | Metal1 rails | Metal4 straps | Metal5 straps | TopMetal1 straps | TopMetal2 straps |
|---|---:|---:|---:|---:|---:|
| VDD | 392 | 35 | 71 | 35 | 36 |
| VSS | 395 | 36 | 71 | 36 | 36 |

| Supply | Via1, Via2 and Via3 each | Via4 | TopVia1 | TopVia2 |
|---|---:|---:|---:|---:|
| VDD | 12,067 | 2,737 | 2,485 | 1,260 |
| VSS | 12,440 | 2,908 | 2,556 | 1,296 |

The [pin audit](floorplan/sram-power.json) found every Metal4 figure of
all six SRAM supply pins overlapped by a Via4 pad of its own net, and none
by the other supply. Both banks give the same numbers.

| Pin | Net | Metal4 figures | Reached | Via4 contacts | Contacts from the other supply |
|---|---|---:|---:|---:|---:|
| `VDD!` | VDD | 52 | 52 | 60 | 0 |
| `VDDARRAY!` | VDD | 48 | 48 | 96 | 0 |
| `VSS!` | VSS | 52 | 52 | 208 | 0 |

The 48 lower `VDD!` figures each have one contact. The
[open control](floorplan/sram-power-open.json) removes the 96 DEF lines
that land on bank 0's `VDDARRAY!`. The audit then reaches 0 of its 48
figures and exits 1.

This is geometry in the floorplan database. The routed DEF has to pass the
same audit, and continuity to the supplies is the LVS and ERC check in #20.

## Control: the same grid without the pre-cut rows

The harness netlist of `flow/smoke_netlist.py` was floorplanned at the pinned
klt with `floorplan.method: "explicit"` in place of the row DEF, on the same
die and core with the same SRAM placement and straps
([request](rows-control/par.json), [response](rows-control/par-response.json)).
klt returned `status: "ok"`. OpenROAD wrote each floorplan database as DEF and
[`rails.py`](rows-control/rails.py) counted its rows and Metal1 rails against
the two SRAM footprints:

```sh
python3 flow/results/20270101-route/rows-control/rails.py floorplan.def \
    690.24,2555.28,1286.72,2674.06 1394.88,2555.28,1991.36,2674.06
```

| Floorplan | Rows | Metal1 rails | Rails through an SRAM | Rails on an SRAM edge only |
|---|---:|---:|---:|---:|
| Explicit, rows not cut ([counts](rows-control/rails.json)) | 708 | 709 | 31 | 1 |
| Row DEF of this flow ([counts](floorplan/rails.json)) | 786 | 787 | 0 | 0 |

Each of the 31 rails is one segment across the core and crosses both SRAMs.
klt `d9833701` of 2027-01-01 wrote the same bytes for the explicit floorplan
(SHA-256 `47d493b367d8e2283e415363449a1f31cb446c4e895958393ccc8069c861b4e6`).
klt does not cut rows on a library without a tapcell
([klayout-tools#12517](https://github.com/2AMLogic/klayout-tools/issues/12517)),
so this flow keeps the row DEF.

## Harness check of the route, merge, audit and timing steps

The full route takes hours, so a 43-flop `dsp_chain` with both SRAM banks
exercised every later step on the same die and grid. **Its numbers are not
design evidence.** The netlist SHA-256 is
`83121c20804c55fe411ef5d526f81ba0b3ed50cc6c9758866771a8ea86c03374`.

```sh
python3 flow/smoke_netlist.py flow/build/smoke.v
PATH="$PWD/flow/build/klt-env/bin:$PATH" python3 flow/route.py flow/build/smoke --threads 2 --netlist flow/build/smoke.v
```

The [summary](harness/summary.json), [request](harness/par.json),
[response](harness/par-response.json), [merge report](harness/merge-sram.log),
[supply audit](harness/sram-power.json) and the three
[timing logs](harness/timing) are recorded. The runner exited 1 because two
gates failed, as it must.

| Step | Result |
|---|---|
| klt | `status: "ok"`, `stage_reached: "route"` |
| Detailed route | 490, 96, 97, 9, then 0 violations over five iterations |
| Completeness | 0 of 273 signal nets unrouted, no open net reported |
| `power.placed` | `complete`, 1,910,778 fillers of 1,911,073 components |
| `power.macro_pg_pins` | **`unmeasured`**, so both of its gates failed |
| Other gates | 16 of 18 passed |
| SRAM layout merge | 2 instances, 137 descendant cells, the PDK's four empty leaves kept |
| Supply audit on the routed DEF | all 304 figures reached, open control failed |
| Extraction and STA | three sessions exited 0 with every report section present |
| Pulse-width checks | 45 high and 43 low over 43 flip-flops and both `A_CLK` pins |

The SRAM Liberty has a high pulse-width check on `A_CLK` and no low one.
Each session left 64 drivers unannotated, all SRAM outputs the harness
leaves unconnected, and none partially annotated. The harness design has
hold and slew violations of its own.

The run identified these unchecked items, which apply to the full route too:

- `power.macro_pg_pins` is `unmeasured`: "the LEF reader resolved no pin
  geometry" for the SRAM instance. A route with klt `d324d083` gave the same
  result ([klayout-tools#11837](https://github.com/2AMLogic/klayout-tools/issues/11837)).
- The pin audit is `unchecked`: it compared 187 nets and could not resolve
  103 that end on an SRAM pin
  ([klayout-tools#12518](https://github.com/2AMLogic/klayout-tools/issues/12518)).
- Minimum-area repair is skipped: the curated deck has no plain
  minimum-area rule on a routed layer.
- No density fill is inserted and density rules are not evaluated. The
  extracted parasitics exclude fill.
- The router reported no skipped LEF rule.

## Recheck with the corrected audit and gates

Review of the runs above found two faults in the checks, both fixed in commit
`222ad7cedc00879646b0bec62b18ffe585bc6f0b`:

- `sram_power.py` extended every supply wire by half its width along its
  length, so a 1.2 µm strap ending less than 0.6 µm short of a pin counted
  as touching it.
- `route.py` recorded the exit codes of the timing sessions without gating
  them, and dropped the SRAM layout, supply and timing checks when their
  input file was missing.

**No recorded result changes.** The harness was routed again at that commit
with the same command, in 433 s ([summary](harness-recheck/summary.json)).

| Item | Compared with the harness record above |
|---|---|
| Gates | 20 of 22 pass. The 18 earlier gates are unchanged and the four new ones, `spef_written` and one `sta` gate per corner, pass. |
| Failed gates | the same two, both `power.macro_pg_pins` |
| Supply audit and its open control | byte-identical |
| Routed DEF and as-built Verilog | same SHA-256 |
| Three timing logs | byte-identical |
| Final GDS and SPEF | different SHA-256, see below |

The floorplan stage on the mapped netlist was also run again. It passed its
eight gates and wrote the same floorplan DEF, and the corrected audit and its
open control gave the recorded files byte for byte.

The finished harness route was then replayed through the runner with a stub in
place of `klt place-and-route`. The stub returned the recorded response with
`power.macro_pg_pins` edited to read as measured, so that no other failure
could hide the new gates ([results](harness-recheck/replays.json)). **The
edited response is a test input, not a measurement.**

| Replay | Runner exit | Failed gates |
|---|---:|---|
| `ok`: real timing sessions | 0 | none |
| `sta-exit`: every session exits 1 | 1 | `spef_written` and the three `sta` gates |
| `sta-section`: every log has a `SECTION ERROR` | 1 | the three `sta` gates |
| `no-files`: no routed DEF, GDS or database | 1 | those four, the SRAM layout gate and both supply gates |

`python3 flow/test_route.py` repeats these cases without EDA tools, and the
short-strap cases for the audit.

### Hashes of the final GDS and SPEF

The SHA-256 of a final GDS or SPEF identifies the file of one run and is not
expected to reproduce, because both formats store the time of writing. Two
extractions of the same routed database differed only in the SPEF `*DATE`
line, and two merges of the same routed GDS only in the GDS date fields. Use
these hashes to check that a retrieved file is the recorded one. The routed
DEF and Verilog hashes did reproduce between harness runs.

## Full route on the batch fleet

The mapped netlist was submitted as one `repo-script` job at
2027-01-01T14:52:46Z. **It was still running when this record was written
and no result is claimed.**

| Item | Value |
|---|---|
| Group | `rs-20270101T144835Z-a620bab5-a21fe67a7f52d718a77e5b7739ad6729` |
| Job | `rs-20270101T144835Z-a620bab5-a21fe67a7f52d718a77e5b7739ad6729-s00` |
| Commit | `a620bab5455700431187fffb59df306c4928bfc0` |
| Instance | `m6i.8xlarge`, 32 vCPU, Spot, at most two launches |
| Time limit | 28,800 s |
| Image | `ami-0b9d55da80622d603`; the run records its OpenROAD version |

The request of that commit is the one above without `portable_paths`, with
`target_stage: "route"` and every thread. Its response therefore holds
instance paths. Its `summary.json` predates the later reporting changes, so
derive the gates from `par-response.json`. That commit also has both faults
described in the [recheck](#recheck-with-the-corrected-audit-and-gates). Do
not use the supply audit in its summary: run the current `sram_power.py` on
its routed DEF, with and without `--open`. Require 0 for every corner under
`sta_exit_code` in the summary, and check that each timing log has no
`SECTION ERROR` and ends with `Timing reports complete`. Collect it with

```sh
python3 ../2am/infra/aws/repo-script-submit.py \
    --collect rs-20270101T144835Z-a620bab5-a21fe67a7f52d718a77e5b7739ad6729 --out flow/build/fleet
```

The job keeps `evidence/` with the response, the routed DEF, final GDS,
as-built Verilog and SPEF as gzip files with their hashes, the timing logs,
and the OpenROAD logs of every stage, including after a failure or the time
limit.

## Open for #19

- A route that reaches `route` with zero unrouted nets and zero violations.
  Detailed routing is bounded to ten repair iterations.
- `power.macro_pg_pins.status: "measured"`, which no klt build gives for
  this SRAM today.
- `power.placed`, the `SPECIALNETS` counts and the supply audit from the
  routed DEF.
- The three-corner tables of setup, hold, unconstrained endpoints,
  electrical violations and pulse widths, and the SRAM cycle-time table.
- Placed standard-cell area and placement utilization.
- Hashes and retrieval instructions for the routed DEF, final GDS, as-built
  Verilog and SPEF.
