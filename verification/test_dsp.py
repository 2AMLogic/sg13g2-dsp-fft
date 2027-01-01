# SPDX-License-Identifier: Apache-2.0
"""cocotb bench for the production chain (`dsp_chain`) and FFT (`fft256_stream`).

Launched by run.py, which sets DSP_UPSTREAM, DSP_PARAMS, DSP_SUITE, DSP_BANK and
DSP_OUT. Expected samples come from the repository FIR model and the pinned
upstream fixed-point FFT model. Every cycle checks handshake, markers, pending
readback and any live data against them.
"""

import os
from pathlib import Path

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

import fir_model
from fir_chain import fft_bins
from sim import fixedpoint_model as fm
from sim import vectors
from sqnr import FRAMES, N, suites

FFT_LATENCY = 532
FIR_STAGES = 6
CHAIN_LATENCY = FFT_LATENCY + FIR_STAGES
CTRL = 32
FRAC = 4
ZERO = np.zeros(32, dtype=np.int64)


def model():
    return fm.FixedPointFFT(fm.load_params(os.environ["DSP_PARAMS"]))


def fir(samples, taps, start=0, stop=None):
    return fir_model.fixed(samples, taps, start, stop, frac=FRAC)


def scheduled(samples, schedule):
    """FIR output with schedule[k] active for frame k."""
    return np.concatenate([fir(samples, taps, k * N, min((k + 1) * N, len(samples)))
                           for k, taps in enumerate(schedule) if k * N < len(samples)])


def bins_of(filtered):
    whole = len(filtered) // N * N
    return fft_bins(model(), filtered[:whole]).reshape(-1, 2)


def code(signal):
    """Signed value, or the raw bits if any is unknown (which then mismatches)."""
    value = signal.value
    return value.to_signed() if value.is_resolvable else str(value)


def writes(taps, first=0):
    return {first + i: (i, int(tap)) for i, tap in enumerate(taps)}


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.chain = dut._name == "dsp_chain"
        self.latency = CHAIN_LATENCY if self.chain else FFT_LATENCY
        self.stream = dut.u_fft if self.chain else dut
        self.check_pending = os.environ.get("DSP_NO_PENDING_CHECK") != "1"
        self.cycles = self.gaps = self.stalls = self.swap_stalls = 0
        self.total_fir = self.total_fft = self.pending_cycles = 0
        self.expect(np.zeros((0, 2)), np.zeros((0, 2)))
        cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    def expect(self, filtered, bins):
        """Expected FFT inputs and output bins, counted from the next reset."""
        self.filtered, self.bins = filtered.tolist(), bins.tolist()
        self.observed_fir, self.observed_bins = [], []
        self.accepted = self.received = 0
        self.pending = False
        self.first_accept = self.first_output = None

    async def cycle(self, sample=(0, 0), *, valid=0, ready=1, rst=0, write=None):
        dut = self.dut
        await FallingEdge(dut.clk)
        dut.rst.value = rst
        dut.in_valid.value = valid
        dut.out_ready.value = ready
        scale = 1 if self.chain else 1 << FRAC  # FFT alone: zero fraction bits
        dut.in_re.value = int(sample[0]) * scale
        dut.in_im.value = int(sample[1]) * scale
        if self.chain:
            dut.cfg_we.value = write is not None
            dut.cfg_addr.value = write[0] if write else CTRL
            dut.cfg_wdata.value = (write[1] & 0xFFFF) if write else 0
        await ReadOnly()
        self.cycles += 1
        if rst:
            return
        at = f"cycle {self.cycles}, input {self.accepted}, output {self.received}"
        in_ready = bool(ready or self.accepted < self.latency)
        out_valid = bool(valid and self.accepted >= self.latency)
        flags = (int(dut.in_ready.value), int(dut.out_valid.value),
                 int(dut.out_first.value), int(dut.out_last.value))
        wanted = (in_ready, out_valid, out_valid and self.received % N == 0,
                  out_valid and self.received % N == N - 1)
        assert flags == tuple(map(int, wanted)), f"handshake/marker mismatch at {at}: {flags} != {wanted}"
        accept = valid and in_ready
        if self.chain:
            if write is None and self.check_pending:
                got = int(dut.cfg_rdata.value)
                assert got == int(self.pending), f"pending readback {got} != {int(self.pending)} at {at}"
                self.pending_cycles += self.pending
            self.check_fir(valid, accept, at)
        # Live data is checked even while stalled, so it must also hold.
        if out_valid:
            got = [code(dut.out_re), code(dut.out_im)]
            assert self.received < len(self.bins), f"unexpected FFT transfer at {at}"
            assert got == self.bins[self.received], \
                f"FFT data mismatch at output {self.received}: {got} != {self.bins[self.received]}"
            if ready:
                if self.first_output is None:
                    self.first_output = self.cycles
                self.observed_bins.append(got)
                self.received += 1
                self.total_fft += 1
        self.stalls += bool(valid and not in_ready)
        self.gaps += bool(not valid)
        # Mirror the register bus: a commit cannot apply on its own edge.
        apply = self.pending and accept and self.accepted % N == 0
        if write and write[0] == CTRL and write[1] & 1 and not self.pending:
            self.pending = True
        if apply:
            self.pending = False
        if accept:
            if self.first_accept is None:
                self.first_accept = self.cycles
            self.accepted += 1

    def check_fir(self, valid, accept, at):
        consume = bool(valid and self.accepted >= FIR_STAGES)
        assert int(self.stream.in_valid.value) == int(consume), f"FFT input valid mismatch at {at}"
        if consume and accept:
            k = self.accepted - FIR_STAGES
            got = [code(self.stream.in_re), code(self.stream.in_im)]
            assert got == self.filtered[k], \
                f"FIR data mismatch at input {k}: {got} != {self.filtered[k]}"
            self.observed_fir.append(got)
            self.total_fir += 1

    async def reset(self, filtered, bins):
        # Reset arrives with live handshakes: it must win.
        for _ in range(3):
            await self.cycle((123, -456), valid=1, rst=1)
        self.expect(filtered, bins)

    async def load(self, taps):
        for address, tap in writes(taps).values():
            await self.cycle(write=(address, tap))
        await self.cycle(write=(CTRL, 1))
        await self.cycle()

    def at_bank_swap(self):
        value = self.stream.u_core.cw.value
        return value.is_resolvable and (int(value) & 0xFF) in (0, 0xFF)

    async def send(self, samples, *, rng=None, commands=None, stall=()):
        """Accept every sample once, with `commands` written on the same edge.

        With `rng`: random input gaps and output back-pressure, plus both at
        every reorder-bank swap. `stall` lists samples held back before
        acceptance.
        """
        commands = commands or {}
        swapped = None
        for i, sample in enumerate(samples.tolist()):
            live = self.accepted >= self.latency
            if rng is not None:
                while rng.random() < 0.2:
                    await self.cycle(ready=int(rng.integers(2)))
                if self.at_bank_swap() and swapped != self.accepted:
                    swapped = self.accepted
                    for _ in range(3):
                        await self.cycle(ready=0)
                        if live:
                            await self.cycle(sample, valid=1, ready=0)
                    self.swap_stalls += live
                while live and rng.random() < 0.2:
                    await self.cycle(sample, valid=1, ready=0)
            if i in stall:
                for _ in range(5):
                    # Before the pipeline fills only an input gap can stall.
                    await self.cycle(sample, valid=int(live), ready=0)
            await self.cycle(sample, valid=1, write=commands.get(i))

    def summary(self, name):
        text = (f"{name}: {self.total_fir} FIR samples, {self.total_fft} FFT bins, "
                f"{self.gaps} input gaps, {self.stalls} output stalls, "
                f"{self.swap_stalls} bank swaps stalled, {self.pending_cycles} pending readbacks")
        Path(os.environ["DSP_OUT"]).with_suffix(".txt").write_text(text + "\n")


def drained(samples, latency):
    """Accepted follow-on zeros that push the trailing bins out."""
    return np.concatenate((samples, np.zeros((latency, 2), dtype=np.int64)))


@cocotb.test()
async def controls(dut):
    """Coefficient update, gaps, back-pressure, bank-swap stalls, reset, ties, saturation."""
    bench = Bench(dut)
    a, b = fir_model.coefficient_sets()
    prng, rng = np.random.default_rng(47), np.random.default_rng(18)

    # Segment 1: A on frames 0-1, B on 2-3, A from frame 4, then reset mid-frame.
    x = prng.integers(-12000, 12001, (7 * N + 73, 2))
    filtered = scheduled(x, (a, a, b, b, a, a, a, a))
    history_cleared = fir_model.fixed(x[2 * N:2 * N + 31], b, frac=FRAC)
    assert np.all(np.any(filtered[2 * N:2 * N + 31] != history_cleared, axis=1)[:8])
    await bench.reset(filtered, bins_of(filtered))
    await bench.load(a)
    commands = writes(b, N + 70)
    commands |= {N + 200: (CTRL, 1), N + 201: (0, 0), N + 202: (CTRL, 1)}  # last two ignored
    commands |= {2 * N: (0, 0)}  # pending on the applying edge: ignored
    commands |= writes(a, 2 * N + 64)
    commands |= {3 * N: (CTRL, 1)}  # same edge as sample 0: applies from frame 4
    commands |= writes(b, 7 * N)
    commands |= {7 * N + 38: (CTRL, 1)}  # left pending for reset to clear
    await bench.send(x, rng=rng, commands=commands, stall=(3 * N, 4 * N))
    assert bench.pending and bench.received == len(x) - CHAIN_LATENCY

    # Segment 2: cleared banks, then ties and both saturation limits.
    half, full = ZERO.copy(), np.full(32, -32768, dtype=np.int64)
    half[0], half[-1] = 1024, 512  # 1/2 and 1/4 of an output LSB on odd samples
    x = np.concatenate((prng.integers(-500, 501, (2 * N, 2)),
                        np.tile([[1, -1], [3, -3]], (N // 2, 1)),
                        np.tile([-32768, 32767], (N, 1))))
    x[2 * N - 31:2 * N] = 0
    padded = drained(x, CHAIN_LATENCY)
    filtered = scheduled(padded, (ZERO, ZERO, half, full, full, full, full))
    assert not filtered[:2 * N].any()
    assert filtered[2 * N:2 * N + 4].tolist() == [[0, 0], [2, -2], [0, 0], [2, -2]]
    assert filtered[4 * N - 1].tolist() == [(1 << 19) - 1, -(1 << 19)]
    await bench.reset(filtered, bins_of(filtered)[:len(x)])
    commands = {0: (CTRL, 1)}  # commits the reset shadow bank
    commands |= writes(half, N + 64)
    commands |= {N + 200: (CTRL, 1)}
    commands |= writes(full, 2 * N + 64)
    commands |= {2 * N + 200: (CTRL, 1)}
    await bench.send(padded, rng=rng, commands=commands)
    assert bench.received == len(x)

    # Segment 3: nonzero history without any output, reset, then a delayed tap.
    priming = np.tile([10000, -9000], (31, 1))
    await bench.reset(np.zeros_like(priming), np.zeros((0, 2)))
    await bench.send(priming)
    x = prng.integers(-500, 501, (N, 2))
    padded = drained(x, CHAIN_LATENCY)
    filtered = fir(padded, half)
    await bench.reset(filtered, bins_of(filtered)[:len(x)])
    await bench.load(half)
    await bench.send(padded, rng=rng)
    assert bench.received == len(x)
    assert bench.swap_stalls >= 10 and bench.stalls and bench.gaps
    bench.summary("controls")


def suite_frames(name):
    for suite, frames in suites(vectors):
        if suite == name:
            frames = np.asarray(frames)
            assert frames.shape == (FRAMES, N)
            return frames
    raise ValueError(f"unknown suite {name}")


@cocotb.test()
async def suite(dut):
    """Unstalled back-to-back frames of one suite: one sample per clock, bit exact."""
    bench = Bench(dut)
    name, bank = os.environ["DSP_SUITE"], os.environ["DSP_BANK"]
    corrupt = os.environ.get("DSP_CORRUPT") == "1"
    frames = suite_frames(name)[:2 if corrupt else FRAMES]
    x = np.stack((frames.real, frames.imag), axis=-1).astype(np.int64).reshape(-1, 2)
    padded = drained(x, bench.latency)
    if bank == "FFT":
        taps = None
        filtered = padded << FRAC
    else:
        taps = fir_model.coefficient_sets()["AB".index(bank)]
        filtered = fir(padded, taps)
    await bench.reset(filtered, bins_of(filtered)[:len(x)])
    if taps is not None:
        loaded = taps.copy()
        if corrupt:
            loaded[0] -= 1  # the model keeps the right value
        await bench.load(loaded)
    start_gaps, start_cycle = bench.gaps, bench.cycles
    await bench.send(padded)
    assert bench.received == len(x)
    assert bench.gaps == start_gaps and not bench.stalls
    assert bench.cycles - start_cycle == len(padded), "not one accepted sample per clock"
    latency = bench.first_output - bench.first_accept
    assert latency == bench.latency, f"latency {latency}"
    saved = {"bins": np.array(bench.observed_bins)}
    if taps is not None:
        saved["fir"] = np.array(bench.observed_fir[:len(x)])
    np.savez(os.environ["DSP_OUT"], **saved)
    Path(os.environ["DSP_OUT"]).with_suffix(".txt").write_text(
        f"{len(x)} input samples, {bench.received} bins, latency {latency} clocks, "
        "1 sample/clock\n")
