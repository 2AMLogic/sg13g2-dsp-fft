# DR-0002: Four fraction bits to meet the impulse SQNR floor

Status: RATIFIED

The merge of this PR ratifies this record only after the independent EE and
market keys approve its current head.

Date: 2026-12-31. Issue: #7. Covers: [`../target-spec.md`](../target-spec.md).
It changes spec rows, so it needs the EE review and the market review.

## Problem

[DR-0001](DR-0001-target-spec.md) ratified the 60 dB per-frame floor and
recorded that the impulse suites miss it: FFT alone, FIR set B and chain set A.
The FFT miss comes from rounding its output to integers after the 1/256 scale.
The FIR miss comes from rounding its output to integers when a frame holds only
the small leading taps.

## Decision

Carry **four fraction bits** from the FIR output to the FFT output.

| Boundary | Before | After |
|---|---|---|
| Sample input (FIR input) | 16 + 16 bit integer | unchanged |
| FIR output and FFT input | 16 + 16 bit integer | 20 + 20 bit, Q16.4 |
| FFT stage widths | 17 to 24 | 21 to 28 |
| FFT output | 16 + 16 bit | 20 + 20 bit, Q16.4 |
| Net FFT scale | 1/256 | unchanged |
| Reorder buffer macro | two 256 × 32 | two 256 × 48 (8 bits per word unused) |

The integer part of every value keeps its old weight, so the conversion from
output code to magnitude changes only by the factor 16 of the fraction bits.
The twiddle width, rounding mode, butterfly order, pipeline setting, latency,
coefficients, suite vectors, metric and 60 dB limit are unchanged.

The FFT arithmetic is not edited. The upstream generator at the pinned commit
builds it from [`rtl/params/fft256.pipeline4.q4.params`](../../rtl/params/fft256.pipeline4.q4.params),
and the upstream fixed-point model reads the same file. The upstream stream
wrapper has fixed port widths, so the fixture changes its four `[15:0]` ranges
to `[19:0]` and nothing else.

## Evidence

[Record](DR-0002-evidence/results-20261231.txt). Simulation and model only.

| Minimum SQNR, dB (`impulse50` / `impulse90`) | 16-bit | 4 fraction bits |
|---|---|---|
| FFT alone | 41.99 / 46.69 | 65.65 / 70.70 |
| FIR alone, set B | 38.95 / 43.09 | 63.05 / 66.58 |
| Chain, set A | 41.96 / 46.67 | 65.51 / 70.07 |
| Chain, set B (report only) | 0.00 / 1.41 | 19.14 / 24.86 |

All 32 binding cases reach 60 dB. The smallest is 63.05 dB (FIR set B,
`impulse50`). The behavioural FIR fixture and the RTL generated at the new
widths match the model bit for bit over back-to-back frames on all eight
suites, and on the coefficient-update, stall, reset, tie and saturation
controls. A corrupted output sample and both bank-switch mutations are
rejected.

To replay, with the pinned upstream checkout and empty work directories:

```sh
export PYTHONDONTWRITEBYTECODE=1
uv run --no-project --with numpy==2.6.0 python \
  spec/decision-records/DR-0001-evidence/fir_chain.py UPSTREAM WORK \
  --params rtl/params/fft256.pipeline4.q4.params
uv run --no-project --with numpy==2.6.0 python \
  spec/decision-records/DR-0002-evidence/widths.py UPSTREAM
spec/decision-records/DR-0002-evidence/cost.sh UPSTREAM WORK2
```

The standalone FIR model can retain 0 to 15 fraction bits from the Q1.15
coefficients. The chain replay accepts equal FFT input and output widths
from 16 to 29 bits (0 to 13 fraction bits). Its directed rounding test needs
a tap worth one quarter of an output LSB, which requires two coefficient
fraction bits beyond the output precision. The default 16-bit replay
reproduces the six misses in DR-0001.

## Choice of width

[`widths.py`](DR-0002-evidence/widths.py) sweeps the FIR fraction bits and the
extra FFT output bits (model only).

- **FIR: four bits are needed.** With three, set B `impulse90` is 59.93 dB.
- **FFT output: three bits would pass**, by 0.6 dB (`impulse50` 60.61 dB,
  chain A 60.60 dB). Two miss (54.94 dB). Four are chosen so that FIR output,
  FFT input and FFT output share one format, with 5.5 dB margin on those
  cases. The SRAM macro is the same either way. Three would save one output
  bit per rail on the bus and in the output registers.

## Cost

| Item | 16-bit | 4 fraction bits |
|---|---|---|
| FFT cell area, all flops (synthesis) | 2.233 mm² | 2.736 mm² |
| FFT flops, all flops | 26,870 | 33,198 |
| Two SRAM macros (LEF) | 0.099 mm² | 0.142 mm² |
| SRAM clock-to-out, slow (Liberty) | 5.02 to 5.44 ns | 5.15 to 5.57 ns |
| Stage 1 twiddle path, slow setup slack at 10 ns | +1.76 ns | +1.13 ns |
| Stage 3 twiddle path | +1.51 ns | +0.51 ns |
| Stage 5 twiddle path | +0.71 ns | **+0.02 ns** |

Of the 6,328 added flops, 4,096 are the reorder buffer, which goes into SRAM.
FFT area with the SRAM reorder buffer has not been measured at the new width.
The FIR multipliers and accumulator are unchanged; its output register and
saturation grow by four bits per rail, and were not timed.

**The 100 MHz proposal is at serious risk.** The stage 5 path has 0.02 ns
left before wires, clock skew and the 0.20 ns setup uncertainty, so as built
it is not expected to close at slow. The clock row is proposed, not ratified,
and this record does not change it. With one bit of growth per stage, the
options are to demonstrate closure after placement, add a multiplier pipeline
stage (which changes latency), or lower the clock in a later record.

**Interface.** Consumers see 40 bits of I/Q in place of 32. A consumer that
rounds back to 16 bits gets the old resolution, and with it output that does
not meet the floor on impulses. It does not get the old output codes bit for
bit, because the data is rounded twice.

The 18-bit word-width stretch goal is removed, since the binding format is now
wider.

## Alternatives

- **Delay FFT stage growth.** At the same Q16.4 interface and latency,
  `stage_widths=20,20,20,20,21,22,23,24` passed all 32 binding cases and
  the bit-exact controls. The isolated stage 5 slow-corner slack was +0.71 ns
  and all-flop FFT area was 2.658 mm². Adopting this schedule would require
  revisiting the operator-selected growth rule and verifying integrated
  timing. [PR review experiment](https://github.com/2AMLogic/sg13g2-dsp-fft/pull/9#issuecomment-8267127167)
- **Widen only the FFT.** Leaves FIR set B at 38.95 dB, because the loss is
  already in its input.
- **Block floating point.** A per-frame exponent could keep 16-bit output
  words. It needs a wide reorder buffer anyway (the exponent is known only
  after the frame), an exponent sideband, a variable scale, new arithmetic
  outside the pinned generator, and a separate answer for the FIR output.
  It has not been modelled.
- **Lower or reinterpret the floor.** Ruled out by the operator on PR #5.

## Still open

The evidence is a behavioural FIR with generated FFT RTL. Production FIR and
SRAM wrapper RTL, synthesized and post-route equivalence, integrated timing
and all physical signoff remain open, as in DR-0001. The reorder bench was
rerun on the 256 × 48 behavioural macro at zero delay only. The new macro has
no DRC, LVS, ERC or silicon qualification on record. Chain set B and arbitrary
coefficient sets carry no SQNR claim.
