# SPDX-License-Identifier: Apache-2.0
"""Replay DR-0001 FIR, streaming and SQNR evidence against the pinned FFT.

Usage: uv run --no-project --with numpy==2.6.0 python fir_chain.py UPSTREAM WORK_DIR
[--params FILE]. The default is DR-0001's 16-bit pinned configuration. The
replay accepts equal input and output widths from 16 to 29 bits. Each extra
bit carries one fraction bit from the FIR output to the FFT output.
Requires Python, NumPy, Git and Icarus Verilog. Uses generated pipeline=4 RTL.
The completed replay exits 1 if any binding SQNR minimum misses the floor.
"""

import argparse
import random
import subprocess
import sys
from pathlib import Path

import fir_model
import numpy as np
from sqnr import FRAMES, N, suites

UPSTREAM_HEAD = "8f494934badf32b5900df83c4e80617b8ca66405"
PARAMS = "rtl/params/fft256.pipeline4.params"
SIGNAL_LATENCY = 532
SQNR_FLOOR_DB = 60
HERE = Path(__file__).resolve().parent


class Stimulus:
    """Write external handshakes and the independently computed FIR expectation."""

    def __init__(self, stream):
        self.file = stream
        self.accepted = 0

    def cycle(self, sample=(0, 0), fir=(0, 0), *, valid=0, ready=1,
              reset=0, command=(0, 0, 0), pending=-1):
        print(reset, valid, ready, *sample, *command, pending, *fir, file=self.file)
        if reset:
            self.accepted = 0
        elif valid and (ready or self.accepted < SIGNAL_LATENCY):
            self.accepted += 1

    def load(self, taps):
        for i, tap in enumerate(taps):
            self.cycle(command=(1, i, tap), pending=0)
        self.cycle(command=(2, 0, 0), pending=0)
        self.cycle(pending=1)

    def frame(self, samples, filtered, *, rng=None, commands=None, stall_first=False):
        commands = commands or {}
        for i, (sample, fir) in enumerate(zip(samples, filtered, strict=True)):
            command, pending = commands.get(i, ((0, 0, 0), -1))
            if rng and rng.randrange(4) == 0:
                self.cycle(ready=rng.randrange(2), pending=pending)
            if self.accepted >= SIGNAL_LATENCY and (
                (stall_first and i == 0) or (rng and rng.randrange(4) == 0)
            ):
                self.cycle(sample, valid=1, ready=0, pending=pending)
            self.cycle(sample, fir, valid=1, command=command, pending=pending)


def iq(z):
    return np.stack((z.real, z.imag), axis=-1).astype(np.int64)


def complex_samples(columns):
    return columns[..., 0] + 1j * columns[..., 1]


def fraction_bits(params):
    # The directed rounding test needs a tap worth 1/4 of an output LSB.
    max_width = 16 + fir_model.COEFF_FRAC_BITS - 2
    if params.input_width != params.output_width or not 16 <= params.input_width <= max_width:
        raise ValueError(
            f"input_width and output_width must be equal and between 16 and {max_width} "
            f"(got {params.input_width} and {params.output_width})"
        )
    return params.input_width - 16


def fir_fixed(model, samples, taps, start=0, stop=None):
    return fir_model.fixed(samples, taps, start, stop, frac=fraction_bits(model.p))


def stream_wrapper(upstream, work, width):
    """The upstream wrapper, with only its four data port widths changed."""
    source = upstream / "rtl/wrapper/fft256_stream.sv"
    if width == 16:
        return source
    text = source.read_text()
    if text.count("[15:0]") != 4:
        raise RuntimeError("expected four 16-bit data ports in the upstream wrapper")
    widened = work / source.name
    widened.write_text(text.replace("[15:0]", f"[{width - 1}:0]"))
    return widened


def fft_bins(model, samples):
    frames = samples.reshape(-1, N, 2)
    result = model.run(frames[..., 0], frames[..., 1])
    if result.total_shift != 8:
        raise RuntimeError(f"expected 1/256 FFT scale, got a shift of {result.total_shift}")
    return np.stack((result.re, result.im), axis=-1)


def change_bank(taps, first):
    return {first + i: ((1, i, tap), 0) for i, tap in enumerate(taps)}


def control_vectors(trace, model, a, b):
    """Directed bank edges, mid-frame reset, extrema and ties in both lanes."""
    rng = random.Random(18)
    prng = np.random.default_rng(47)
    trace.cycle(reset=1)
    trace.load(a)
    samples = prng.integers(-12000, 12001, (7 * N + 73, 2))
    schedule = (a, a, b, b, a, a, a, a)
    filtered = []
    for i, taps in enumerate(schedule):
        start = i * N
        stop = min(start + N, len(samples))
        filtered.append(fir_fixed(model, samples, taps, start, stop))
    trace.frame(samples[:N], filtered[0], rng=rng, commands={0: ((0, 0, 0), 1)})
    commands = change_bank(b, 70) | {
        200: ((2, 0, 0), 0), 201: ((1, 0, 0), 1), 202: ((2, 0, 0), 1),
    }
    trace.frame(samples[N:2*N], filtered[1], rng=rng, commands=commands)
    commands = {0: ((1, 0, 0), 1), 1: ((0, 0, 0), 0)} | change_bank(a, 64)
    trace.frame(samples[2*N:3*N], filtered[2], rng=rng, commands=commands)
    # Present sample zero under backpressure, then accept it with a commit.
    # The old bank still serves this frame. The new bank waits for frame 4.
    commands = {0: ((2, 0, 0), 0), 1: ((0, 0, 0), 1)}
    trace.frame(samples[3*N:4*N], filtered[3], rng=rng, commands=commands, stall_first=True)
    commands = {0: ((0, 0, 0), 1), 1: ((0, 0, 0), 0)}
    trace.frame(samples[4*N:5*N], filtered[4], rng=rng, commands=commands, stall_first=True)
    for i in (5, 6):
        trace.frame(samples[i*N:(i+1)*N], filtered[i], rng=rng)
    commands = change_bank(b, 0) | {38: ((2, 0, 0), 0), 72: ((0, 0, 0), 1)}
    trace.frame(samples[7*N:], filtered[7], rng=rng, commands=commands)
    before_reset = fft_bins(model, np.concatenate(filtered[:7])).reshape(-1, 2)
    yield before_reset[:trace.accepted - SIGNAL_LATENCY]

    trace.cycle(reset=1)
    # Commit the cleared shadow bank on sample zero. Both the cleared active
    # bank and the subsequent whole-bank update must give zero outputs.
    zeros = np.zeros(32, dtype=np.int64)
    frac = fraction_bits(model.p)
    half = zeros.copy()
    # Gains of 1/2 and 1/4 of an output LSB, so odd samples make rounding ties.
    half[0], half[-1] = 16384 >> frac, 8192 >> frac
    full = np.full(32, -32768, dtype=np.int64)
    samples = np.concatenate((prng.integers(-500, 501, (2 * N, 2)),
                              np.tile([[1, -1], [3, -3]], (N // 2, 1)),
                              np.tile([-32768, 32767], (N, 1))))
    samples[2*N-31:2*N] = 0
    filtered = []
    for i, taps in enumerate((zeros, zeros, half, full)):
        filtered.append(fir_fixed(model, samples, taps, i * N, (i + 1) * N))
    trace.frame(samples[:N], filtered[0], commands={0: ((2, 0, 0), 0), 1: ((0, 0, 0), 1)})
    trace.frame(samples[N:2*N], filtered[1], commands=change_bank(half, 64) | {
        0: ((0, 0, 0), 1), 1: ((0, 0, 0), 0), 200: ((2, 0, 0), 0),
    })
    trace.frame(samples[2*N:3*N], filtered[2], commands=change_bank(full, 64) | {
        0: ((0, 0, 0), 1), 200: ((2, 0, 0), 0),
    })
    trace.frame(samples[3*N:], filtered[3], commands={0: ((0, 0, 0), 1)})
    np.testing.assert_array_equal(filtered[2][:4], [[0, 0], [2, -2], [0, 0], [2, -2]])
    np.testing.assert_array_equal(filtered[2][31:35], [[2, -2], [1, -1], [2, -2], [1, -1]])
    limit = 1 << (15 + frac)
    np.testing.assert_array_equal(filtered[3][-1], [limit - 1, -limit])
    drain(trace, model, samples, full)
    yield fft_bins(model, np.concatenate(filtered)).reshape(-1, 2)

    # Seed nonzero delay history without producing an FFT bin. After reset,
    # a delayed tap makes any retained pre-reset sample immediately visible.
    trace.cycle(reset=1)
    priming = np.tile([10000, -9000], (31, 1))
    trace.frame(priming, np.zeros_like(priming))
    trace.cycle(reset=1)
    trace.load(half)
    samples = prng.integers(-500, 501, (N, 2))
    filtered = fir_fixed(model, samples, half)
    trace.frame(samples, filtered)
    drain(trace, model, samples, half)
    yield fft_bins(model, filtered).reshape(-1, 2)


def drain(trace, model, samples, taps):
    """The lock-step FFT needs more accepted samples to emit its last bins."""
    padding = np.zeros((SIGNAL_LATENCY, 2), dtype=np.int64)
    extended = np.concatenate((samples, padding))
    trace.frame(padding, fir_fixed(model, extended, taps, len(samples)))


def numerical_vectors(trace, model, frames, taps):
    trace.cycle(reset=1)
    samples = iq(frames).reshape(-1, 2)
    scale = 2 ** fraction_bits(model.p)
    if taps is None:
        filtered = samples * scale
        fir_reference = None
        fft_reference = frames
    else:
        trace.load(taps)
        filtered = fir_fixed(model, samples, taps)
        fir_reference = complex_samples(fir_model.ideal(samples, taps)).reshape(-1, N)
        fft_reference = fir_reference
    trace.frame(samples, filtered)
    drain(trace, model, samples, taps if taps is not None else np.zeros(32, dtype=np.int64))
    bins = fft_bins(model, filtered)
    fir_candidate = complex_samples(filtered).reshape(-1, N) / scale if taps is not None else None
    return bins.reshape(-1, 2), (fir_reference, fir_candidate), (
        np.fft.fft(fft_reference), complex_samples(bins) * N / scale,
    )


def score(reference, actual):
    signal = np.sum(np.abs(reference) ** 2, axis=-1)
    error = np.sum(np.abs(reference - actual) ** 2, axis=-1)
    if not np.all(signal > 0):
        raise RuntimeError("SQNR suite contains an all-zero reference frame")
    with np.errstate(divide="ignore"):
        db = 10 * np.log10(signal / error)
    return float(db.min()), int(db.argmin())


def report_sqnr(results):
    print(f"\nSQNR minimum over {FRAMES} frames per suite (zero-based worst frame)")
    binding_cases = misses = 0
    for suite, configuration, min_db, frame in results:
        if configuration == "chain B":
            verdict = "report only"
        else:
            binding_cases += 1
            if min_db >= SQNR_FLOOR_DB:
                verdict = "PASS"
            else:
                verdict = "FAIL"
                misses += 1
        print(f"{suite:12s} {configuration:9s} {min_db:6.2f} dB (frame {frame}): {verdict}")
    verdict = "FAIL" if misses else "PASS"
    print(f"SQNR conformance: {verdict} ({misses} of {binding_cases} binding cases missed {SQNR_FLOOR_DB} dB)")
    return 1 if misses else 0


def simulate(work, *flags, fails_with=None):
    args = ["vvp", "-n", "fir_chain.vvp", "+stimulus=stimulus.txt", "+expected=expected.txt", *flags]
    result = subprocess.run(args, cwd=work, check=False, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if fails_with is not None:
        if result.returncode != 1 or fails_with not in result.stdout:
            raise RuntimeError(f"{flags} did not fail with {fails_with!r}:\n{result.stdout}")
        return
    if result.returncode != 0:
        raise RuntimeError(result.stdout)
    return next(line for line in result.stdout.splitlines() if line.startswith("PASS:"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--params", type=Path, help=f"FFT parameter file (default: upstream {PARAMS})")
    args = parser.parse_args()
    upstream, work = args.upstream.resolve(), args.work_dir.resolve()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=upstream, text=True).strip()
    if head != UPSTREAM_HEAD:
        parser.error(f"expected upstream {UPSTREAM_HEAD}, got {head}")
    sys.path.append(str(upstream))
    from sim import fixedpoint_model as fm
    from sim import vectors

    params_path = args.params.resolve() if args.params else upstream / PARAMS
    try:
        params = fm.load_params(params_path)
        frac = fraction_bits(params)
    except ValueError as error:
        parser.error(str(error))
    work.mkdir(parents=True, exist_ok=True)
    rtl = work / "generated"
    subprocess.run([sys.executable, "-m", "rtl.gen", str(params_path), str(rtl)], cwd=upstream,
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["iverilog", "-g2012", "-s", "fir_chain_tb", "-o", "fir_chain.vvp",
                    f"-Pfir_chain_tb.FRAC={frac}",
                    str(HERE / "fir_chain_tb.sv"), str(stream_wrapper(upstream, work, params.input_width)),
                    *map(str, sorted(rtl.glob("*.v")))], cwd=work, check=True)

    a, b = fir_model.coefficient_sets()
    print(f"Pinned FFT {head}, pipeline={params.pipeline}; NumPy {np.__version__}", flush=True)
    if args.params:
        print(f"Params {args.params.name} sha256={params.sha256}, fraction bits={frac}", flush=True)
    with (work / "stimulus.txt").open("w") as stimuli, (work / "expected.txt").open("w") as expected:
        for bins in control_vectors(Stimulus(stimuli), fm.FixedPointFFT(params), a, b):
            np.savetxt(expected, bins, fmt="%d")
    print(f"Streaming and coefficient controls: {simulate(work)}", flush=True)
    for mode in ("early", "clear_history"):
        simulate(work, f"+{mode}", fails_with="FIR data mismatch")
        print(f"Streaming mutation {mode}: rejected", flush=True)

    results = []
    for name, frames in suites(vectors):
        frames = np.asarray(frames)
        if frames.shape != (FRAMES, N):
            raise RuntimeError(f"{name} has shape {frames.shape}, expected {(FRAMES, N)}")
        for bank, taps in (("FFT", None), ("A", a), ("B", b)):
            with (work / "stimulus.txt").open("w") as stimuli:
                bins, fir_score, fft_score = numerical_vectors(
                    Stimulus(stimuli), fm.FixedPointFFT(params, strict=True), frames, taps,
                )
            np.savetxt(work / "expected.txt", bins, fmt="%d")
            flags = ("+bypass",) if taps is None else ()
            bench = simulate(work, *flags)
            print(f"{name:12s} {bank:3s} bit-exact: {bench}", flush=True)
            if taps is not None:
                results.append((name, f"FIR {bank}", *score(*fir_score)))
            configuration = "FFT alone" if taps is None else f"chain {bank}"
            results.append((name, configuration, *score(*fft_score)))
            if bank == "A":
                simulate(work, *flags, "+corrupt_output", fails_with="FFT data mismatch")
                print(f"{name:12s} corrupted chain output: rejected", flush=True)
    return report_sqnr(results)


if __name__ == "__main__":
    sys.exit(main())
