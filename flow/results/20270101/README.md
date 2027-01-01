# Integrated dsp_chain mapping and equivalence, 2027-01-01 UTC

The netlist for #3 is [dsp_chain.v.gz](dsp_chain.v.gz). Its uncompressed
SHA-256 is `4a9e832eef8acb2c8d95a768c201919c8bf304565ddd0499fe4a65f0d1352804`.
The [handoff command and PDK view names](../../README.md#netlist-handoff-for-3)
apply to this file.

## Source and mapping

The recorded run used repository commit `2a1197417795eeead077944f70835c0482c1a0b2`
and the same `rtl/` Git tree as the [production RTL regression](../../../verification/results/results-20270101.txt)
at `7fb6286`. The Q4 parameter file SHA-256 is
`9fe4fae88fab327b2f14f2b8d4c331c7690e210cb22eb6b967c7998375518ea9`.
The command, with the pinned klt virtual environment on PATH, was

```sh
python3 flow/run.py flow/build/source flow/build/recorded
```

[result.json](result.json) identifies the upstream and PDK revisions, every
assembled source, the elaboration, the library views and the actual tool
builds. The [elaboration script](elaborate.ys) reads the original ordered
file list. The [request](synth.json), [report](synthesis.json) and
[effective synthesis script](synthesis.ys) record the subsequent mapping. ABC used
`set_driving_cell sg13g2_buf_4`, `set_load 6` and `-D 10000`.
State preservation keeps the FFT multiplier's product sign bits and the
low bits of the twiddle coefficient sum and difference independently
initialized. Elaboration before mapping removes unused procedural locals.

| Mapped netlist readback | Count or area |
| --- | ---: |
| Standard-cell instances | 217,420 |
| Of those, `sg13g2_dfrbpq_1` flip-flops | 17,687 |
| Standard-cell area, slow Liberty | 2,901,942.3258 µm² |
| SRAM instances | 2 |
| LEF `SIZE` per SRAM | 596.48 × 118.78 µm |
| Footprint per SRAM | 70,849.8944 µm² |
| Combined SRAM footprint | 141,699.7888 µm² |

The independent readback used `hierarchy -check`, `flatten`,
`check -assert -mapped` and `stat -liberty` with only the standard-cell
Liberty contributing area. All other leaf instances are combinational or
tie cells. Both SRAMs have master `RM_IHPSG13_1P_256x48_c2_bm_bist`.
The footprint comes from the macro LEF. Placement utilization, timing
closure and post-route equivalence belong to #3.

## Formal coverage

The [solver transcript](nominal-cec.log) records ABC's equivalence verdict.
The [register map](nominal-state.tsv.gz) has one row for every independent
RTL Q/D bit and its corresponding mapped flip-flop. It covers all state,
including mapped register bits with unused fanout. The runner checks
clock and tied-off asynchronous clear on every physical flop before
removing it from the combinational proof.

| Proof boundary | Inputs shared between designs | Compare outputs |
| --- | ---: | ---: |
| Primary ports of `dsp_chain` | 59 | 60 |
| Register Q and next D | 17,687 | 17,687 |
| `u_fft.u_core.u_ro.g_bank[0].u_ram` | 48 | 218 |
| `u_fft.u_core.u_ro.g_bank[1].u_ram` | 48 | 218 |
| Independent RTL don't-care literals (gate side ignores them) | 1,103 | 0 |
| **Total** | **18,945** | **18,183** |

Each bank has its own symbolic `A_DOUT[47:0]`. The 218 input comparisons
per bank cover `A_CLK`, `A_MEN`, `A_WEN`, `A_REN`, `A_DLY`,
`A_ADDR[7:0]`, `A_DIN[47:0]`, `A_BM[47:0]`, `A_BIST_CLK`,
`A_BIST_EN`, `A_BIST_MEN`, `A_BIST_WEN`, `A_BIST_REN`,
`A_BIST_ADDR[7:0]`, `A_BIST_DIN[47:0]` and `A_BIST_BM[47:0]`.
Tied inputs and the eight unused read bits per bank remain in the proof
interface. Zero points were unmatched or unproven. The
[proof boundary](../../README.md#equivalence-boundary) describes initial
state, macro behavior, two-state semantics and unconstrained inputs.

## Negative control

The mutation changes bank 1's `A_BIST_EN(_119_)` to `A_BIST_EN(1'b1)`.
In the nominal netlist, `sg13g2_tielo _510_` drives `_119_` low. The
mutant SHA-256 is `8b657fd0bfe62c9d278292aaa694560c16136f85f90d13de43242a09031dedcf`.
The [ABC counterexample](mutation-cec.log.gz) gives the input assignment
and differing output values. The runner requires the violated output
index to resolve to `bank1_A_BIST_EN` in the validated AIG symbol table.

## Indexed macro names in klt equiv

At klayout-tools `377a371962bf` and `0a912b9a152e`, a
`yosys-sequential` request with `opaque_cut: ["gen_bank[0].ram",
"gen_bank[1].ram"]` exits 1 during request validation. A two-iteration
generate loop named `gen_bank` around an instance named `ram` of a
declared blackbox produces exactly those flattened names. The error
requires simple identifiers separated by dots or slashes. Supporting
literal generate indices with exact cell selection would allow the
documented klt proof mode to handle this case. This run uses Yosys
Liberty elaboration and ABC directly.
