# sg13g2-dsp-fft

A streaming FFT and FIR DSP engine on the [IHP SG13G2](https://github.com/IHP-GmbH/IHP-Open-PDK) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — cocotb + Icarus for verification, Yosys and OpenROAD for implementation.

It implements a 1-sample-per-clock 256-point streaming complex fixed-point FFT paired with a 32-tap programmable FIR filter, checked against a double-precision reference model and taken through synthesis, placement, routing, multi-corner STA, and DRC/LVS signoff on `sg13g2_stdcell`. It is the IHP SG13G2 port of [`sky130-dsp-fft`](https://github.com/2AMLogic/sky130-dsp-fft).

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Just opened, specification phase.** Nothing is designed yet, nothing has been
taped out, and nothing has been measured.

**What does not exist yet:** no pinned RTL import, no cocotb/Icarus SQNR record, no SG13G2 synthesis or place-and-route recipe, and no GDS.

**Not being built yet, and what it waits on:**

- **Pinned RTL and scaling schedule.** Reuses the 256-point streaming FFT RTL and growth/scaling schedule from [`sky130-dsp-fft`](https://github.com/2AMLogic/sky130-dsp-fft) by pinned commit rather than redesigning the datapath. That project has no FIR RTL or model, so the 32-tap FIR has to be built here ([DR-0001](spec/decision-records/DR-0001-target-spec.md)).
- **SG13G2 PDN and delay-line storage.** Establish `sg13g2_stdcell` PDN strap geometry in `flow/` (issue #3). The storage baseline in [`spec/target-spec.md`](spec/target-spec.md) is PDK SRAM for the FFT reorder buffer and flip-flops elsewhere.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using IHP SG13G2, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #1)

The table below is the original draft. The specification that makes it precise,
and departs from it where stated (its `Status:` line says whether it is
ratified), is
[`spec/target-spec.md`](spec/target-spec.md).

| Parameter | Target | Stretch |
|---|---|---|
| FFT transform | 256-point complex streaming pipeline (`1 complex sample/clock`), ratified stage growth/scaling schedule from `sky130-dsp-fft` | 1024-point or runtime-selectable length |
| Word width | 16-bit I + 16-bit Q signed fixed-point input and output | 18-bit |
| Numerical accuracy (`SQNR`) | `SQNR ≥ 60 dB` across canonical tone, multi-tone, noise, and impulse suites vs double-precision reference | `SQNR ≥ 70 dB` |
| Programmable FIR stage | 32-tap symmetric/general FIR with 16-bit runtime-programmable coefficients | 64-tap or decimating FIR |
| Standard-cell library & supply | `sg13g2_stdcell`, 1.2 V ± 10 % (`1.08–1.32 V`), −40 °C to 125 °C | — |
| Signoff clock (`f_clk`, post-route STA slow corner) | OPEN. Draft target 100 MHz on `sg13g2_stdcell` (vs 50 MHz on SKY130 `hd`) | 150 MHz |
| Physical signoff | DRC clean, gate-level LVS match including power connectivity, `klt erc` single supply island, post-route gate-level netlist equivalence | — |
| AREA | Deferred; no bound until a placed layout exists ([`spec/target-spec.md`](spec/target-spec.md#area)) | — |

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read
centrally pinned instructions and record their reviews against the PR's current
head; once every review that applies approves that head, the PR merges without
prior operator sign-off (the operator holds a 24-hour post-merge veto, and
nothing posts `2am/ratification` here). The review instructions are not stored
in this repo, and a new push to the PR starts the reviews over.

## Repo layout

```
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
spec/          ratified spec + decision records
verification/  cocotb testbenches
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
