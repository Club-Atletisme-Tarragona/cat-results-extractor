"""Unit tests for scripts/cross_validate_ranking.py (METHODOLOGY.md phase 4).

Pins the event mapping between stored disciplines and Ranking ECAT prova
codes, the name normalization used for athlete matching, and the unit
alignment for throws (ranking prints grams, sheets print '1 Kg' or '500 g').
"""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from cross_validate_ranking import (  # noqa: E402
    map_ranking_prova,
    map_our_discipline,
    norm_name,
    match_type,
    classify_verdict,
)


class TestRankingProvaMapping(unittest.TestCase):
    def test_track_and_hurdles(self):
        self.assertEqual(map_ranking_prova("100_ll"), ("llisos", 100.0))
        self.assertEqual(map_ranking_prova("200_ll_ST"), ("llisos", 200.0))
        self.assertEqual(map_ranking_prova("60_mt_S16_F"), ("tanques", (60.0, None)))
        self.assertEqual(map_ranking_prova("1000_mm"), ("marxa", 1000.0))
        self.assertEqual(map_ranking_prova("1500_obs"), ("obstacles", 1500.0))

    def test_jumps(self):
        self.assertEqual(map_ranking_prova("Alçada"), ("alçada", None))
        self.assertEqual(map_ranking_prova("Llargada"), ("llargada", None))
        self.assertEqual(map_ranking_prova("Perxa"), ("perxa", None))
        self.assertEqual(map_ranking_prova("Triple"), ("triple", None))

    def test_throws_normalize_to_grams(self):
        self.assertEqual(map_ranking_prova("Pes_2kg"), ("pes", 2.0))
        self.assertEqual(map_ranking_prova("Disc_600g"), ("disc", 600.0))
        self.assertEqual(map_ranking_prova("Disc_S16_1kg"), ("disc", 1000.0))
        self.assertEqual(map_ranking_prova("Javelina_300grs"), ("javelina", 300.0))
        self.assertEqual(map_ranking_prova("Martell_3kg"), ("martell", 3.0))

    def test_out_of_scope_proves(self):
        self.assertEqual(map_ranking_prova("4x100"), ("relay", None))
        self.assertEqual(map_ranking_prova("Combinades_Hexatló_S16M"), ("combined", None))
        self.assertEqual(map_ranking_prova("Pilota_300g"), ("other", None))
        self.assertEqual(map_ranking_prova("2km_marxa_ruta_S12"), ("other", None))


class TestOurDisciplineMapping(unittest.TestCase):
    def test_units_aligned_with_ranking(self):
        # Stored '1 Kg' must become grams so it matches Disc_600g-style keys.
        self.assertEqual(map_our_discipline("Disc (1 Kg)"), ("disc", 1000.0))
        self.assertEqual(map_our_discipline("DISC (600 gr.)  ALEVI MASCULÍ"), ("disc", 600.0))
        self.assertEqual(map_our_discipline("Javelina (500 g)"), ("javelina", 500.0))
        self.assertEqual(map_our_discipline("Pes (2 Kg)"), ("pes", 2.0))
        # Martell weight extracted in kg, same as Martell_3kg.
        self.assertEqual(map_our_discipline("MARTELL CADET - JUVENIL FEMENÍ (3 KG.)"),
                         ("martell", 3.0))

    def test_hurdle_height_dropped(self):
        self.assertEqual(map_our_discipline("60 metres tanques (0.50)"), ("tanques", (60.0, None)))

    def test_legacy_uppercase_forms(self):
        self.assertEqual(map_our_discipline("60 METRES LLISOS   ALEVI FEMENÍ"), ("llisos", 60.0))
        self.assertEqual(map_our_discipline("1000 metres marxa"), ("marxa", 1000.0))

    def test_out_of_scope(self):
        self.assertIsNone(map_our_discipline("Pentathlon Masculí"))
        self.assertIsNone(map_our_discipline("4x100 metres llisos"))


class TestVerdict(unittest.TestCase):
    def test_confirmed_within_tolerance(self):
        self.assertEqual(classify_verdict(29.95, [29.95], "javelina"), "confirmed")
        self.assertEqual(classify_verdict(29.955, [29.95], "javelina"), "confirmed")

    def test_field_event_worse_than_ranking_best_is_consistent(self):
        # We store every attempt; the ranking stores the best. A shorter
        # attempt is not a contradiction.
        self.assertEqual(classify_verdict(3.38, [3.79], "llargada"), "consistent_slower")

    def test_field_event_better_than_ranking_best_is_contradicted(self):
        # A 7.29 m high jump beats the registered 1.50 m: corrupted value.
        self.assertEqual(classify_verdict(7.29, [1.50], "alçada"), "contradicted")

    def test_track_faster_than_ranking_best_is_contradicted(self):
        self.assertEqual(classify_verdict(3.91, [8.60], "llisos"), "contradicted")

    def test_track_slower_than_ranking_best_is_consistent(self):
        self.assertEqual(classify_verdict(185.41, [177.62], "llisos"), "consistent_slower")


class TestNameMatching(unittest.TestCase):
    def test_norm_strips_accents_and_punctuation(self):
        self.assertEqual(norm_name("Mireia López Urbano"), "MIREIA LOPEZ URBANO")
        self.assertEqual(norm_name("S. BO"), "S BO")

    def test_exact_and_token_match(self):
        rr = {"norm": norm_name("Mario Sánchez Alvarez"),
              "tokens": frozenset(["MARIO", "SANCHEZ", "ALVAREZ"])}
        # Sheet prints surname-first with a comma; ranking prints given-name-first.
        # Different order can only ever match on token sets, never exactly.
        self.assertEqual(match_type("Sánchez Alvarez, Mario", rr), "tokens")
        self.assertEqual(match_type("Mario Sanchez Alvarez", rr), "exact")
        self.assertEqual(match_type("ALVAREZ SANCHEZ MARIO", rr), "tokens")
        self.assertIsNone(match_type("Mireia López Urbano", rr))


if __name__ == "__main__":
    unittest.main()