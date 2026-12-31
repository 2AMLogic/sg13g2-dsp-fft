# Target specification

Status: RATIFIED

The merge of this PR ratifies this specification only after the independent EE
and market keys approve its current head, as [`CLAUDE.md`](../CLAUDE.md)
requires. Ratification covers every binding row below, with AREA deferred.
The 100 MHz clock remains proposed. The SQNR row is met in simulation with the
four-fraction-bit format of
[DR-0002](decision-records/DR-0002-fraction-bits.md), which replaces the 16-bit
FFT boundaries of DR-0001. See both records for the rationale and evidence.

The evidence includes a behavioral FIR fixture connected to the pinned FFT
RTL. The integrated SG13G2 implementation and its physical signoff are open.

The v1 target serves fixed-resolution spectrum monitoring on a continuous
complex baseband stream. The programmable FIR selects the band of interest
before the fixed 256-bin spectrum calculation.

Pinned upstream reference ("upstream"):
[`sky130-dsp-fft` at `8f494934`](https://github.com/2AMLogic/sky130-dsp-fft/tree/8f494934badf32b5900df83c4e80617b8ca66405).
Its own spec is proposed, not ratified. It supplies the **FFT only**: it has no
FIR RTL, FIR model or integrated FFT + FIR reference.

## Binding rows

| Row | Target |
|---|---|
| FFT size | Fixed 256-point complex transform for v1, forward, natural output order |
| Streaming rate | 1 complex sample per clock, back-to-back frames, `valid`/`ready` handshake with output frame first/last markers. Input frames are counted from reset |
| FFT input / output | Signed 20-bit I + 20-bit Q with four fraction bits (Q16.4), fixed. The block's sample input (the FIR input) is signed 16-bit I + 16-bit Q; a sample fed to the FFT alone has zero fraction bits. No runtime-selectable I/O modes in v1 |
| FFT growth and scaling | `stage_widths=21,22,23,24,25,26,27,28` (1 bit/stage), `twiddle_width=16`, three-multiply complex product, convergent rounding, output reduced to 20 bits (net scale 1/256). Upstream's schedule with four more bits throughout, following upstream [decision 0006](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/spec/decisions/0006-growth-schedule.md) (operator-selected) and its [fixed-point model](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/sim/fixedpoint_model.py) |
| FFT input range and overflow | The integrator must keep FFT inputs within 0.707 FS (FS = 32767 input units, fraction bits aside) per component for the worst-case no-overflow guarantee, including the FIR output when using the chain. The FFT wraps on overflow and exposes no overflow flag |
| FFT RTL configuration | upstream generator at the pinned commit with [`rtl/params/fft256.pipeline4.q4.params`](../rtl/params/fft256.pipeline4.q4.params) (sha256 `9fe4fae8…518ea9`): upstream `fft256.pipeline4.params` with every data width four bits wider. Wrapper data ports widened to match |
| FIR | 32 taps, one new sample per clock, placed **before** the FFT. Arbitrary (not necessarily symmetric) real coefficients, one set applied to I and to Q |
| FIR coefficients | 32 × signed 16-bit, Q1.15, runtime-programmable over a register bus. A new set takes effect whole, at an input frame boundary. See "Coefficient update" |
| FIR output | Full-precision accumulation (37 signed bits suffice for 32 products), then one convergent rounding by 2⁻¹¹ (four fraction bits kept) and saturation to signed 20-bit Q16.4 |
| Numerical accuracy | SQNR ≥ 60 dB minimum per frame for the named tone, multi-tone, noise and impulse suites at their specified 0.5–0.9 FS amplitudes. SQNR falls at lower levels. Impulse output must also match the fixed-point model. Met in simulation; smallest binding figure 63.05 dB ([DR-0002](decision-records/DR-0002-fraction-bits.md)) |
| Library and supply | Target operating envelope for qualification: `sg13g2_stdcell`, 1.2 V ± 10 % (1.08 to 1.32 V), −40 to 125 °C. See [Timing](#timing) for the open SRAM qualification |
| Delay-line storage | FFT reorder buffer: two `RM_IHPSG13_1P_256x48_c2_bm_bist` PDK SRAM macros, one per bank, read synchronously in place of the FFT output register. FFT feedback delay lines, FIR delay line and both coefficient banks: flip-flops |
| Physical signoff | Final-GDS DRC, power-aware LVS/ERC, placed PDN and synthesized and post-route equivalence, as defined below. Closure open |

## Proposed and deferred rows

| Row | Status | Closure evidence |
|---|---|---|
| Signoff clock | **100 MHz (10.0 ns) proposed**, or 100 Msample/s complex at one sample per clock | Extracted setup, hold, pulse-width and electrical checks, plus qualified SRAM cycle time at all three corners. Requires qualified −40 °C SRAM data timing and output transitions. See [Timing](#timing) |
| AREA | **Deferred**, no bound | The first placed layout reports the core footprint and the cell and macro areas |

## Stretch goals (not binding, no pass/fail)

| Row | Stretch |
|---|---|
| FFT size | 1024-point or runtime-selectable |
| SQNR | ≥ 70 dB |
| FIR | 64-tap or decimating |
| Clock | 150 MHz at the same corners and checks |

Power is outside the v1 specification.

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

**Required test.** Commit set A before the first sample. Stream back-to-back
frames with input gaps and backpressure, and write and commit set B during
frame 1. Frames 0 and 1 must match the model with A, then frame 2 must use B,
including its first 31 outputs that draw on frame 1's history. Commit A again
on the edge that accepts frame 3's sample 0 after a stall. Frame 3 must still
use B, and frame 4 must use A from sample 0, even if that sample is stalled
before acceptance. Exercise mid-frame reset, rounding ties and positive and
negative saturation. Mutations that switch one sample early or clear history
at a commit must each fail.

## Numerical accuracy

**Reference.** IEEE double precision. Candidate codes are read as Q16.4
(divided by 16). FFT: unscaled forward DFT of the same integer input frame,
with the candidate's 1/256 scale undone. FIR: direct-form
convolution with the same quantized coefficients `h/32768`, no rounding or
saturation. Chain: double-precision DFT of the double-precision FIR output.

**Metric.** `10·log10(Σ|ref|² / Σ|ref − out|²)` per 256-sample frame. A suite's
figure is its **minimum** over 100 frames. Each suite starts with zero FIR
history and keeps history between its frames. This deterministic simulation
metric covers the named input vectors and seeds. Its scope is digital
accuracy, with no process-variation or manufacturing-yield claim.

**Suites.** `FS` = 32767. Stimuli are rounded to integers and clipped to ±FS.
The floor applies at these amplitudes only; SQNR falls with input level.

| Suite | Sets | Definition | 60 dB floor |
|---|---|---|---|
| tone | `tone50`, `tone90` | upstream [`sim/vectors.py`](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/sim/vectors.py): one tone at bin 32.3, 0.5 / 0.9 FS | **binds** |
| noise | `random50`, `random70` | upstream: uniform random I/Q, 0.5 / 0.7 FS | **binds** |
| multi-tone | `multitone50`, `multitone90` | four equal tones at bins 11.3, 47.7, −30.2, −101.6, peak sum 0.5 / 0.9 FS, random phases (generator: [`sqnr.py`](decision-records/DR-0001-evidence/sqnr.py)) | **binds** |
| impulse | `impulse50`, `impulse90` | one nonzero complex sample per frame, magnitude 0.5 / 0.9 FS, random phase and position (same file) | **binds**; output must also match the fixed-point model bit for bit |

With 16-bit FIR and FFT outputs the impulse sets missed the floor (DR-0001).
DR-0002 records the four-fraction-bit repair and its simulated figures; chain
set B reaches 19.14 / 24.86 dB on `impulse50` / `impulse90`. A change to the
interface, scaling or requirement needs a decision record and both reviews.

**Configurations subject to the floor.** These apply to all four suite
families.

- FFT alone.
- FIR alone with coefficient set A (near-identity:
  `h0=32767`, others 0) and set B (32-tap Hamming-windowed-sinc low-pass,
  cutoff 0.25 of the sample rate: `c_n = 0.5·sinc(0.5·(n − 15.5))·(0.54 − 0.46·cos(2πn/31))`
  with `sinc(x) = sin(πx)/(πx)`, `h_n = round(32767·c_n / Σc)`).
- FIR → FFT chain with coefficient set A. With set B report the chain figure.
- Any other coefficient set: RTL bit-exact against the model. No SQNR claim.

**Range.** The 0.707 FS per-component bound is the general no-overflow
guarantee for arbitrary FFT input, including programmable FIR output. The
named suites retain their stated amplitudes and pass criteria when samples
exceed that bound. For example, `tone90` reaches 29,490 codes per component
and still has to meet its 60 dB floor. Outside the guarantee, an arbitrary
input sequence may wrap. Upstream observed no overflow for random I/Q up to
0.92 FS and tones up to 1.00 FS in its simulated vectors.

**Controls.** Each suite runs with at least one negative control (a corrupted
coefficient, twiddle or output sample) that must fail.

## Timing

100 MHz remains proposed pending complete extracted STA.

Post-route STA on the routed netlist with extracted parasitics and propagated
clock. SRAM macros are timed with the PDK's Liberty views.

| Corner | Standard cells | SRAM macro | Required checks |
|---|---|---|---|
| slow | `slow_1p08V_125C` | `slow_1p08V_125C` | setup, hold, minimum clock pulse width, SRAM cycle time |
| typical | `typ_1p20V_25C` | `typ_1p20V_25C` | setup, hold, minimum clock pulse width, SRAM cycle time |
| fast | `fast_1p32V_m40C` | qualified at −40 °C as defined below | setup, hold, minimum clock pulse width, SRAM cycle time |

**The fast corner cannot be signed off today.** The pinned PDK's fast SRAM
Liberty is `fast_1p32V_m55C`, and nothing on record shows that it bounds the
macro at −40 °C. A run that mixes it with −40 °C cells is reported, not counted:
it can leave cell-to-SRAM and SRAM-to-cell paths at −40 °C unverified. The
corner stays open until one of these is recorded:

1. a 1.32 V, −40 °C macro Liberty view from the PDK or a recorded
   characterization, covering the applicable timing arcs, `A_DOUT` rise
   and fall transition tables, and clock pulse-width requirements over the
   routed load and input slew ranges, or
2. characterization at 1.32 V and both −55 and −40 °C over the routed load
   and input slew ranges, including the slew delivered at `A_CLK`. Bound
   early and late clock-to-output delay and every timed input's setup and
   hold at −40 °C, and carry any adverse difference into the corresponding
   STA check. Bound the fastest and slowest `A_DOUT` rise and fall transitions
   at −40 °C over those ranges. Use those transition bounds in min/max STA
   at the macro outputs and through the receiving bank mux and downstream
   paths. Include the resulting slews in the transition checks at the
   affected pins. Record the slew measurement thresholds, the routed loads
   and input slews covered, and how the timing models apply the bounds.
   Also characterize the applicable minimum high and low pulse widths over
   clock slew. Enforce any stricter −40 °C minimum in the propagated-clock
   pulse-width check and record the resulting slack.

**SRAM cycle time.** At every signoff corner, including 1.32 V at −40 °C,
provide a qualified minimum access period covering consecutive reads,
consecutive writes and both read/write turnarounds at the bank swap. Use a
qualified macro limit or back-to-back access characterization in the actual
mode (`A_DLY=1`, BIST off) over the routed clock waveforms, input slews and
output loads. Characterization must check correct read data and write/readback
with representative address and data changes, including the first access
after a stall. At both banks, require the shortest delivered rising-edge
spacing for each access sequence to meet its qualified minimum, accounting
for clock variation. Record the per-corner coverage, required spacing,
delivered spacing and slack. Missing limits or failing sequences leave the
100 MHz row open. The cycle-time check is independent of individual data
paths and high/low pulse-width checks.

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
the FIR and the SRAM macros. That layout must report the core bounding box
and its area, standard-cell area, SRAM footprint and placement utilization.
DR-0001 and DR-0002 give exploratory estimates for planning.

## Equivalence

All must hold before signoff. Equivalence for the integrated SG13G2 layout is
open. "Pinned reference" is the upstream fixed-point model and RTL at the
commit above, at the widths of this repo's parameter file, extended by this
repo's FIR model.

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

Closure is open until the integrated layout and its complete evidence exist.
Run these checks on the final GDS, including both SRAM macros and their supply
connections. Records name the tool, deck and PDK versions.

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
