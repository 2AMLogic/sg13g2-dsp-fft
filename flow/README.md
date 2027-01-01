# flow

Synthesis and place-and-route recipes (Yosys, OpenROAD), driven through klt.

## Map and prove the production chain

From the repository root, with Git, Python 3.12, uv, native Yosys and its
`yosys-abc` on PATH, run

```sh
mkdir -p flow/build
git clone https://github.com/2AMLogic/sky130-dsp-fft flow/build/upstream
git -C flow/build/upstream checkout 8f494934badf32b5900df83c4e80617b8ca66405
uv venv --python 3.12 flow/build/klt-env
uv pip install --python flow/build/klt-env/bin/python \
    "$(python3 -c 'import json; print(json.load(open("layout/toolchain.json"))["klt_install"])')"
PATH="$PWD/flow/build/klt-env/bin:$PATH" \
    python3 flow/run.py flow/build/upstream flow/build/run
```

Use a new or empty run directory. The runner assembles `rtl/build.py`'s
production file list and fetches three SHA-256-checked PDK views. For offline
PDK access, pass `--pdk-root DIR` where `DIR/ihp-sg13g2/libs.ref` contains
the pinned views. Allow several GiB of RAM and disk. The recorded run used
Yosys `0.67+post`, commit `b8e7da6f40ae8f552c116bf6c359b07c6533e159`.

`elaborate.ys` lowers processes and memories and removes unused frontend
temporaries such as loop counters. `synth.json` requests hierarchical SG13G2
mapping of that elaboration at the slow 1.08 V, 125 °C corner with a 10 ns
ABC delay target, `preserve_state: true` and a Liberty blackbox SRAM.
`synthesis.json` and the generated `.ys` under `.klt/synthesize/` record the
effective mapping. The runner reads the emitted Verilog back against the two
libraries, checks the flattened mapped hierarchy and counts the leaf cells.
An input error, failed synthesis, incomplete correspondence, failed nominal
proof, or missing mutation counterexample exits nonzero. `result.json` is
written only after both proof runs pass their checks.

### Equivalence boundary

`equiv.py` elaborates the assembled RTL independently of the mapper. It
lowers processes, memories, arithmetic and clock enables with Yosys. On the
gate side it reads the unmodified Verilog, expands standard cells from the
selected Liberty and retains every physical flop. Both sides are flattened.
The SRAM Liberty supplies port directions and widths on each side. Each of
the two exact hierarchical instance names must match the expected master.

The proof checks one complete transition for **all** bit values. Each
corresponding Q is a shared free input. Every D is a compare output. The
map must be one-to-one and cover every state bit on both sides. This also
covers register bits whose loads compute equal values but whose power-up
values are independent. Clock connectivity to the positive edge of `clk` and the constant
inactive asynchronous clears on the mapped cells are checked structurally.
There are no RTL register initializers. Starting in corresponding arbitrary
states, equality of the D inputs preserves correspondence on every edge.
Reset, stalls, configuration and sample values are unconstrained. RTL
don't-care literals remaining after lowering receive independent free bits.

Each SRAM's 48 read-data bits are independent free inputs, shared only with
the corresponding bank on the other side. The solver compares **every**
SRAM input bit, including both clocks and the BIST pins, and every top-level
output bit. Bits 47:40 of each read bus have no consumer. Write-data bits
47:40 are zero, the write mask is all ones, `A_DLY` is high and BIST inputs
are low. The assumption is identical opaque SRAM behavior from corresponding
contents and equal input histories. The proof uses Boolean cell functions
and zero-delay signals. Physical power pins belong to the PDK views.

The runner checks every AIG input and output symbol and its position before
running ABC `&cec`. A successful combinational equivalence verdict discharges
the entire transition and output relation. The negative control changes
only bank 1's BIST enable to one and must violate that named compare point
with the same proof procedure. The pinned `klt equiv` accepts simple
hierarchy identifiers in `opaque_cut` and rejects indexed generate paths
such as `g_bank[0].u_ram`, hence the direct Yosys/ABC proof.

### Netlist handoff for #3

The [2027-01-01 record](results/20270101/README.md) includes the exact
gate-level Verilog, its SHA-256, cell counts, macro footprints and proof
coverage. To extract and check the input for place-and-route, run

```sh
mkdir -p flow/build
gzip -dc flow/results/20270101/dsp_chain.v.gz > flow/build/dsp_chain.v
(cd flow/build && sha256sum -c ../results/20270101/netlist.sha256)
```

To repeat the inventory and both proofs on these exact bytes, add
`--netlist flow/build/dsp_chain.v` to the runner command and use a fresh run
directory. The top is `dsp_chain`. Connect its I/Q ports at their full RTL
widths. For OpenSTA compatibility, klt emits the signed RTL buses as plain
bit vectors in structural Verilog.

Use IHP-Open-PDK commit `e73adb4045731ddec21634146d536380057f6a26`.
Under `ihp-sg13g2/libs.ref/`, the standard-cell views are
`sg13g2_stdcell/lef/{sg13g2_tech,sg13g2_stdcell}.lef`,
`sg13g2_stdcell/lib/sg13g2_stdcell_<corner>.lib` and
`sg13g2_stdcell/gds/sg13g2_stdcell.gds`. For master
`RM_IHPSG13_1P_256x48_c2_bm_bist`, use `sg13g2_sram/lef/<master>.lef`,
`sg13g2_sram/lib/<master>_<corner>.lib` and `sg13g2_sram/gds/<master>.gds`.
Issue #3 owns placement, routing, post-route proof and physical signoff.

## Place, route and time `dsp_chain`

`route.py` takes the [recorded netlist](results/20270101/README.md) through
floorplanning, power delivery, placement, clock-tree synthesis and detailed
routing with klt and OpenROAD. It then adds the SRAM layout, audits the SRAM
supply pins, extracts parasitics and times the result at three corners.
From the repository root, with Git, Python 3.12, uv and OpenROAD on PATH, run

```sh
mkdir -p flow/build
uv venv --python 3.12 flow/build/klt-env
uv pip install --python flow/build/klt-env/bin/python -r flow/route-requirements.txt
PATH="$PWD/flow/build/klt-env/bin:$PATH" python3 flow/route.py flow/build/route
```

Use a new or empty run directory. `--stage floorplan` stops after power
delivery and takes one to two minutes on one thread. `--threads N` bounds
OpenROAD, which otherwise uses every CPU. The full route of 217,420 cells
is too large for a shared host; see [the fleet command](#run-the-route-on-the-batch-fleet).
`route-requirements.txt` repeats the klt pin of `layout/toolchain.json` for
that harness, and the runner's pin check rejects a mismatch.

A failure in steps 1 to 4 stops the run. From step 5 on the runner keeps
the evidence, records every gate and exits nonzero if klt or a gate failed.

1. `layout/toolchain_pin.py` requires the pinned klt commit and its
   `place-and-route` command. The OpenROAD version is recorded, not pinned.
2. The netlist is unpacked and its SHA-256 compared with
   `results/20270101/netlist.sha256`.
3. Fourteen PDK views are downloaded from IHP-Open-PDK `e73adb40` and each
   SHA-256 is checked. `--pdk-root DIR` copies them from a local tree under
   the same check, where `DIR` holds `ihp-sg13g2/libs.ref` and
   `ihp-sg13g2/libs.tech`. The v0.3.0 install on the 2AM worker hosts fails
   it: its technology LEF, standard-cell GDS and KLayout technology file
   differ from `e73adb40`.
4. OpenROAD writes `rows.def` with the die, the core and the rows cut around
   both SRAMs.
5. `par.json` is the effective request. `evidence/par-response.json` is the
   klt response and `evidence/summary.json` lists the tool and PDK versions,
   input hashes, gates, skipped checks and artifact hashes.
6. After a route, `merge_sram.py` writes the final GDS, `sram_power.py`
   audits the routed DEF, and `sta.tcl` runs once per corner.

### Floorplan and power grid

The die is 2,681.28 × 2,698.92 µm. The core spans (10.08, 11.34) to
(2,671.20, 2,687.58) µm: 5,544 CoreSite columns by 708 rows, 7,121,796 µm².
Both SRAMs sit under the top core edge in R0 at (690.24, 2,555.28) and
(1,394.88, 2,555.28) µm with a 12 µm keep-out. Their Metal2 signal pins are
on the bottom edge and face the logic. All 266 signal pins per bank lie on
routing tracks. The mapped cells and both SRAM footprints fill 42.74% of
the core, and placement targets a density of 0.5.

OpenROAD's `cut_rows` removes the rows inside each keep-out before klt
builds the grid, leaving 786 row segments and no Metal1 rail over an SRAM.
klt does not cut rows on a library without a tapcell
([klayout-tools#12517](https://github.com/2AMLogic/klayout-tools/issues/12517)).
With `floorplan.method: "explicit"` the same grid keeps all 708 rows and 31
Metal1 rails run through both SRAMs, whose LEF blocks all of Metal1. The
record's `rows-control/` holds that run.

| Layer | Direction | Width (µm) | Spacing (µm) | Pitch (µm) | Offset (µm) |
|---|---|---:|---:|---:|---:|
| Metal1 | horizontal rails on the rows | 0.44 | | 7.56 | 0 |
| Metal4 | vertical | 1.2 | 4.0 | 75.6 | 13.6 |
| Metal5 | horizontal | 1.2 | 4.0 | 37.8 | 13.6 |
| TopMetal1 | vertical | 2.2 | 4.0 | 75.6 | 13.6 |
| TopMetal2 | horizontal | 2.2 | 4.0 | 75.6 | 13.6 |

Via stacks join each neighbouring pair: Metal1 to Metal4 through Metal2 and
Metal3, then Metal4 to Metal5, Metal5 to TopMetal1 and TopMetal1 to
TopMetal2. Metal1, TopMetal1 and TopMetal2 are klt's `sg13g2` preset.
Metal4 and Metal5 are added for the SRAMs. Each SRAM supply pin is a set of
vertical Metal4 stripes 2.81 µm wide: `VSS!` and four `VDD!` stripes run the
full 118.78 µm height, 48 `VDD!` stripes cover the lower 38.825 µm and 48
`VDDARRAY!` stripes the upper 73.315 µm. The LEF has no obstruction above
Metal4, so horizontal Metal5 straps cross every stripe. `macros[].halo: 0`
gives each bank a macro grid that drops Via4 arrays from those straps onto
the pins. `pg_pin_stubs` is for boundary pins that can only be reached
sideways and is not used. `power.global_connections` binds `VDD!` and
`VDDARRAY!` to `VDD` and `VSS!` to `VSS`, and
`require_connected_supplies` fails the floorplan on an unbound or crossed
supply pin. Metal4 gives the horizontal Metal1 rails a vertical layer below
the horizontal Metal5 straps.

`sram_power.py` reads the DEF and the SRAM LEF. It requires every Metal4
figure of all six supply pins to be overlapped by special-net wiring of its
own net and by none of the other supply. As a control it deletes the wiring
on bank 0's `VDDARRAY!` and must then fail. A wire counts only up to its
end points: `test_route.py` holds straps that stop 1 nm to 0.7 µm short of a
pin, and the audit must fail on each. It checks geometry at the pins only.
Continuity to the supplies is the LVS and ERC check in #20.

### Gates

`summary.json` records each of these as true or false. On a route, every
check made after klt is recorded as false until it passes, so a step that
fails or writes no file fails its gate.

| Gate | Source |
|---|---|
| `status: "ok"` and `stage_reached: "route"` | klt response |
| `route_drc_violation_count: 0` | klt response |
| `congestion.completeness.unrouted_net_count: 0` and no open net found by the pin audit | klt response |
| `power.pdn`, `power.global_connect` and `power.tapless` true, `power.tapcell_master: null` | klt response |
| `power.unconnected_supplies.count: 0` and `power.crossed_supplies.count: 0` | klt response |
| `power.placed.status: "complete"` and `power.placed.fillers > 0` | klt response, read from the routed DEF |
| `power.macro_pg_pins.status: "measured"` with `untouched: []` | klt response |
| every SRAM supply figure reached, and the open control fails | `sram_power.py` on the routed DEF |
| both SRAM instances resolve to the PDK layout | `merge_sram.py` |
| `spef_written`: the extraction wrote a SPEF that is not empty | run directory |
| `sta.<corner>`, one per corner: the session exited 0, no report section failed and the log ends with `Timing reports complete` | `evidence/timing/<corner>.log` |

**Timing violations are recorded but do not fail the run.** The `sta` gates
require complete reports at all three corners, not positive slack, because a
timing miss at 10.0 ns is a result to record. A run that passes its gates has
therefore not met timing. The [target specification](../spec/target-spec.md#timing)
requires nonnegative slack, zero total negative slack and zero electrical
violations, and the logs have to be read against it.

`power.row_rail.emitted` is not a gate. `summary.json` also copies the
`SPECIALNETS` rail, strap and via counts per supply from the routed DEF, and
under `skipped_checks` what the run did not check: LEF rules the router
skipped, density fill and density rules, minimum-area repair, the macro
supply-pin contact check and the coverage of the pin audit.

Detailed routing is bounded to ten repair iterations. A route that still has
violations then ends with a DEF, a violation count and timing reports, and
fails its gate.

### Timing

[`dsp_chain.sdc`](dsp_chain.sdc) is the standalone constraint file from the
[target specification](../spec/target-spec.md#timing): a 10.0 ns clock with
edges at 0 and 5 ns, 0.20 ns setup and 0.05 ns hold uncertainty, 2.0 ns
input and output delays on the non-clock ports, 0.05 ns transitions on every
input including `clk`, and 0.30 pF on every output. The klt request carries
the same values for placement and repair.

| Run | Standard cells | SRAM Liberty |
|---|---|---|
| slow | `slow_1p08V_125C` | `slow_1p08V_125C` |
| typical | `typ_1p20V_25C` | `typ_1p20V_25C` |
| fast, reported only | `fast_1p32V_m40C` | `fast_1p32V_m55C` |

The first session extracts the routed database with OpenRCX and the PDK's
`IHP_rcx_patterns.rules`, the PDK's single nominal model, and writes one
SPEF that all three sessions read. The flow inserts no density fill, so the
parasitics exclude it. Each `evidence/timing/<corner>.log` holds the
annotation coverage, `check_setup`, worst slack and total negative slack for
setup and hold with their violators, every endpoint, the maximum slew,
capacitance and fanout violators, every minimum pulse width check, the clock
sinks, and the clock and control arrivals at both SRAMs. The applied SDC and
script are copied beside the logs.

In the mapped netlist `A_CLK` of both banks is the ungated `clk` port and a
stall lowers `A_MEN`. The shortest rising-edge spacing at `A_CLK` is
therefore one clock period less the clock variation, for every access
sequence. The PDK Liberty gives `A_CLK` a minimum pulse width and no minimum
period, so the cycle-time check has no qualified limit to compare against.

### Limits of the pinned klt

- **SRAM supply-pin contact is not measured.** `power.macro_pg_pins` reports
  `unmeasured` for this macro, so its gate fails on every run. The same
  result comes from klt `d324d083` of 2027-01-01
  ([klayout-tools#11837](https://github.com/2AMLogic/klayout-tools/issues/11837)).
  The `sram_power.py` audit is recorded beside it and does not replace it.
- **The pin audit does not cover nets that end on an SRAM pin.** klt
  compares each routed net with the metal in the final stream and reports
  `pin_connectivity.status: "unchecked"` with the unresolved terminals,
  because it finds no conductor for the SRAM pins. The same happens at klt
  `d324d083` with the SRAM layout attached
  ([klayout-tools#12518](https://github.com/2AMLogic/klayout-tools/issues/12518)).
  `unrouted_net_count` counts
  nets without wiring in the routed database and includes those nets. LVS
  in #20 checks the connections.
- **The SRAM layout is merged after klt.** With `macros[].gds` the pinned
  klt fails after routing because the PDK stream defines four leaf cells
  with no shapes ([klayout-tools#12389](https://github.com/2AMLogic/klayout-tools/issues/12389),
  fixed after the pin). The request omits the view and `merge_sram.py` reads
  the unmodified PDK stream into the empty master. It refuses a cell-name
  clash and checks the instance count, the descendant cells and the bounding
  box against the PDK stream.

### Run the route on the batch fleet

From a crew or worker host with the 2AMLogic/2am checkout, a committed tree
runs as one `repo-script` job on a 32-vCPU instance:

```sh
python3 ../2am/infra/aws/repo-script-submit.py --source-dir "$PWD" --commit "$(git rev-parse HEAD)" \
    --repo 2AMLogic/sg13g2-dsp-fft --script flow/route.py --shard "flow/build/route --threads max" \
    --output flow/build/route/evidence --output flow/build/route/par/openroad-logs \
    --requirements flow/route-requirements.txt --image-profile heavylong --timeout 28800 \
    --needs tool:openroad --max-launch-attempts 2 --wait-for-capacity 600 --no-wait
```

The job installs the pinned klt from `route-requirements.txt`, downloads the
PDK views itself and uses the image's OpenROAD. Collect it later with
`repo-script-submit.py --collect <group> --out <dir>`.

### Harness check

`smoke_netlist.py` writes a 43-flop `dsp_chain` with both SRAM banks under
the same instance names. `route.py --netlist` runs it through every step on
the real die and grid in 8 to 16 minutes on two threads. Its numbers are
not design evidence.

```sh
python3 flow/smoke_netlist.py flow/build/smoke.v
PATH="$PWD/flow/build/klt-env/bin:$PATH" python3 flow/route.py flow/build/smoke --threads 2 --netlist flow/build/smoke.v
```

The [2027-01-01 route record](results/20270101-route/README.md) holds the
results so far.

### Tests of the gates

```sh
python3 flow/test_route.py
```

These tests need no EDA tool or PDK. They check that the supply audit fails
on a short strap, a crossed supply and an opened pin, and that the timing and
file gates fail on a failed, incomplete or missing result.

## Structural power delivery (T1 item 11)

**Every `klt place-and-route` request in this directory carries a `power`
block, and every digital claim built on one is gated on three reads, not
one.** Without `request.power`, `klt place-and-route` still reaches
`target_stage: "route"` and reports `status: "ok"` having run no `tapcell`,
no `global_connect`, no `pdngen` and no filler placement — the routed DEF
has no `SPECIALNETS` section at all, and gate-level LVS still reports
`match`, because a signal-only compare has nothing to say about power. That
is the exact shape `sky130-fpga#41` and `sky130-usb2-phy#59` shipped with.

**`power.row_rail.emitted: true` in a response is not evidence of a PDN
either.** It is a `sky130_fd_sc_hd`-only routing-obstruction fallback
(klayout-tools issue #1442): a real, drawn row-rail shape that keeps the
router from treating a standard cell's own `VPWR`/`VGND` rail as open space
even when `request.power` was omitted entirely. It draws no strap grid, runs
no `tapcell`, and inserts no filler — `emitted: true` only means the
fallback fired, never that a PDN exists.

The three gates, and where each is read:

1. **`power.pdn: true`** in the P&R response, with `power.tapless: true`
   and `power.tapcell_master: null`. `sg13g2_stdcell` ships no tap or endcap
   cell, so there is no tapcell master to name
   ([target specification](../spec/target-spec.md#physical-signoff)). The
   response must also report `power.placed.status: "complete"` with filler
   cells placed, read back from the routed DEF. The well and substrate ties
   inside the cells are checked by gate 3.
2. **`power_connectivity.status: "match"`** in a `klt lvs` response — which
   requires `reference.form: "gate-level-verilog"`, the only reference form
   for which `klt lvs` runs the power/ground half of the compare at all.
   Gate on **both** `status` and `power_connectivity.status`; the exit code
   reflects the signal verdict only.
3. **A `klt erc` supply read** declaring `power_net`/`ground_net` as
   `"kind": "supply"` over every strap layer, reporting one electrical
   island per supply and zero `missing_tie`.

`route.py` writes the request with this power block and checks gate 1; see
[Floorplan and power grid](#floorplan-and-power-grid). The strap layers
come from klt's `sg13g2` preset, which transcribes the PDK's LibreLane
configuration, plus Metal4 and Metal5 for the SRAM supply pins. Gates 2 and
3 belong to #20.
