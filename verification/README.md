# verification

cocotb testbenches. Recorded results are append-only evidence.

## Production RTL

From a clean checkout:

```sh
git clone https://github.com/2AMLogic/sky130-dsp-fft UPSTREAM
git -C UPSTREAM checkout 8f494934badf32b5900df83c4e80617b8ca66405
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --python 3.12 \
  --with numpy==2.6.0 --with cocotb==2.0.1 \
  python verification/run.py UPSTREAM WORK
```

`WORK` is a scratch directory outside the checkout. `--jobs N` sets the number
of parallel simulations (default 2). The run takes a few minutes.

Prerequisites:

- Git, [uv](https://docs.astral.sh/uv/) and Icarus Verilog 13.0.
- Python 3.12, NumPy 2.6.0 and cocotb 2.0.1, which the command above provides.
- Network access for the two PDK SRAM models of IHP-Open-PDK
  `e73adb4045731ddec21634146d536380057f6a26`, or `--sram-dir DIR` with local
  copies. Either way their SHA-256 must match the pinned revision. An installed
  PDK of another release does not.

The command exits nonzero if the upstream checkout is at any other revision or
has local changes under `rtl/` or `sim/`, if a nominal check fails, if a
negative control does not fail as required, or if a binding SQNR figure is below
60 dB.

## What runs

Expected samples come from the repository FIR model
(`spec/decision-records/DR-0001-evidence/fir_model.py`) and the pinned upstream
fixed-point FFT model. All simulation is zero-delay with the PDK behavioural
SRAM models (`-DFUNCTIONAL`).

- **Controls** (`controls` in `test_dsp.py`, top `dsp_chain`): the specification's
  coefficient-update sequence; random input gaps and output back-pressure;
  stalls at reorder-bank swaps; reset mid-frame with a commit pending, followed
  by complete frames; rounding ties and both saturation limits. Handshake,
  markers, pending readback, every FIR sample and every FFT bin are checked.
  Trailing bins are observed by accepting follow-on zeros.
- **Mutations**, applied to copies of the RTL and required to fail: coefficient
  switch one sample early, history cleared at a commit, wrong SRAM bank select.
- **Suites**: eight names, 100 unstalled frames each, for the FFT alone
  (`fft256_stream`) and the chain with sets A and B. FIR samples are observed at
  the FFT input. Each run checks one sample per clock, the latency, and bit
  exactness, and SQNR is computed from the RTL samples.
- **Per-suite corruption control**: one coefficient is corrupted in the RTL only.

## Results

[`results/`](results/) holds one file per recorded run.

These results say nothing about timing, synthesis or layout.
