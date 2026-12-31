# SPDX-License-Identifier: Apache-2.0
import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace

import fir_model
import numpy as np
from fir_chain import N, fraction_bits, report_sqnr, score


def run_report(results):
    output = io.StringIO()
    with redirect_stdout(output):
        status = report_sqnr(results)
    return status, output.getvalue()


class ImpulseConformanceTest(unittest.TestCase):
    def test_inclusive_floor_and_report_only_chain_b(self):
        results = [("impulse50", config, 60.0, 0)
                   for config in ("FFT alone", "FIR A", "FIR B", "chain A")]
        results.append(("impulse50", "chain B", 0.0, 6))
        status, report = run_report(results)
        self.assertEqual(status, 0)
        self.assertIn("0.00 dB (frame 6): report only", report)
        self.assertIn("0 of 4 binding cases missed", report)

    def test_shifted_fir_a_impulse_and_later_misses(self):
        reference = np.zeros((2, N))
        reference[:, 1] = 16384
        candidate = reference.copy()
        candidate[1] = np.roll(candidate[1], 1)
        shifted = ("impulse50", "FIR A", *score(reference, candidate))
        self.assertEqual(run_report([shifted])[0], 1)
        results = [shifted,
                   ("impulse90", "FFT alone", 46.69, 54),
                   ("impulse90", "FIR B", 43.09, 6),
                   ("impulse90", "chain A", 46.67, 54)]
        status, report = run_report(results)
        self.assertEqual(status, 1)
        self.assertIn("-3.01 dB (frame 1): FAIL", report)
        self.assertIn("46.67 dB (frame 54): FAIL", report)
        self.assertIn("4 of 4 binding cases missed", report)


class FractionBitsTest(unittest.TestCase):
    def test_retaining_all_coefficient_bits_preserves_odd_codes_and_saturates(self):
        taps = np.zeros(32, dtype=np.int64)
        taps[0] = 1
        samples = np.array([[1, -1], [-3, 3]])
        np.testing.assert_array_equal(fir_model.fixed(samples, taps, frac=15), samples)
        taps[:] = -32768
        extremes = np.tile([-32768, 32767], (32, 1))
        np.testing.assert_array_equal(fir_model.fixed(extremes, taps, frac=15)[-1],
                                      [(1 << 30) - 1, -(1 << 30)])

    def test_model_rejects_unsupported_precision(self):
        taps, _ = fir_model.coefficient_sets()
        for frac in (-1, 16):
            with self.subTest(frac=frac), self.assertRaisesRegex(ValueError, "frac"):
                fir_model.fixed([[1, -1]], taps, frac=frac)

    def test_replay_widths_allow_quarter_lsb_control(self):
        for width in (16, 29):
            params = SimpleNamespace(input_width=width, output_width=width)
            self.assertEqual(fraction_bits(params), width - 16)
        for input_width, output_width in ((15, 15), (30, 30), (31, 31), (32, 32), (20, 19)):
            params = SimpleNamespace(input_width=input_width, output_width=output_width)
            with self.subTest(params=params):
                with self.assertRaisesRegex(ValueError, "equal and between 16 and 29"):
                    fraction_bits(params)

    def test_ties_to_even_and_saturation_at_four_fraction_bits(self):
        taps = np.zeros(32, dtype=np.int64)
        taps[0] = 1024  # gain 2^-5: odd samples tie at 4 fraction bits
        samples = np.array([[1, -1], [3, -3], [5, -5]])
        np.testing.assert_array_equal(fir_model.fixed(samples, taps, frac=4),
                                      [[0, 0], [2, -2], [2, -2]])
        taps[:] = -32768
        extremes = np.tile([-32768, 32767], (32, 1))
        np.testing.assert_array_equal(fir_model.fixed(extremes, taps, frac=4)[-1],
                                      [(1 << 19) - 1, -(1 << 19)])


if __name__ == "__main__":
    unittest.main()
