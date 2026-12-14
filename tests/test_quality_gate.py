"""Tests for scripts/quality_gate.py (odd/tasks/new-data-quality-gate.md T1/T3).

Pins the two-tier verdict (implausible -> quarantine, suspicious -> keep) and
the apply semantics: the quarantine file keeps the row visible with its
reason, the main JSON loses only the quarantined rows, total_results is
updated, and a second run is a no-op (idempotent, quarantine never
overwritten). Synthetic rows only -- no repo data is read.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from quality_gate import classify_row, changed_files, gate_file, is_gate_target, quarantine_path  # noqa: E402
from flag_bad_marks import group_key  # noqa: E402

LLARGADA_KEY = group_key("Llargada", False)
REF_WITH_LLARGADA_BEST = {LLARGADA_KEY: [(7.00, "other.json", 0)]}


def row(discipline, performance, **extra):
    return {"athlete_name": "TEST ATHLETE", "discipline": discipline,
            "performance": performance, **extra}


class TestClassifyRow(unittest.TestCase):
    def test_floor_violation_is_implausible(self):
        # The origin defect: a truncated 2:45.57 stored as 0:45.57 for 800m.
        impl, susp = classify_row(row("800 metres llisos", "0:45.57"),
                                  "a.json", 0, {})
        self.assertTrue(impl)
        self.assertTrue(impl[0].startswith("floor:"))

    def test_ceiling_hit_is_implausible(self):
        # 3.91 s for 80 m is faster than any human (2015 defect).
        impl, susp = classify_row(row("80 metres llisos", "3.91"),
                                  "a.json", 0, {})
        self.assertTrue(any(r.startswith("ceiling:") for r in impl))

    def test_field_ceiling_is_implausible(self):
        impl, _ = classify_row(row("Alçada", "7.29"), "a.json", 0, {})
        self.assertTrue(any(r.startswith("ceiling:") for r in impl))

    def test_better_than_best_alone_is_suspicious_not_implausible(self):
        impl, susp = classify_row(row("Llargada", "7.30"), "a.json", 0,
                                  REF_WITH_LLARGADA_BEST)
        self.assertEqual(impl, [])
        self.assertTrue(susp and susp[0].startswith("better_than_best:"))

    def test_ordinary_row_is_clean(self):
        impl, susp = classify_row(row("Llargada", "6.10"), "a.json", 0,
                                  REF_WITH_LLARGADA_BEST)
        self.assertEqual((impl, susp), ([], []))

    def test_status_mark_is_clean(self):
        impl, susp = classify_row(row("60 metres llisos", "DNS"), "a.json", 0, {})
        self.assertEqual((impl, susp), ([], []))


class TestScopeSelection(unittest.TestCase):
    def test_imported_and_quarantine_files_are_never_targets(self):
        self.assertFalse(is_gate_target("seasons/2026/json/imported/x.json"))
        self.assertFalse(is_gate_target("seasons/2026/quarantine/x.quarantine.json"))
        self.assertTrue(is_gate_target("seasons/2026/json/x.json"))

    def test_changed_files_picks_modified_and_untracked_season_jsons(self):
        import subprocess
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            # Hermetic identity: CI runners have no global git config.
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            json_dir = os.path.join(repo, "seasons", "2026", "json")
            os.makedirs(json_dir)
            # committed, then modified
            tracked = os.path.join(json_dir, "tracked.json")
            with open(tracked, "w") as fh:
                fh.write("{}")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
            with open(tracked, "a") as fh:
                fh.write(" ")
            # untracked new file + an imported file that must never be picked
            with open(os.path.join(json_dir, "new.json"), "w") as fh:
                fh.write("{}")
            os.makedirs(os.path.join(json_dir, "imported"), exist_ok=True)
            with open(os.path.join(json_dir, "imported", "old.json"), "w") as fh:
                fh.write("{}")
            found = {os.path.basename(f) for f in changed_files(repo)}
            self.assertEqual(found, {"tracked.json", "new.json"})


class TestGateFileApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.json_dir = os.path.join(self.repo, "seasons", "2026", "json")
        os.makedirs(self.json_dir)
        self.main_path = os.path.join(self.json_dir, "meet.json")
        self.write_main([
            row("Llargada", "6.10"),                       # clean
            row("80 metres llisos", "3.91"),               # implausible
            row("Llargada", "7.30"),                       # suspicious only
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def write_main(self, results):
        with open(self.main_path, "w", encoding="utf-8") as fh:
            json.dump({"event_name": "MEET", "event_date": "01/01/2026",
                       "total_results": len(results), "results": results},
                      fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    def read_main(self):
        with open(self.main_path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_dry_run_writes_nothing(self):
        impl, susp = gate_file(self.main_path, REF_WITH_LLARGADA_BEST, apply=False,
                               repo=self.repo)
        self.assertEqual(len(impl), 1)
        self.assertEqual(len(susp), 1)
        self.assertFalse(os.path.exists(quarantine_path(self.main_path, self.repo)))
        self.assertEqual(self.read_main()["total_results"], 3)

    def test_apply_quarantines_only_implausible_rows(self):
        gate_file(self.main_path, REF_WITH_LLARGADA_BEST, apply=True, repo=self.repo)
        data = self.read_main()
        # The implausible row is gone; the clean and suspicious rows stay.
        self.assertEqual(data["total_results"], 2)
        marks = [r["performance"] for r in data["results"]]
        self.assertEqual(marks, ["6.10", "7.30"])
        self.assertTrue(data["results"][1]["discipline"] == "Llargada")

        qpath = quarantine_path(self.main_path, self.repo)
        self.assertTrue(os.path.exists(qpath))
        with open(qpath, encoding="utf-8") as fh:
            q = json.load(fh)
        self.assertEqual(q["quarantined_from"], os.path.join("seasons", "2026", "json", "meet.json"))
        self.assertEqual(len(q["results"]), 1)
        self.assertEqual(q["results"][0]["performance"], "3.91")
        # 3.91 s for 80 m trips both the floor and the ceiling.
        self.assertTrue(any(r.startswith("ceiling:") for r in q["quarantined_rows"][0]["reasons"]))
        # Trailing-newline convention preserved.
        with open(self.main_path, encoding="utf-8") as fh:
            self.assertTrue(fh.read().endswith("}\n"))

    def test_apply_is_idempotent_and_never_overwrites_quarantine(self):
        gate_file(self.main_path, REF_WITH_LLARGADA_BEST, apply=True, repo=self.repo)
        qpath = quarantine_path(self.main_path, self.repo)
        with open(qpath, encoding="utf-8") as fh:
            before = fh.read()
        # Second pass: the implausible row is already gone -> no-op.
        impl, susp = gate_file(self.main_path, REF_WITH_LLARGADA_BEST, apply=True,
                               repo=self.repo)
        self.assertEqual(impl, [])
        self.assertEqual(len(susp), 1)  # suspicious row is kept and still reported
        with open(qpath, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)  # quarantine audit trail intact
        self.assertEqual(self.read_main()["total_results"], 2)


if __name__ == "__main__":
    unittest.main()