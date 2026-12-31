# SPDX-License-Identifier: Apache-2.0
"""Frame-scheduled direct-form FIR reference for DR-0001."""

from operator import index

import numpy as np

TAPS = 32
COEFF_FRAC_BITS = 15
SCALE = 1 << COEFF_FRAC_BITS


def coefficient_sets():
    near_unity = np.zeros(TAPS, dtype=np.int64)
    near_unity[0] = SCALE - 1
    n = np.arange(TAPS)
    lowpass = 0.5 * np.sinc(0.5 * (n - 15.5)) * np.hamming(TAPS)
    return near_unity, np.rint((SCALE - 1) * lowpass / lowpass.sum()).astype(np.int64)


def convolve(samples, taps, start, stop):
    """Apply one bank to two I/Q columns, including history before start."""
    history_start = max(0, start - (TAPS - 1))
    segment = samples[history_start:stop]
    offset = start - history_start
    return np.column_stack([np.convolve(column, taps)[offset:offset + stop - start]
                            for column in segment.T])


def fixed(samples, taps, start=0, stop=None, frac=0):
    """Compute exact signed products, round once to even, then saturate.

    The result has 16 integer bits and retains 0 to 15 fraction bits from
    the Q1.15 coefficients. Keeping all 15 requires only saturation.
    """
    frac = index(frac)
    if not 0 <= frac <= COEFF_FRAC_BITS:
        raise ValueError(f"frac must be between 0 and {COEFF_FRAC_BITS}")
    if stop is None:
        stop = len(samples)
    accum = convolve(np.asarray(samples, dtype=np.int64), taps, start, stop)
    step = SCALE >> frac
    rounded, remainder = np.divmod(accum, step)
    twice_remainder = 2 * remainder
    round_up = (twice_remainder > step) | ((twice_remainder == step) & (rounded % 2 == 1))
    limit = SCALE << frac
    return np.clip(rounded + round_up, -limit, limit - 1)


def ideal(samples, taps):
    """IEEE double-precision convolution with the same quantized coefficients."""
    return convolve(samples, taps / float(SCALE), 0, len(samples))
