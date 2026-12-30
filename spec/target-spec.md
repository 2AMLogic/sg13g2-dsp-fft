# Target specification

Status: RATIFIED

The merge of this PR ratifies this specification only after the independent EE
and market keys approve its current head, as [`CLAUDE.md`](../CLAUDE.md)
requires. Ratification covers every binding row below, with AREA deferred.
See [DR-0001](decision-records/DR-0001-target-spec.md) for the rationale and
evidence.

Every value below is a **target**. No row has a result on this repo's RTL,
because this repo has no RTL yet. Figures quoted as "borrowed" or
"exploratory" are not signoff evidence.

Pinned upstream reference ("upstream"):
[`sky130-dsp-fft` at `8f494934`](https://github.com/2AMLogic/sky130-dsp-fft/tree/8f494934badf32b5900df83c4e80617b8ca66405).
Its own spec is proposed, not ratified. It supplies the **FFT only**: it has no
FIR RTL, FIR model or integrated FFT + FIR reference.

## Binding rows

| Row | Target |
|---|---|
| FFT size | 256-point complex, forward, natural output order |
| Streaming rate | 1 complex sample per clock, back-to-back frames, `valid`/`ready` handshake with output frame first/last markers. Input frames are counted from reset |
| FFT input / output | signed 16-bit I + 16-bit Q |
| FFT growth and scaling | `stage_widths=17,18,19,20,21,22,23,24` (1 bit/stage), `twiddle_width=16`, three-multiply complex product, convergent rounding, output reduced to 16 bits (net scale 1/256). No saturation. Defined by upstream [decision 0006](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/spec/decisions/0006-growth-schedule.md) (operator-ruled) and its [fixed-point model](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/sim/fixedpoint_model.py) |
| FFT RTL configuration | upstream [`rtl/params/fft256.pipeline4.params`](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/rtl/params/fft256.pipeline4.params) (sha256 `7bffe2d7…4f3a3b`): same arithmetic as the schedule of record, deeper pipeline |
| FIR | 32 taps, one new sample per clock, placed **before** the FFT. Arbitrary (not necessarily symmetric) real coefficients, one set applied to I and to Q |
| FIR coefficients | 32 × signed 16-bit, Q1.15, runtime-programmable over a register bus. A new set takes effect whole, at an input frame boundary. See "Coefficient update" |
| FIR output | full-precision accumulation, then one convergent rounding by 2⁻¹⁵ and saturation to signed 16-bit |
| Numerical accuracy | SQNR ≥ 60 dB, as defined under "Numerical accuracy" |
| Library and supply | `sg13g2_stdcell`, 1.2 V ± 10 % (1.08 to 1.32 V), −40 to 125 °C |
| Signoff clock | **100 MHz (10.0 ns)**, post-route, as defined under "Timing" |
| Delay-line storage | FFT reorder buffer: two `RM_IHPSG13_1P_256x32_c2_bm_bist` PDK SRAM macros, one per bank, read synchronously in place of the FFT output register. FFT feedback delay lines, FIR delay line and both coefficient banks: flip-flops |
| AREA | **Deferred**, no bound. See "Area" |
| Physical signoff | as defined under "Physical signoff" |

## Stretch goals (not binding, no pass/fail)

| Row | Stretch |
|---|---|
| FFT size | 1024-point or runtime-selectable |
| Word width | 18-bit |
| SQNR | ≥ 70 dB |
| FIR | 64-tap or decimating |
| Clock | 150 MHz at the same corners and checks |

No power row exists. Power is not specified or claimed in v1.

## Coefficient update

The stream has no flush, so "no frame in flight" cannot be observed once
streaming has started. Updates therefore use a shadow bank and a commit.

- The register bus writes 32 **shadow** coefficients at any time without
  affecting the filter. A **commit** write sets a readable `pending` flag.
- The **active** set is replaced by the whole shadow set, in one step, for the
  first input sample 0 (input count modulo 256 = 0, counted from reset)
  accepted on a clock edge **after** the edge that accepted the commit. A commit
  on the same edge as a sample 0 applies from the next frame. `pending` then
  clears.
- Every FIR output sample of input frame *k*, `y[n] = Σ h[i]·x[n−i]`, uses the
  one set active for frame *k*, for all 32 taps. Input gaps and output
  back-pressure do not change which set that is.
- The sample history is **kept** across an update: the first 31 outputs of the
  new frame apply the new set to samples of the previous frame.
- Shadow writes and commits while `pending` is set are ignored. The shadow bank
  keeps its contents after a commit.
- `rst` clears the sample history, both banks (all zero) and `pending`. A set
  committed before the first sample applies to frame 0.
- With no further input, a commit stays pending and the last frame's tail stays
  in the pipeline, as upstream.

The register map is left to design.

**Required test.** Commit set A before the first sample; stream back-to-back
frames; during frame 1 write and commit set B under random input gaps and output
back-pressure. Frames 0 and 1 must match the model with A, frames 2 onward with
B, including the first 31 outputs of frame 2 against frame 1's history. A second
case commits on the edge that accepts a sample 0 and must apply one frame later.
Controls: a model that switches one sample early and one that clears the history
must each fail.

## Numerical accuracy

**Reference.** IEEE double precision. FFT: unscaled forward DFT of the same
integer input frame, with the candidate's 1/256 scale undone. FIR: direct-form
convolution with the same quantized coefficients `h/32768`, no rounding or
saturation. Chain: double-precision DFT of the double-precision FIR output.

**Metric.** `10·log10(Σ|ref|² / Σ|ref − out|²)` per 256-sample frame. A suite's
figure is its **minimum** over 100 frames. All figures are simulated.

**Suites.** `FS` = 32767. Stimuli are rounded to integers and clipped to ±FS.
The floor applies at these amplitudes only; SQNR falls with input level.

| Suite | Sets | Definition | 60 dB floor |
|---|---|---|---|
| tone | `tone50`, `tone90` | upstream [`sim/vectors.py`](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/sim/vectors.py): one tone at bin 32.3, 0.5 / 0.9 FS | **binds** |
| noise | `random50`, `random70` | upstream: uniform random I/Q, 0.5 / 0.7 FS | **binds** |
| multi-tone | `multitone50`, `multitone90` | four equal tones at bins 11.3, 47.7, −30.2, −101.6, peak sum 0.5 / 0.9 FS, random phases (generator: [`sqnr.py`](decision-records/DR-0001-evidence/sqnr.py)) | **binds** |
| impulse | `impulse50`, `impulse90` | one nonzero complex sample per frame, magnitude 0.5 / 0.9 FS, random phase and position (same file) | **reported only**; output must match the fixed-point model bit for bit |

The impulse exemption departs from the README draft. The pinned arithmetic
reaches 41.99 / 46.69 dB on these sets (simulated), so the draft's floor cannot
be met with 16-bit output. DR-0001 gives the alternative.

**Which results must meet the floor.**

- FFT alone: every binding set.
- FIR alone: every binding set, with coefficient set A (near-identity:
  `h0=32767`, others 0) and set B (32-tap Hamming-windowed-sinc low-pass,
  cutoff 0.25 of the sample rate: `c_n = 0.5·sinc(0.5·(n − 15.5))·(0.54 − 0.46·cos(2πn/31))`
  with `sinc(x) = sin(πx)/(πx)`, `h_n = round(32767·c_n / Σc)`).
- FIR → FFT chain: every binding set with coefficient set A. With set B the
  chain figure is reported, not held.
- Any other coefficient set: RTL bit-exact against the model. No SQNR claim.

**Range.** FFT inputs must stay inside the no-overflow range. Upstream observed
no overflow for random I/Q up to 0.92 FS and for tones up to 1.00 FS
(simulated, borrowed). The structural worst-case bound is 0.707 FS per
component. Outside the range the FFT may wrap; this includes FIR output that
saturates or exceeds it.

**Controls.** Each suite runs with at least one negative control (a corrupted
coefficient, twiddle or output sample) that must fail.

## Timing

Post-route STA on the routed netlist with extracted parasitics and propagated
clock. SRAM macros are timed with the PDK's Liberty views.

| Corner | Standard cells | SRAM macro | Required checks |
|---|---|---|---|
| slow | `slow_1p08V_125C` | `slow_1p08V_125C` | setup, hold, minimum clock pulse width |
| typical | `typ_1p20V_25C` | `typ_1p20V_25C` | setup, hold, minimum clock pulse width |
| fast | `fast_1p32V_m40C` | qualified at −40 °C as defined below | setup, hold, minimum clock pulse width |

**The fast corner cannot be signed off today.** The pinned PDK's fast SRAM
Liberty is `fast_1p32V_m55C`, and nothing on record shows that it bounds the
macro at −40 °C. A run that mixes it with −40 °C cells is reported, not counted:
it can leave cell-to-SRAM and SRAM-to-cell paths at −40 °C unverified. The
corner stays open until one of these is recorded:

1. a 1.32 V, −40 °C macro Liberty view from the PDK or a recorded
   characterization, covering the applicable timing arcs and clock pulse-width
   requirements, or
2. characterization at 1.32 V and both −55 and −40 °C, over the slew and load
   ranges used. Bound clock-to-output and every timed input's setup and hold,
   applying any adverse difference as an STA margin for the corresponding
   check. Also characterize each applicable minimum high- or low-pulse
   requirement over clock slew. Enforce any stricter −40 °C minimum in the
   propagated-clock pulse-width check and record the resulting slack.

At each corner, setup and hold must each have worst slack ≥ 0 and total
negative slack = 0, with all endpoints constrained and zero max-capacitance
or max-transition violations. **Minimum pulse width is a separate pass
condition.** Use the propagated rising and falling edges at each clock pin
with a Liberty pulse-width constraint, including `A_CLK` on both SRAM banks.
For each applicable high or low check the delivered width must meet the
characterized minimum (slack ≥ 0). Record the source waveform, covered pins
and checks, and required width, actual width and slack for the worst of each
type. Account for inactive pins by their mode constraints (e.g. tied-off BIST).
Missing coverage leaves the corner open. Report the limiting corner for each
check.

Use these standalone constraints at each corner. The 10.0 ns clock has
rising/falling source edges at 0/5 ns, with 0.20 ns setup uncertainty and
0.05 ns hold uncertainty. Apply 2.0 ns input and output delays to the
respective non-clock signal ports. Set both rise and fall transitions at
every signal input, including the source clock, to 0.05 ns in STA. Apply
0.30 pF of external capacitive load per signal output in addition to the
extracted on-chip parasitics. Archive the applied SDC with the timing
reports. Integration into a larger design requires STA with that design's
actual clock, interface delays, input drive and output loads.

## Area

The README's AREA row is **deferred**: no area bound is set. It is set by a
later decision record from the first placed SG13G2 layout containing the FFT,
the FIR and the SRAM macros. Until then every area figure is a report.
DR-0001 gives exploratory estimates.

## Equivalence

All must hold. "Pinned reference" is the upstream fixed-point model and RTL at
the commit above, extended by this repo's FIR model.

1. **RTL against the pinned reference:** bit-exact samples and frame markers
   over full back-to-back frames, with random input gaps, output
   back-pressure and mid-frame reset. This covers the SRAM wrapper. Latency may
   differ from upstream's 532 clocks only if the figure is recorded.
2. **RTL against the synthesized netlist:** formal equivalence.
3. **Post-route netlist against the synthesized netlist** that was the input to
   place-and-route (identified by hash): formal equivalence, with SRAM macros
   as black boxes whose every pin is a compare point. Pass is zero unproven and
   zero unmatched points; a mutated netlist must fail.
4. **Post-route netlist simulation:** at least three back-to-back frames,
   bit-exact against the pinned reference.

## Physical signoff

Run on the final GDS, including SRAM macros. Records name the tool, deck and
PDK versions.

| Check | Pass condition |
|---|---|
| DRC | The full native IHP SG13G2 DRC runs below complete on the final hierarchy with zero unwaived violations. Each waiver needs a decision record |
| LVS | `klt lvs` with `reference.form: "gate-level-verilog"`: `status: "match"` **and** `power_connectivity.status: "match"` |
| ERC | `klt erc --deck sg13g2` with `VDD` and `VSS` declared `"kind": "supply"` over every strap layer. Require `erc_status: "clean"`, one electrical island per supply, distinct islands for `VDD` and `VSS`, and `erc.supply_short` checked with zero findings. Macro pins `VDD!` and `VDDARRAY!` are on `VDD`, `VSS!` on `VSS` |
| Well ties | The same `klt erc` run must declare and check both contact-qualified tie classes as defined below, with zero `erc.missing_tie` findings |
| PDN | `power.pdn: true`, `power.tapless: true` with `power.tapcell_master: null`, `power.placed.status: "complete"`, filler cells placed, and straps reaching every SRAM macro supply pin |

**DRC coverage.** Use `klt drc --engine klayout` to run the equivalent of the
pinned PDK's full `run_drc.py --antenna` on the final top cell. Run the main
`ihp-sg13g2.drc` tables (including FEOL, BEOL, pin, off-grid, angle and
forbidden layers), `sg13g2_maximal.drc`, `density.drc` and `antenna.drc`,
with their applicable rules enabled. Both SRAM instances must resolve to layout
geometry. A curated or minimum deck alone, an abstract macro, a skipped deck
or a partial run leaves DRC open. Use the [IHP-Open-PDK decks at `e73adb40`](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.tech/klayout/tech/drc).

Archive the final GDS hash and top cell, the resolved SRAM master and both
instance paths, the PDK revision, native deck paths, effective switches and
rule-value file. Keep the completed log and result database or equivalent
rule-level report for each deck. Require known coverage against the reviewed
rule-category manifest for each deck and configuration (e.g.
`--expect-rule-categories-file`). A `coverage_unknown` result leaves signoff
open. Account for each waiver by rule and location.

As a regression control, run the same maximal-deck settings on a hierarchical
fixture containing a 0.20 × 0.20 µm Metal1 square. Its 0.04 µm² area must
trigger `M1.d` (minimum 0.09 µm²).

**ERC well-tie coverage.** Declare the n-well tap to `VDD` as `Activ`
excluding `pSD` and the substrate tap to `VSS` as `Activ` with `pSD`.
Both tie declarations must set `through` to the declared `Cont` cut
(GDS 6/0) and `connect_to` to `Metal1` (8/0). This requires a drawn
contact between diffusion and metal at each credited tap. Require
`missing_tie_checked: true`, both classes under `erc_coverage.checked`,
and no `erc.missing_tie` entry under `skipped` or `inapplicable`. The
declaration must have no `ties_disclosure`. Archive the ERC specification
with the final-layout report so the contact and rail declarations can be
verified.

The ERC regression uses intact rails and both contacts, then removes only
the substrate contact or bridges the two rails with both contacts intact.
The intact fixture must pass. The two mutations must respectively report
`erc.missing_tie` on `VSS` and `erc.supply_short` between `VDD` and
`VSS`.

[`flow/README.md`](../flow/README.md) also asks for a named tapcell master.
`sg13g2_stdcell` ships no tap or endcap cells, so for this block that item is
replaced by: `tapcell_master: null` with `tapless: true` in the place-and-route
report, and the "Well ties" row above.
