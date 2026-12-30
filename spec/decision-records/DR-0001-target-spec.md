# DR-0001: First target specification

Status: proposed

Date: 2026-12-30. Issue: #1. Covers: [`../target-spec.md`](../target-spec.md).
It changes spec rows, so it needs the EE review and the market review.

## Decisions put to review

1. Signoff clock stays at the draft's **100 MHz**, using upstream's
   `pipeline=4` configuration.
2. Storage baseline: **PDK SRAM for the FFT reorder buffer, flip-flops
   everywhere else.**
3. **Impulse** results are bit-exact and reported, not held to 60 dB.
4. **AREA** is deferred.
5. FIR details the draft left open: before the FFT, real coefficients, Q1.15,
   saturating output.

## Evidence and how far it goes

Recorded output: [`DR-0001-evidence/results-20261230.txt`](DR-0001-evidence/results-20261230.txt).
Reproduce with [`DR-0001-evidence/run.sh`](DR-0001-evidence/run.sh).

The SG13G2 figures are **exploratory**: Yosys mapping and, for blocks, OpenSTA
at a 10 ns ideal clock. No placement, wire load, clock tree, extraction or I/O
delay. Real timing will be worse by an amount not yet known. The scripts call
Yosys and OpenROAD directly, not klt; signoff runs use klt. PDK files are from
[IHP-Open-PDK `e73adb40`](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.ref).

## Source gap: there is no FIR to reuse

The README says the FIR RTL is reused from `sky130-dsp-fft`. At the pinned
commit that tree has no FIR RTL or model; its
[FIR source record](https://github.com/2AMLogic/sky130-dsp-fft/blob/8f494934badf32b5900df83c4e80617b8ca66405/spec/decisions/0005-fir-source.md)
is only a proposal, and it leaves real/complex coefficients and FIR position
open. Its recorded SQNR covers the FFT only. Issue #2, which described a
combined import, was closed as not planned for this reason. The FIR
requirement is **not** dropped: it has to be designed and verified here, and
all FIR and chain rows have no evidence.

Choices for the FIR, all assumptions for review:

- **Real coefficients.** The usual channel or anti-alias filter on I/Q data.
  It needs 64 real 16×16 multipliers; complex coefficients would need 96 to 128.
- **Before the FFT.** A time-domain filter on the sample stream.
- **Saturation.** Programmable taps can exceed unity gain, so wrapping is not
  acceptable at the FIR output. The FFT keeps upstream's no-saturation rule.
- **Q1.15.** Unity is not exactly representable (32767/32768).

Also note: upstream's growth schedule is operator-ruled, but its spec as a whole
is not ratified. The README's word "ratified" overstates it.

## Clock: 100 MHz

The draft target is 100 MHz with 150 MHz stretch. The proposal keeps both, so
nothing is relaxed. 100 MHz gives 100 Msample/s complex.

Pre-layout setup slack at 10 ns:

| Block | slow | typical | fast |
|---|---|---|---|
| counter → twiddle ROM → 22-bit complex multiplier, `pipeline=1` | **−6.19 ns** | **−0.44 ns** | +3.08 ns |
| same, `pipeline=4` | +1.11 ns | +4.27 ns | +6.19 ns |
| one FIR tap (16×16 multiply + 37-bit add) | +1.05 ns | +4.27 ns | +6.20 ns |
| reorder buffer in flops (not the proposed storage) | +5.96 ns | +7.43 ns | +8.32 ns |

So the upstream schedule of record (`pipeline=1`) is not expected to close
100 MHz, and `pipeline=4` is selected. It is the same arithmetic, emitted by the
same generator, with 532 clocks of latency instead of 523.

**Risk: 100 MHz is not demonstrated.** About 1 ns of margin at slow has to
absorb wires, clock skew and 0.2 ns uncertainty.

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
- The SRAM read is 5.02 to 5.44 ns clock-to-out at slow (Liberty table range),
  leaving about 4.3 ns for bank selection, routing and setup.
- 150 MHz (6.67 ns) is not met by either 8.67/8.73 ns block at slow.

**Needed to validate:** post-route STA of the integrated block at the three
corners. If it misses, the answer is design work; lowering the row needs a new
decision record.

The I/O delays and uncertainties in the spec are assumptions, not derived.

## Storage

### Access pattern, at one sample per clock

| Storage | Bits | Access every enabled clock | SRAM fit |
|---|---|---|---|
| Reorder buffer, 2 banks × 256 × 32 | 16,384 | one bank writes, the **other** bank reads | two single-port 256 × 32, exactly |
| SDF delay lines, depths 128, 64 … 1, width 34 to 48 | 9,164 | one read and one write each | needs two-port macros |
| FIR delay line and coefficients | about 1.5 k | all 32 taps in parallel | none |

Upstream's buffer reads combinationally; SRAM reads are synchronous. The wrapper
must issue the read address one enabled clock early and hold the output through
stalls. That is a change to storage only, checked by equivalence item 1.

### Macro views and qualification

The pinned PDK has GDS, LEF, CDL, Verilog and three-corner Liberty for
`RM_IHPSG13_1P_256x32_c2_bm_bist` (416.64 × 118.78 µm, 49,489 µm²), and a
one-cycle access. Caveats: the fast Liberty is −55 °C where the cells' is
−40 °C; no minimum-period value was found in the Liberty; BIST ports must be
tied off and `A_DLY` tied to 1. **No silicon qualification record or
klt DRC/LVS/ERC result for this macro was found or produced.**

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
  10 ns on Liberty numbers only.

**Fallback.** If the macro cannot pass DRC, LVS, ERC or timing, the reorder
buffer goes back to flops (the pinned RTL unchanged). That changes a spec row,
so it needs a new record.

**Checks that would confirm the baseline:** (a) klt DRC on the macro GDS, and
LVS and ERC on a small wrapper with the macro and its PDN; (b) the SRAM wrapper
passing equivalence item 1; (c) post-route STA of the address and read paths;
(d) placed area against the flop variant.

## Numerical floor

Simulated, FFT only, pinned model, minimum over 100 frames:

| Set | SQNR (dB) | Set | SQNR (dB) |
|---|---|---|---|
| `random50` | 65.65 | `multitone50` | 61.43 |
| `random70` | 68.60 | `multitone90` | 66.70 |
| `tone50` | 67.60 | `impulse50` | **41.99** |
| `tone90` | 72.75 | `impulse90` | **46.69** |

No set overflowed. The multi-tone and impulse sets were defined for this record.

- **Level dependence.** Uniform random at 0.25 FS gives 59.28 dB and at 0.1 FS
  51.65 dB. "≥ 60 dB" is a statement about the listed amplitudes, not about any
  input. A buyer with low-level signals should weigh this.
- **Impulse.** The output is scaled by 1/256, so an impulse becomes a flat
  spectrum of at most about 128 codes per bin, and rounding dominates. Special
  positions and values are exact or near-exact; choosing only those would hide
  the limit.
- **Alternative for the operator:** keep the draft's floor on impulse and widen
  the FFT output. At 20 bits the two sets reach 65.65 / 70.70 dB; 18 bits is not
  enough (54.94 / 60.10). This breaks the 16-bit output row and upstream
  bit-exactness. Not proposed.

FIR and chain figures do not exist. Sets A and B are chosen to test unity gain
and a typical low-pass; if the FIR study shows the floor cannot be met, that
returns here as a new record.

## AREA deferred

There is no placed layout, no FIR, and no market-derived area limit on record.
A number now would be a guess. The estimate above (roughly 2.7 mm² of cells and
macros, about two thirds of it FIR) is for planning. **Resolved by:** the first
placed SG13G2 layout with FFT, FIR and macros, then a record setting the bound.
The market review may instead require a limit now; if the FIR is too large,
the options are a symmetric or folded FIR, which narrows the "programmable"
requirement and needs its own record.

## Signoff definitions

`flow/README.md` expects a named tapcell master. The standard-cell LEF has no
tap or endcap macro, and the sibling
[`sg13g2-noc` flow](https://github.com/2AMLogic/sg13g2-noc/blob/64954b8b5960dd9e37cb419b6436de4d8c06bf01/layout/smoke/README.md)
records the same with `power.pdn: true`. The spec adapts that one item.
Whether klt LVS and ERC handle the SRAM macros is untested; a tool gap found
there is filed at `2AMLogic/klayout-tools`.

## Not established

- Any result on SG13G2 for this repo's RTL: none exists.
- That 100 MHz closes after layout.
- FIR implementation, accuracy, area (beyond one tap) and integration.
- SRAM macro signoff and silicon status.
- Power.
