# DR-0001: First target specification

Status: RATIFIED

The merge of this PR ratifies this decision record only after the independent
EE and market keys approve its current head.
The clock row remains proposed. AREA is deferred. The SQNR row, including the
impulse suites, is ratified as a requirement with its impulse misses recorded.

Date: 2026-12-30. Issue: #1. Covers: [`../target-spec.md`](../target-spec.md).
It changes spec rows, so it needs the EE review and the market review.

## Decisions put to review

1. **100 MHz** remains the proposed signoff clock with upstream's
   `pipeline=4` configuration. Close the clock row with extracted STA and
   qualified SRAM cycle time at all three signoff corners.
2. Storage baseline: **PDK SRAM for the FFT reorder buffer, flip-flops
   everywhere else.**
3. **Impulse** suites stay in the 60 dB SQNR row, and their output must be
   bit-exact. FFT alone, FIR set B and chain set A miss the floor; the misses
   are disclosed in the row and the repair is [#7](https://github.com/2AMLogic/sg13g2-dsp-fft/issues/7).
4. **AREA** is deferred to the first placed layout's area report.
5. FIR details the draft left open: before the FFT, real coefficients, Q1.15,
   saturating output, and a shadow coefficient bank committed at an input frame
   boundary.

## Evidence and how far it goes

The [FFT evidence record](DR-0001-evidence/results-20261230-3.txt)
includes the regenerated stage blocks. The
[signoff controls record](DR-0001-evidence/results-20261230-4.txt) adds
the ERC and SRAM output load controls alongside the DRC and pulse-width
replay.
Run [`run.sh`](DR-0001-evidence/run.sh) with the pinned upstream checkout and
an empty work directory, then run [`signoff_controls.sh`](DR-0001-evidence/signoff_controls.sh)
with that same work directory. The [FIR, chain and SRAM driver record](DR-0001-evidence/results-20261230-5.txt)
adds the integrated simulation and extends the output-load control to check
capacitance. Replay the FIR and FFT fixture with
[`fir_chain.py`](DR-0001-evidence/fir_chain.py) using the same pinned upstream
checkout and a scratch build directory:

```sh
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with numpy==2.6.0 python \
  spec/decision-records/DR-0001-evidence/fir_chain.py /path/to/sky130-dsp-fft /path/to/scratch
```

The replay reports all eight suites, with separate results for bit-exact
comparisons and SQNR. A completed replay exits 0 if every binding minimum
reaches 60 dB and 1 if any misses. Chain B is report-only. The
[2026-12-31 replay](DR-0001-evidence/results-20261231.txt) supersedes the
earlier SQNR verdict and records the six binding impulse misses.

The [first](DR-0001-evidence/results-20261230.txt) and
[second](DR-0001-evidence/results-20261230-2.txt) records preserve the earlier experiments.
The [SRAM timing controls](DR-0001-evidence/results-20261230-6.txt) extend
`signoff_controls.sh` with a minimum-period check and separate output rise
and fall transition checks.

The SG13G2 timing figures are **exploratory**. The stage blocks use Yosys
mapping and OpenSTA in OpenROAD at a 10 ns ideal clock, before placement,
clock-tree synthesis, extraction, uncertainty or I/O delays. The separate
signoff controls exercise one Metal1 rule, two supply rails with well ties,
and an SRAM clock pin and output path. PDK files
come from [IHP-Open-PDK `e73adb40`](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2).

## Source gap: there is no FIR to reuse

At the pinned `sky130-dsp-fft` commit that tree has no FIR RTL or model. Its
[FIR source record](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/spec/decisions/0005-fir-source.md)
is a proposal and leaves real/complex coefficients and FIR position
open. Its recorded SQNR covers the FFT only. Issue #2, which described a
combined import, was closed as not planned for this reason. This repository
defines the FIR and supplies an independent integer model and a zero-delay
behavioral fixture for evaluating it with the upstream FFT.

Choices for the FIR, all assumptions for review:

- **Real coefficients.** The usual channel or anti-alias filter on I/Q data.
  It needs 64 real 16×16 multipliers; complex coefficients would need 96 to 128.
- **Before the FFT.** A time-domain filter on the sample stream.
- **Saturation.** Programmable taps can exceed unity gain, so wrapping is not
  acceptable at the FIR output. The FFT keeps upstream's no-saturation rule.
- **Q1.15.** Unity is not exactly representable (32767/32768).
- **Update at a frame boundary.** "Load only while no frame is in flight" was
  rejected: the pipeline does not drain without more input, and more input
  starts another frame, so after streaming starts there is no such moment. A
  shadow bank costs 512 more flops (about 0.025 mm² of flop cells, before
  muxing). History is kept so each new frame's taps can use samples from the
  preceding frame. The fixture checks whole-bank updates before and exactly on
  a frame boundary. It also covers stalled sample zero, writes and commits
  while pending, reset, signed half-way cases and both saturation limits.
  The one-sample-early and history-cleared mutations fail the FIR comparison.

The upstream growth schedule is operator-selected. The upstream specification
remains proposed.

## Clock proposal

The draft target is 100 MHz with 150 MHz stretch. At one sample per clock,
100 MHz would give 100 Msample/s complex on this 130 nm process. The slow
stage-block timings below are the basis for keeping it as an implementation
target.

Pre-layout setup slack at 10 ns:

| Block | slow | typical | fast |
|---|---|---|---|
| stage 1 twiddle path (18-bit), `pipeline=1` | **−4.90 ns** | +0.38 ns | +3.62 ns |
| stage 3 twiddle path (20-bit), `pipeline=1` | **−4.55 ns** | +0.57 ns | +3.71 ns |
| stage 5 twiddle path (22-bit), `pipeline=1` | **−3.85 ns** | +1.04 ns | +4.06 ns |
| stage 1 twiddle path, `pipeline=4` | +1.76 ns | +4.67 ns | +6.44 ns |
| stage 3 twiddle path, `pipeline=4` | +1.51 ns | +4.52 ns | +6.35 ns |
| stage 5 twiddle path, `pipeline=4` | +0.71 ns | +3.99 ns | +5.99 ns |
| synthetic: stage 1 decode into a 22-bit multiplier, `pipeline=1` / `4` | −6.19 / +1.11 ns | −0.44 / +4.27 ns | +3.08 / +6.19 ns |
| one FIR tap (16×16 multiply + 37-bit add) | +1.05 ns | +4.27 ns | +6.20 ns |
| reorder buffer in flops (not the proposed storage) | +5.96 ns | +7.43 ns | +8.32 ns |

Each stage block takes its decoder, ROM instance, multiplier instance and
operand widths directly from the corresponding generated `fft256.v`. Stages
1, 3 and 5 subtract 194, 245 and 4 from the counter for `pipeline=1`, and
194, 248 and 10 for `pipeline=4`. Registered operands and a free-running
counter drive each block with enable high. The bench compares the ROM address
at all 256 phases against the full generated FFT before timing the block.
Substituting the old pipeline's decoder at stage 3 or 5 fails this comparison.

The previous record paired the `pipeline=4` multipliers with the
`pipeline=1` decoders. The table uses fresh mappings of all six extracted
blocks. The synthetic 22-bit comparison still combines parts of two stages.

So the upstream schedule of record (`pipeline=1`) is not expected to close
100 MHz: all three generated twiddle paths miss at slow. `pipeline=4` is
selected. It is the same arithmetic, emitted by the same generator, with 532
clocks of latency instead of 523.

**100 MHz remains proposed.** Stage 5 has the smallest slow-corner setup
margin, +0.71 ns before wires, clock skew and 0.20 ns setup uncertainty.

- Borrowed, different PDK: upstream's routed `pipeline=4`
  [trial](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/layout/trial/README.md)
  on SKY130 missed a 20 ns clock by 7.28 ns at its slow corner. It does not
  transfer numerically, but it shows how much layout can add.
- The wrapper derives the global enable combinationally from `in_valid` and
  `out_ready`, and it enables essentially all of the FFT's 26,870 flops (fewer
  with SRAM).
  Upstream's first STA found its worst path on this net. Expect to need a
  registered input/output stage or clock gating.
- Full-chip pre-layout STA was not run: without buffering it is not meaningful.
- The SRAM read is 5.02 to 5.44 ns clock-to-out at slow (Liberty table range)
  and drives the output ports; see "Read schedule".
- 150 MHz (6.67 ns) is not met at slow by the `pipeline=4` stage blocks
  (8.02 to 9.09 ns) or the FIR tap (8.73 ns).

The clock stays proposed until extracted STA of the integrated FFT, FIR and
both SRAM banks passes setup, hold, pulse width and electrical checks at
all three required corners, including qualified −40 °C SRAM timing. Each
bank also needs a qualified cycle-time limit for the fastest delivered access
spacing at every corner. A change to the clock target needs a new decision
record.

The standalone STA constraints assume 2.0 ns I/O delays, 0.05 ns input
transitions and a 0.30 pF external load per signal output, with the clock
and uncertainties defined in the spec. In a slow-corner fixture with one
SRAM feeding an `sg13g2_mux2_1` and no routed parasitics, setup slack
fell from +2.510 ns at 0 pF to +1.197 ns at 0.30 pF with all other
constraints fixed. The 0.30 pF external load already equals the slow Liberty
capacitance limit for that mux output, leaving zero margin for routing.
With another 0.03 pF of illustrative lumped load, the minimum-size mux
violates its capacitance limit despite positive setup and hold slack.
At the same 0.33 pF total the `sg13g2_mux2_2` fixture has +1.748 ns setup
slack, +4.818 ns output hold slack and +0.270 pF of margin to its 0.60 pF
limit. Select and check the routed driver against the extracted load, and
time the integrated design under its actual constraints.

## Storage

### Access pattern, at one sample per clock

| Storage | Bits | Access every enabled clock | SRAM fit |
|---|---|---|---|
| Reorder buffer, 2 banks × 256 × 32 | 16,384 | one bank writes, the **other** bank reads | two single-port 256 × 32, exactly |
| SDF delay lines, depths 128, 64 … 1, width 34 to 48 | 9,164 | one read and one write each | needs two-port macros |
| FIR delay line and two coefficient banks | about 2 k | all 32 taps in parallel | none |

### Read schedule

Upstream's buffer reads combinationally and the generated top registers the
result (`out_re <= r_re` when enabled). The SRAM's synchronous read **takes the
place of that register**. No address is issued early:

- On each enabled clock, bank `cw[8]` writes at `cw[7:0]` and the other bank
  reads at bit-reversed `cw[7:0]`. A bank never does both, including at the
  swap: at `cw=255` bank 0 writes 255 while bank 1 reads; at `cw=256` bank 1
  writes 0 while bank 0 reads 0.
- `A_MEN` is the pipeline enable, so a stalled macro holds its output.
- The output bank select is `~cw[8]` registered on the same enabled edge. Data,
  `out_valid` and the frame markers keep upstream's timing and latency.

[`sram_reorder_tb.sv`](DR-0001-evidence/sram_reorder_tb.sv) compares this with
the pinned `fft_reorder` plus output register over 8 back-to-back frames, with
random stalls and a forced stall on both sides of every swap: no mismatch, and
a corrupted bank select fails. It uses the PDK behavioural model at zero delay,
on the reorder stage alone; it is not the wrapper RTL.

This changes the generated top's output stage as well as the memory, so it needs
a generator option or a wrapper variant, checked by equivalence item 1. The
output ports are then driven by the macro through a bank multiplexer. At
slow, 5.44 ns clock-to-out plus the 2.0 ns output delay and 0.20 ns setup
uncertainty leaves about 2.3 ns for the mux and its wires. That estimate
precedes timing the mux with the specified external load. If the routed
path fails, an extra output register adds one clock of latency, which
equivalence item 1 permits if recorded.

### Macro views and qualification

The pinned PDK has GDS, LEF, CDL, Verilog and three-corner Liberty for
`RM_IHPSG13_1P_256x32_c2_bm_bist` (416.64 × 118.78 µm, 49,489 µm²). The
functional model accesses the array on a rising edge. The macro uses a
−55 °C fast view while the cells use −40 °C. BIST ports must be tied off and
`A_DLY` tied to 1. The fast corner requires either a qualified −40 °C view
or characterized bounds covering data timing, output rise and fall
transitions, and minimum clock pulse widths. Those transitions affect delay
through the bank mux. At each corner the minimum access period needs its
own qualified limit.

The slow Liberty specifies a 0.40 ns minimum high pulse at `A_CLK`. In the
single-macro STA control, a 10 ns clock with a 5.00 ns high pulse passed by
4.60 ns. Reducing only the high pulse to 0.30 ns produced −0.10 ns pulse-width
slack while setup and hold still passed. The integration must check the actual
waveform delivered to both banks after routing.

None of the three pinned macro libraries includes a minimum-period limit.
The behavioural model and the existing pulse-width and data checks leave
the bank's recovery between accesses unmeasured. Each bank must sustain
consecutive reads, consecutive writes, write-to-read and read-to-write at
the routed edge spacing. In the slow-corner fixture, synthetic minimum
periods of 9.5 and 10.5 ns give +0.50 and −0.50 ns slack at a 10 ns clock
while setup, hold and pulse width pass. Those values exercise the period
check. The real cycle limit still needs qualification.

At fixed load and with unchanged macro clock-to-output delay tables, raising
just the rise or just the fall transition in the slow fixture changes both
setup and hold slack through the bank mux. Each mutation also violates the
SRAM pin's transition limit with both data checks still passing. The fixture
demonstrates why fast-corner qualification must carry the output transitions
through the routed paths and check their limits separately.

**Macro qualification remains open.** There is no silicon qualification record
or full DRC/LVS/ERC result for this macro here.

The fleet's own [`sg13g2-sram`](https://github.com/2AMLogic/sg13g2-sram/blob/d132e69bf6b894fdfe0fa1d7e39f0498ed1e57e9/README.md)
256 × 32 macro is partly routed, with a proposed spec and schematic-level
characterization. It is not selected.

### Area and timing

| Item | Area | Basis |
|---|---|---|
| FFT, `pipeline=4`, all flops | 2.233 mm² | synthesis, cell area |
| Reorder buffer in flops, with its muxing | 1.457 mm² | block synthesis |
| Two SRAM macros | 0.099 mm² | LEF size |
| FFT with SRAM reorder | **about 0.88 mm²** | estimate by subtraction; excludes new wrapper logic, halos |
| FIR | **about 1.8 mm²** | estimate: 64 × the 27,581 µm² tap block |

Cell areas are not die area: utilization, PDN and macro halos are excluded.

- **Reorder buffer in SRAM** saves about 1.36 mm², most of the FFT. This is why
  flops everywhere, upstream's choice, is not the baseline here.
- **Delay lines stay in flops.** For the largest (128 × 34), flops with enable
  muxes (67 µm² per bit) are about 0.29 mm² against 0.15 mm² for two two-port
  macros (256 × 32 plus 256 × 16); for the next (64 × 36), 0.16 against 0.08
  (two 64 × 22). LEF sizes, same PDK commit. About 0.2 mm² in all, for four
  more macros and a two-port wrapper. For the other six, macros give no useful
  saving.
- **Timing:** the flop buffer has more margin (table above). The SRAM path fits
  the illustrative 10 ns clock in reduced Liberty-based path checks. The
  SRAM cycle-time limit and integrated timing need qualification.

**Fallback.** If the macro cannot pass DRC, LVS, ERC or timing, the reorder
buffer goes back to flops (the pinned RTL unchanged). That changes a spec row,
so it needs a new record.

**Checks that would confirm the baseline** include full native DRC on the macro
GDS and final hierarchy, LVS and ERC on its wrapper and PDN, equivalence item 1,
post-route timing of the address and read paths and clocks at both banks
(including fast-corner qualification), and placed area against the flop variant.

## Numerical floor

Simulated, FFT alone, pinned model, minimum over 100 frames:

| Set | SQNR (dB) | Set | SQNR (dB) |
|---|---|---|---|
| `random50` | 65.65 | `multitone50` | 61.43 |
| `random70` | 68.60 | `multitone90` | 66.70 |
| `tone50` | 67.60 | `impulse50` | **41.99** |
| `tone90` | 72.75 | `impulse90` | **46.69** |

No set overflowed. The multi-tone and impulse sets were defined for this record.

- **Level dependence.** Uniform random at 0.25 FS gives 59.28 dB and at 0.1 FS
  51.65 dB. The 60 dB floor applies to the listed suites at their specified
  amplitudes; the impulse suites miss it (below). For example, `tone90` reaches 29,490 codes per FFT input
  component and measures 72.75 dB FFT SQNR, even though the general
  no-overflow guarantee covers up to 23,166 codes.
- **Impulse.** The output is scaled by 1/256, so an impulse becomes a flat
  spectrum of at most about 128 codes per bin, and rounding dominates. Special
  positions and values are exact or near-exact; choosing only those would hide
  the limit.
- **Scaling and interface.** A fixed 1/256 scale gives downstream spectrum
  monitors a constant conversion from output codes to magnitude and keeps
  the pinned 16-bit stream and its bit-exact reference. Retaining the full
  unscaled output would widen the reorder buffer and the external datapath.
  Block floating point could preserve more low-level detail in a fixed-width
  mantissa, with a frame-dependent exponent and logic to select and track
  that scale. Both alternatives need evaluation in the integrated design.
  An overflow status bit could help an integrator identify a bad frame.
  It would need overflow detection in the pinned arithmetic and alignment
  with the output frame. Programmable FIR gain still determines whether
  its output stays within the FFT's worst-case input guarantee.
- **Option for the impulse repair.** Widening the FFT alone to 20 output
  bits gives 65.65 / 70.70 dB. With 18 bits it gives 54.94 / 60.10 dB.
  These widths were run by `sqnr.py` on upstream's `fft256.params`
  (`pipeline=1`), not the pinned `pipeline=4` file. Widening changes the v1
  interface and the pinned 16-bit output codes, and does not by itself address
  the FIR set B miss at the 16-bit FIR output.
- **Ruling on the impulse misses (operator, 2026-12-31, on PR #5).** A limit is
  not relaxed to absorb a miss. The impulse suites stay in the ratified SQNR
  row at 60 dB, as in the draft, the misses are recorded there, and the repair
  is tracked in [#7](https://github.com/2AMLogic/sg13g2-dsp-fft/issues/7). This replaces the earlier
  proposal in this PR to hold the impulse floor as a separate proposed row.

The FIR run applies set A (near unity) and set B (low-pass). Every named
100-frame suite compares the behavioral FIR and pinned FFT RTL against the
integer model, including impulse. The benchmark scores the bit-exact results
against double precision after undoing the 1/256 FFT scale. The FIR and
chain retain history between frames within a suite. The weakest binding
chain result outside the impulse suites is **61.41 dB** on `multitone50` with
set A. Every binding tone, noise and multi-tone SQNR case met 60 dB. Each
suite rejected a corrupted chain output. The set A chain gave 41.96 / 46.67 dB on the two impulse
suites. Set B's FIR minima were 38.95 / 43.09 dB. In both set B impulse
suites, frame 6 starts the short leading part of the low-pass response at
sample 252 and leaves most of its energy in the next frame. The minima and
worst frame indices are in the
[simulation record](DR-0001-evidence/results-20261230-5.txt). They characterize
the named vectors and fixed coefficients in simulation.

## AREA deferred

The estimate above (roughly 2.7 mm² of cells and macros, about two thirds of
it FIR) is for planning. The first placed SG13G2 layout with FFT, FIR and both
macros must report a core footprint, its dimensions, utilization, standard-cell
area and SRAM area. A later decision sets a bound from that evidence.

## Signoff definitions

The curated SG13G2 deck reported zero violations on a top cell containing a
single child with a 0.20 × 0.20 µm Metal1 square. On the same GDS and top
cell, the native IHP maximal deck reported one `M1.d` violation. The control
uses [klayout-tools `377a3719`](https://github.com/2AMLogic/klayout-tools/tree/377a371962bfb448fdf6ff67c444ed79983102dc).
The final GDS must pass the native checks over the complete SRAM hierarchy,
as defined in the [physical signoff rows](../target-spec.md#physical-signoff).

`flow/README.md` expects a named tapcell master. The standard-cell LEF has no
tap or endcap macro, and the sibling
[`sg13g2-noc` flow](https://github.com/2AMLogic/sg13g2-noc/blob/64954b8b5960dd9e37cb419b6436de4d8c06bf01/layout/smoke/README.md)
records the same with `power.pdn: true`. The spec adapts that one item, and
requires `power.tapless: true` so that a missing tap master is accepted only for
a library reported tapless.

`klt erc` must check both tie classes through a drawn `Cont` cut to
`Metal1`. Without the contact requirement the checker can credit metal
overlapping diffusion as a tie even when the cut is absent. One labelled
island per rail also occurs when the rails share an island, so the spec
requires the cross-rail short check to pass. In the two-rail fixture, both
tie classes passed with the contacts and rails intact. Removing the
substrate cut produced a missing VSS tie, and bridging the rails produced a
supply short with one island still reported for each rail. ERC coverage for
the routed block and LVS and ERC for its SRAM macros remain open.

## Open closure evidence

- Production FIR implementation and measured placement area for the integrated block.
- Extracted setup, hold, pulse-width and electrical checks at all three
  corners, including qualified SRAM data timing and output transitions at
  −40 °C. Qualified SRAM cycle time and delivered spacing for both banks
  across the required access sequences at every corner.
- Final-GDS DRC, power-aware LVS/ERC, SRAM supply connectivity and placed PDN.
- RTL, synthesized and routed chain equivalence, with both SRAM macros and the
  required netlist mutation and post-route simulation.
- Repair of the recorded 60 dB impulse SQNR misses ([#7](https://github.com/2AMLogic/sg13g2-dsp-fft/issues/7)).
