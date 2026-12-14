#!/usr/bin/env python3
"""Quality gate for the weekly extraction flow (odd/tasks/new-data-quality-gate.md).

Classifies every row of the target season JSONs and acts on two tiers:

  IMPLAUSIBLE  -- a floor violation (scripts/check_plausibility.py) or a
                  ceiling_hit (scripts/flag_bad_marks.py): physically impossible
                  for the discipline. With --apply the row is quarantined to
                  seasons/<year>/quarantine/<name>.quarantine.json and removed
                  from the main JSON, so the nightly website import
                  (app:extractor:import-seasons) never sees it. The quarantine
                  file keeps the row visible with its reason -- nothing is
                  deleted (METHODOLOGY.md rule 2).
  SUSPICIOUS   -- better_than_best only: kept in the JSON and listed in
                  reports/quality_gate_latest.md for human review. Never
                  quarantined: a mark beating the club's stored best may be a
                  genuine improvement (METHODOLOGY.md: flags, not destruction).

Scope: files changed in the working tree by default (the weekly Action runs
this right after process_all.py); --season YEAR and --files override. Files
under json/imported/ are never touched (already imported).

Dry-run by default (repo convention): prints the verdicts, writes nothing.
--apply writes the quarantine files, rewrites the gated JSONs and the report.
Deterministic and idempotent: no timestamps in any output; re-running the
gate on an already-gated file is a no-op.

Historical seasons are ON HOLD (imported, pending validation on the main
website). Run this on new/changed data; an explicit --season on an old year
is a human decision, not a pipeline step.

Usage:
    python3 scripts/quality_gate.py                    # changed files, dry-run
    python3 scripts/quality_gate.py --apply            # changed files, apply
    python3 scripts/quality_gate.py --season 2026      # one season, dry-run

Exit codes: 0 clean or applied; 2 dry-run found implausible rows (loud for
humans); 1 internal error.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from check_plausibility import check_result as floor_violation  # noqa: E402
from flag_bad_marks import (  # noqa: E402
    BETTER_MARGIN,
    TIME_FAMILIES,
    build_reference,
    ceiling_for,
    group_key,
    parse_performance,
)

REPORT_PATH = os.path.join(REPO, "reports", "quality_gate_latest.md")


def classify_row(r, path, idx, ref):
    """Return (implausible_reasons, suspicious_reasons) for one stored row."""
    implausible, suspicious = [], []

    floor = floor_violation(r)
    if floor:
        implausible.append(f"floor: {floor}")

    key = group_key(r.get("discipline", ""), r.get("is_short_track"))
    if key is not None:
        family, spec = key[0], key[1]
        val = parse_performance(r.get("performance"), family)
        if val is not None:
            ceil = ceiling_for(family, spec)
            if ceil is not None:
                if family in TIME_FAMILIES:
                    if val < ceil:
                        implausible.append(f"ceiling: {val}s faster than the {ceil}s ceiling")
                elif val > ceil:
                    implausible.append(f"ceiling: {val} above the {ceil} ceiling")

            others = [v for (v, p, i) in ref.get(key, []) if not (p == path and i == idx)]
            if others:
                if family in TIME_FAMILIES:
                    best = min(others)
                    if val < best * (1 - BETTER_MARGIN):
                        suspicious.append(f"better_than_best: {val}s under the best other {best}s")
                else:
                    best = max(others)
                    if val > best * (1 + BETTER_MARGIN):
                        suspicious.append(f"better_than_best: {val} over the best other {best}")
    return implausible, suspicious


def is_gate_target(path):
    """Season JSON eligible for gating: not imported, not quarantine output."""
    p = path.replace(os.sep, "/")
    return (p.endswith(".json") and "/json/" in p
            and "/imported/" not in p and not p.endswith(".quarantine.json"))


def changed_files(repo=REPO):
    """Season JSONs modified or untracked in the working tree."""
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", "seasons/"],
        capture_output=True, text=True, cwd=repo,
    )
    files = []
    for line in out.stdout.splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        if line.startswith("!"):  # deleted: skip
            continue
        cand = os.path.join(repo, path)
        if is_gate_target(cand) and os.path.exists(cand):
            files.append(cand)
    return sorted(set(files))


def season_files(repo, season):
    return sorted(f for f in glob.glob(os.path.join(repo, "seasons", str(season), "json", "*.json"))
                  if is_gate_target(f))


def quarantine_path(main_path, repo=REPO):
    rel = os.path.relpath(main_path, repo)  # seasons/<year>/json/<name>.json
    parts = rel.split(os.sep)
    year = parts[1]
    qdir = os.path.join(repo, "seasons", year, "quarantine")
    stem = os.path.splitext(parts[-1])[0]
    return os.path.join(qdir, f"{stem}.quarantine.json")


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")  # repo convention: trailing newline
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def gate_file(main_path, ref, apply=False, repo=REPO):
    """Classify one file; with apply, quarantine implausible rows.

    Returns (implausible, suspicious) as lists of (row_index, row, reasons).
    Idempotent: an existing quarantine file is never overwritten.
    """
    with open(main_path, encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.get("results", [])
    implausible, suspicious = [], []
    for i, r in enumerate(rows):
        reasons, susp = classify_row(r, main_path, i, ref)
        if reasons:
            implausible.append((i, r, reasons))
        elif susp:
            suspicious.append((i, r, susp))

    if apply and implausible:
        qpath = quarantine_path(main_path, repo)
        if not os.path.exists(qpath):
            rel = os.path.relpath(main_path, repo)
            write_json(qpath, {
                "quarantined_from": rel,
                "event_name": data.get("event_name", ""),
                "event_date": data.get("event_date", ""),
                "event_src": data.get("event_src", ""),
                "quarantined_rows": [
                    {"row_index": i, "athlete_name": r.get("athlete_name", ""),
                     "discipline": r.get("discipline", ""),
                     "performance": r.get("performance", ""),
                     "reasons": reasons}
                    for (i, r, reasons) in implausible
                ],
                "results": [r for (_, r, _) in implausible],
            })
        impl_idx = {idx for (idx, _, _) in implausible}
        kept = [r for (i, r) in enumerate(rows) if i not in impl_idx]
        data["results"] = kept
        data["total_results"] = len(kept)
        write_json(main_path, data)
    return implausible, suspicious


def build_report(repo, results, scope):
    """Deterministic markdown report (no timestamps)."""
    lines = ["# Quality gate report", "",
             f"Scope: {scope}", f"Files checked: {len(results)}", ""]
    n_impl = sum(len(impl) for (_, impl, _) in results)
    n_susp = sum(len(susp) for (_, _, susp) in results)
    lines += [f"Implausible rows quarantined: {n_impl}",
              f"Suspicious rows kept: {n_susp}", ""]
    for (path, impl, susp) in results:
        if not impl and not susp:
            continue
        rel = os.path.relpath(path, repo)
        lines.append(f"## {rel}")
        for (i, r, reasons) in impl:
            lines.append(f"- QUARANTINED [{i}] {r.get('athlete_name', '')} | "
                         f"{r.get('discipline', '')} | {r.get('performance', '')} | "
                         f"{'; '.join(reasons)}")
        for (i, r, reasons) in susp:
            lines.append(f"- suspicious [{i}] {r.get('athlete_name', '')} | "
                         f"{r.get('discipline', '')} | {r.get('performance', '')} | "
                         f"{'; '.join(reasons)}")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    scope = ap.add_mutually_exclusive_group()
    scope.add_argument("--changed", action="store_true",
                       help="files changed in the working tree (default)")
    scope.add_argument("--season", help="all JSON files of one season")
    scope.add_argument("--files", nargs="+", help="explicit file list")
    ap.add_argument("--apply", action="store_true",
                    help="write quarantine files and rewrite gated JSONs")
    args = ap.parse_args(argv)

    if args.files:
        files = [f if os.path.isabs(f) else os.path.join(REPO, f) for f in args.files]
        files = [f for f in files if is_gate_target(f)]
        scope_desc = "explicit --files"
    elif args.season:
        files = season_files(REPO, args.season)
        scope_desc = f"--season {args.season}"
    else:
        files = changed_files(REPO)
        scope_desc = "changed files (git working tree)"

    if not files:
        print("quality gate: no files in scope")
        return 0

    # Reference = every stored row in every season (same reference the
    # better_than_best filter uses everywhere else).
    all_rows = []
    for f in sorted(glob.glob(os.path.join(REPO, "seasons", "*", "json", "*.json"))):
        if not is_gate_target(f):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            continue
        all_rows.extend((f, i, r) for i, r in enumerate(data.get("results", [])))
    ref = build_reference(all_rows)

    results = []
    for path in files:
        results.append((path, *gate_file(path, ref, apply=args.apply, repo=REPO)))

    n_impl = sum(len(impl) for (_, impl, _) in results)
    n_susp = sum(len(susp) for (_, _, susp) in results)
    print(f"quality gate ({scope_desc}): {len(files)} files, "
          f"{n_impl} implausible, {n_susp} suspicious")
    if args.apply:
        print(f"applied; report: {os.path.relpath(REPORT_PATH, REPO)}")
        with open(REPORT_PATH, "w", encoding="utf-8") as fh:
            fh.write(build_report(REPO, results, scope_desc) + "\n")
        return 0
    print("dry-run: nothing written (use --apply)")
    if n_impl:
        for (path, impl, _) in results:
            for (i, r, reasons) in impl:
                print(f"  IMPLAUSIBLE {os.path.relpath(path, REPO)} [{i}] "
                      f"{r.get('athlete_name', '')} {r.get('discipline', '')} "
                      f"{r.get('performance', '')}: {'; '.join(reasons)}")
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"quality gate error: {exc}", file=sys.stderr)
        sys.exit(1)