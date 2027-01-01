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

1. **`power.pdn: true`** in the P&R response, with a named tapcell master.
2. **`power_connectivity.status: "match"`** in a `klt lvs` response — which
   requires `reference.form: "gate-level-verilog"`, the only reference form
   for which `klt lvs` runs the power/ground half of the compare at all.
   Gate on **both** `status` and `power_connectivity.status`; the exit code
   reflects the signal verdict only.
3. **A `klt erc` supply read** declaring `power_net`/`ground_net` as
   `"kind": "supply"` over every strap layer, reporting one electrical
   island per supply and zero `missing_tie`.

No `request-par.json` is scaffolded here, so gate 1 above stays out of
reach until one is: the generator that scaffolded this repo has no PDN strap
geometry for this PDK — no verified tap and endcap masters or strap layers to
put in a `power` block. That is a gap in the generator's coverage, not a
statement about this PDK's standard-cell library, which the generator has not
characterized. To enable gate 1, establish which tap and
endcap masters and strap layers this PDK's flow uses, and write the
`power` block from what you establish — or add that geometry to the
generator's `pnr_power_*` tables and regenerate.
