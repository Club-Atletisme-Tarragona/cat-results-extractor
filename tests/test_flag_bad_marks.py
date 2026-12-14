"""Unit tests for scripts/flag_bad_marks.py (METHODOLOGY.md phases 1+2).

The two filters are advisory and conservative: they must flag only marks
that beat a world-record-level ceiling or beat, by >2%, the best stored
value of every other row in the same comparison group. These tests pin
the decision logic on synthetic rows and legacy-format snippets seen in
the 2015 sheets.
"""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from flag_bad_marks import (  # noqa: E402
    BETTER_MARGIN,
    classify,
    detect_category,
    detect_sex,
    group_key,
    parse_performance,
    ceiling_for,
    flag_row,
)


def row(discipline, performance, path="a.json", idx=0, short_track=None):
    r = {"discipline": discipline, "performance": performance,
         "athlete_name": "TEST ATHLETE", "is_short_track": short_track,
         "_path": path, "_idx": idx}
    return r


class TestClassify(unittest.TestCase):
    def test_legacy_uppercase_with_category(self):
        # Real 2015 rendering: distance + Catalan gender noun, spaced out.
        self.assertEqual(classify("60 METRES LLISOS                             ALEVI FEMENÍ"),
                         ("llisos", 60.0))
        self.assertEqual(classify("600 METRES LLISOS                         ALEVI FEMENÍ"),
                         ("llisos", 600.0))

    def test_abbr_and_dot_forms(self):
        self.assertEqual(classify("60 m.ll. Aleví Femení"), ("llisos", 60.0))
        self.assertEqual(classify("60 metres llisos"), ("llisos", 60.0))

    def test_hurdles_keep_height(self):
        self.assertEqual(classify("60 metres tanques (0.50)"), ("tanques", (60.0, 0.5)))
        self.assertEqual(classify("110m vallas MASC. AL"), ("tanques", (110.0, None)))

    def test_field_weights_separate_groups(self):
        self.assertEqual(classify("Pes (2 Kg)"), ("pes", 2.0))
        self.assertEqual(classify("Pes (3 Kg)"), ("pes", 3.0))
        self.assertEqual(classify("PES Infantil Femení                               2 kg"),
                         ("pes", 2.0))
        self.assertEqual(classify("Javelina (500 g)"), ("javelina", 500.0))

    def test_jumps_and_walk(self):
        self.assertEqual(classify("SALT DE LLARGADA                              INFANTIL FEMENÍ"),
                         ("llargada", None))
        self.assertEqual(classify("Alçada"), ("alçada", None))
        self.assertEqual(classify("Perxa"), ("perxa", None))
        self.assertEqual(classify("Triple"), ("triple", None))
        self.assertEqual(classify("1000 metres marxa"), ("marxa", 1000.0))

    def test_combined_and_relay_are_skipped(self):
        self.assertEqual(classify("Pentathlon Masculí"), ("combined", None))
        self.assertEqual(classify("4x100 metres llisos"), ("relay", None))

    def test_group_key_separates_sex_category_and_track(self):
        a = group_key("60 METRES LLISOS INFANTIL FEMENÍ", False)
        b = group_key("60 METRES LLISOS INFANTIL MASCULÍ", False)
        c = group_key("60 METRES LLISOS INFANTIL FEMENÍ", True)
        d = group_key("60 METRES LLISOS ALEVI FEMENÍ", False)
        self.assertNotEqual(a, b)   # sex matters
        self.assertNotEqual(a, c)   # indoor/outdoor matters
        self.assertNotEqual(a, d)   # category matters
        self.assertIsNone(group_key("Pentathlon", False))

    def test_sex_and_category_detection(self):
        self.assertEqual(detect_sex("60 m.ll. aleví femení"), "F")
        self.assertEqual(detect_sex("60 metres llisos masculí"), "M")
        self.assertEqual(detect_sex("60 metres llisos"), "")
        self.assertEqual(detect_category("60 METRES LLISOS INFANTIL FEMENÍ"), "infantil")
        self.assertEqual(detect_category("Pes (2 Kg)"), "")


class TestParsePerformance(unittest.TestCase):
    def test_modern_formats(self):
        self.assertEqual(parse_performance("11.45", "llisos"), 11.45)
        self.assertEqual(parse_performance("7,57", "llargada"), 7.57)
        self.assertAlmostEqual(parse_performance("3:53.86", "llisos"), 233.86)
        self.assertAlmostEqual(parse_performance("0:53:47.50", "marxa"), 3227.50)

    def test_legacy_formats_in_2015_sheets(self):
        # 2'00"85 quote format and comma-decimal minute forms are stored
        # in seasons/2015/json and must parse, not be skipped.
        self.assertAlmostEqual(parse_performance("2'00\"85", "llisos"), 120.85)
        self.assertAlmostEqual(parse_performance("1:05,44", "llisos"), 65.44)

    def test_status_and_points_are_skipped(self):
        for p in ("DNS", "DNF", "DQ", "NP", "RET", "", None):
            self.assertIsNone(parse_performance(p, "llisos"))
        self.assertIsNone(parse_performance("3458", "combined"))  # bare integer


class TestCeiling(unittest.TestCase):
    def test_track_ceilings(self):
        self.assertAlmostEqual(ceiling_for("llisos", 100.0), 9.8)
        # 110 m hurdles ceiling sits above the men's WR (12.80)
        self.assertGreater(ceiling_for("tanques", (110.0, None)), 12.8)
        # 60 m bound is 7.5 s: WR is 7.36 s; the old 8.0 s sat inside the
        # real junior range (7.6-7.99 s) and flagged genuine marks.
        self.assertAlmostEqual(ceiling_for("tanques", (60.0, 0.5)), 7.5)

    def test_field_ceilings(self):
        self.assertAlmostEqual(ceiling_for("llargada", None), 9.2)
        self.assertAlmostEqual(ceiling_for("pes", 2.0), 25.0)

    def test_hammer_is_not_shot_put(self):
        # 'Martell pesat' contains 'pes'; the substring order used to give
        # it the 25 m shot-put ceiling (real hammer marks are 40-80 m).
        self.assertEqual(classify("Martell pesat (4 Kg)"), ("martell", None))

    def test_marxa_has_no_ceiling(self):
        self.assertIsNone(ceiling_for("marxa", 1000.0))


class TestFlagRow(unittest.TestCase):
    def test_ceiling_hit_on_impossible_mark(self):
        r = row("Llargada", "9.60")
        flags = [f for f, _ in flag_row(r, group_key("Llargada", False), {})]
        self.assertIn("ceiling_hit", flags)

    def test_track_ceiling_is_about_impossibly_fast_times(self):
        # 5.90 s for 60 m is faster than any human: below the WR-level floor.
        r = row("60 metres llisos", "5.90")
        flags = [f for f, _ in flag_row(r, group_key("60 metres llisos", False), {})]
        self.assertIn("ceiling_hit", flags)
        # A normal youth time must NOT be flagged (the inverted-comparison bug).
        r = row("60 metres llisos", "7.85")
        self.assertEqual(flag_row(r, group_key("60 metres llisos", False), {}), [])

    def test_plausible_mark_not_flagged(self):
        r = row("Llargada", "6.85")
        self.assertEqual(flag_row(r, group_key("Llargada", False), {}), [])

    def test_real_junior_60m_hurdles_are_not_flagged(self):
        # 2015 PoC: 7.88 / 7.90 s are real junior marks (the club DB holds
        # validated 7.6-7.99 s); the old 8.0 s ceiling flagged them.
        for mark in ("7.88", "7.90"):
            r = row("60 metres tanques (0.50)", mark)
            self.assertEqual(flag_row(r, group_key("60 metres tanques (0.50)", False), {}), [])

    def test_hammer_marks_are_not_flagged_as_shot_put(self):
        r = row("Martell pesat (4 Kg)", "45.00")
        self.assertEqual(flag_row(r, group_key("Martell pesat (4 Kg)", False), {}), [])

    def test_better_than_best_above_margin(self):
        # Others in the group top out at 7.00; 7.30 is >2% better.
        ref = {group_key("Llargada", False): [(7.00, "b.json", 0)]}
        r = row("Llargada", "7.30", path="a.json", idx=0)
        flags = dict(flag_row(r, group_key("Llargada", False), ref))
        self.assertIn("better_than_best", flags)

    def test_within_margin_not_flagged(self):
        ref = {group_key("Llargada", False): [(7.00, "b.json", 0)]}
        r = row("Llargada", "7.10", path="a.json", idx=0)  # 1.4% better
        flags = dict(flag_row(r, group_key("Llargada", False), ref))
        self.assertNotIn("better_than_best", flags)

    def test_track_better_means_smaller(self):
        ref = {group_key("60 metres llisos", False): [(7.20, "b.json", 0)]}
        r = row("60 metres llisos", "7.00", path="a.json", idx=0)  # >2% faster
        flags = dict(flag_row(r, group_key("60 metres llisos", False), ref))
        self.assertIn("better_than_best", flags)
        r2 = row("60 metres llisos", "7.15", path="a.json", idx=1)  # 0.7% faster
        self.assertNotIn("better_than_best",
                         dict(flag_row(r2, group_key("60 metres llisos", False), ref)))

    def test_own_row_never_compared_against_itself(self):
        key = group_key("Llargada", False)
        ref = {key: [(7.30, "a.json", 0)]}  # the candidate IS the stored best
        r = row("Llargada", "7.30", path="a.json", idx=0)
        self.assertNotIn("better_than_best", dict(flag_row(r, key, ref)))

    def test_margin_is_exactly_the_documented_two_percent(self):
        self.assertEqual(BETTER_MARGIN, 0.02)


if __name__ == "__main__":
    unittest.main()