# SPDX-License-Identifier: Apache-2.0
import io
import unittest
from contextlib import redirect_stdout

import numpy as np
from fir_chain import N, report_sqnr, score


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


if __name__ == "__main__":
    unittest.main()
