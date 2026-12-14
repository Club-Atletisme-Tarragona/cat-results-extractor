"""Regression tests for the plausibility floors (check_plausibility.check_result)."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from check_plausibility import check_result  # noqa: E402


class TestHurdleFloor(unittest.TestCase):
    def test_real_junior_60m_hurdles_pass_the_floor(self):
        # The WR is 7.36 s. The old 1.5 s hurdle premium put the 60 m floor
        # at 7.9 s and flagged real junior marks (2015 PoC: 7.88, 7.90 s).
        for mark in ("7.88", "7.90"):
            r = {"discipline": "60 metres tanques (0.50)", "performance": mark}
            self.assertIsNone(check_result(r))

    def test_impossibly_fast_60m_hurdles_still_fail(self):
        r = {"discipline": "60 metres tanques (0.50)", "performance": "6.00"}
        self.assertIsNotNone(check_result(r))


if __name__ == "__main__":
    unittest.main()
