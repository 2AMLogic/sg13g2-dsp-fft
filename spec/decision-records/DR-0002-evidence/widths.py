# SPDX-License-Identifier: Apache-2.0
"""DR-0002 evidence: impulse SQNR against FIR fraction bits and FFT output bits.

usage: python widths.py <sky130-dsp-fft checkout at 8f494934>   (needs numpy)

Model only (fixed point against double precision), no RTL. F is the number of
fraction bits on the FIR output and FFT input; E is the number added to the FFT
output. Binding configurations: FFT alone, FIR A, FIR B, chain A. Chain B is
report-only.
"""

import dataclasses
import sys
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).resolve().parents[1] / "DR-0001-evidence"))
import fir_model
from sqnr import N, suites

WIDTHS = ((0, 2), (0, 3), (3, 3), (3, 4), (4, 2), (4, 3), (4, 4), (5, 4))


def as_complex(columns):
    return (columns[..., 0] + 1j * columns[..., 1]).reshape(-1, N)


def sqnr(reference, actual):
    error = np.sum(np.abs(reference - actual) ** 2, axis=-1)
    return float(np.min(10 * np.log10(np.sum(np.abs(reference) ** 2, axis=-1) / error)))


def main():
    sys.path.append(sys.argv[1])
    from sim import fixedpoint_model as fm
    from sim import vectors

    pinned = fm.load_params(sys.argv[1] + "/rtl/params/fft256.pipeline4.params")
    a, b = fir_model.coefficient_sets()
    impulses = [(name, np.asarray(frames)) for name, frames in suites(vectors)
                if name.startswith("impulse")]
    print("F E suite      FFT alone  FIR A   FIR B   chain A  chain B (minimum SQNR, dB)")
    for f, e in WIDTHS:
        model = fm.FixedPointFFT(dataclasses.replace(
            pinned, input_width=16 + f, output_width=16 + e,
            stage_widths=tuple(w + f for w in pinned.stage_widths)), strict=True)

        def fft(samples):
            columns = samples.reshape(-1, N, 2)
            result = model.run(columns[..., 0], columns[..., 1])
            return (result.re + 1j * result.im) * 2.0 ** (result.total_shift - f)

        for name, frames in impulses:
            x = np.stack((frames.real, frames.imag), axis=-1).astype(np.int64).reshape(-1, 2)
            row = {"FFT": sqnr(np.fft.fft(frames), fft(x << f))}
            for bank, taps in (("A", a), ("B", b)):
                y = fir_model.fixed(x, taps, frac=f)
                reference = as_complex(fir_model.ideal(x, taps))
                row["FIR " + bank] = sqnr(reference, as_complex(y) / 2 ** f)
                row["chain " + bank] = sqnr(np.fft.fft(reference), fft(y))
            print(f"{f} {e} {name:10s} {row['FFT']:7.2f} {row['FIR A']:8.2f} {row['FIR B']:6.2f}"
                  f" {row['chain A']:8.2f} {row['chain B']:8.2f}")


if __name__ == "__main__":
    main()
