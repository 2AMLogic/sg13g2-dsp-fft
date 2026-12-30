# SPDX-License-Identifier: Apache-2.0
"""DR-0001 evidence: simulated SQNR of the pinned upstream fixed-point model.

usage: python3 sqnr.py <sky130-dsp-fft checkout>   (needs numpy)

Every figure is simulated (model against double precision), FFT only.
"""
import dataclasses
import math
import sys

import numpy as np

sys.path.append(sys.argv[1])
from sim import fixedpoint_model as fm, reference, vectors  # noqa: E402

FS, N, FRAMES = 32767, 256, 100
P = fm.load_params(sys.argv[1] + "/rtl/params/fft256.params")


def quant(z):
    return np.clip(np.rint(z.real), -FS, FS) + 1j * np.clip(np.rint(z.imag), -FS, FS)


def multitone(frac):
    rng, t = np.random.default_rng(31), np.arange(N)
    return [quant(sum(frac / 4 * FS * np.exp(1j * (2 * math.pi * k * t / N + rng.uniform(0, 2 * math.pi)))
                      for k in (11.3, 47.7, -30.2, -101.6))) for _ in range(FRAMES)]


def impulse(frac):
    rng, out = np.random.default_rng(41), []
    for _ in range(FRAMES):
        phase = rng.uniform(0, 2 * math.pi)
        pos = rng.integers(N)
        f = np.zeros(N, complex)
        f[pos] = frac * FS * np.exp(1j * phase)
        out.append(quant(f))
    return out


def report(name, frames, output_width=16):
    model = fm.FixedPointFFT(dataclasses.replace(P, output_width=output_width))
    r = fm.score_set(model, frames)
    print(f"out={output_width} {name:12s} min_sqnr_db={r['min_sqnr_db']:.2f} overflow={r['overflow_components']}")


for name in vectors.VECTOR_SETS:
    report(name, vectors.generate_frames(name))
for pct in (50, 90):
    report(f"multitone{pct}", multitone(pct / 100))
for pct in (50, 90):
    for width in (16, 18, 20):
        report(f"impulse{pct}", impulse(pct / 100), width)
for pct in (25, 10):
    report(f"random{pct}", vectors.generate_swept_frames(vectors.VECTOR_SETS["random50"], pct / 100))
