#!/usr/bin/env python3
"""METHODOLOGY.md phases 1+2 flags for one season (advisory, read-only).

Implements the two conservative Mundo-Atletismo-style filters described in
METHODOLOGY.md, on top of our own stored data:

1. ``ceiling_hit`` (phase 1) -- a mark faster/further than a world-record-level
   ceiling for its discipline. Catches unit and event errors that the format
   checks in check_plausibility.py cannot see (its floors only catch values
   that are too slow). No World Athletics scoring tables are embedded (usage
   terms unverified, METHODOLOGY.md phase 1 note): the ceiling is a plain
   numeric bound per discipline, deliberately generous.

2. ``better_than_best`` (phase 2) -- a mark that beats, by more than 2%, the
   best stored value of every OTHER row in the same comparison group
   (discipline family + distance/weight + sex + category + short-track).
   Our seasons/2005..2026 JSONs are the historical reference. Flagged rows
   are pending manual decision; nothing is ever deleted or edited here
   (METHODOLOGY.md engagement rules 1 and 2).

Rows that are skipped entirely: status marks (DNS/DNF/DQ/...), pure integers
(positions, combined-event points), relays, unknown disciplines, and race
walks for the ceiling filter (no reliable WR-level bound for youth walks).

Usage:
    python3 scripts/flag_bad_marks.py --season 2015
    python3 scripts/flag_bad_marks.py --season 2015 --csv reports/flags_2015.csv

Exit code is always 0: this is an advisory report, not a gate.
"""
import argparse
import csv
import glob
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS_DIR = os.path.join(REPO, "reports")

STATUS_MARKERS = {"DNS", "DNF", "DQ", "RET", "RET.", "N.P.", "NP", "NM", "RT", ""}

# World-record-level ceilings, deliberately generous (WR + margin).
# A mark above these is physically wrong for its discipline, full stop.
CEILING_TRACK = {  # seconds
    60: 6.5, 80: 7.8, 100: 9.8, 200: 19.6, 300: 31.5, 400: 44.0,
    500: 57.0, 600: 70.0, 800: 104.0, 1000: 130.0, 1500: 212.0,
    2000: 295.0, 3000: 452.0, 5000: 780.0, 10000: 1620.0,
}
# Hurdle ceilings, directly (WR + hurdle premium + margin), keyed by distance.
# 60 m bound is 7.5 s: WR is 7.36 s; the old 8.0 s sat inside the real junior
# range (7.6-7.99 s) and flagged genuine marks (2015 PoC + club DB evidence).
CEILING_HURDLES = {60: 7.5, 80: 10.0, 100: 13.2, 110: 13.4, 200: 23.0, 300: 38.0, 400: 48.5}
CEILING_FIELD = {  # metres
    "llargada": 9.2, "alçada": 2.52, "perxa": 6.45, "triple": 18.8,
    "pes": 25.0, "disc": 80.0, "javelina": 105.0, "martell": 90.0,
}
# Families where "better" means a SMALLER value (times).
TIME_FAMILIES = {"llisos", "tanques", "obstacles", "marxa"}

BETTER_MARGIN = 0.02  # >2% better than the best other stored value


def _collapse(s):
    return re.sub(r"\s+", " ", s or "").strip()


def detect_sex(d):
    """Return 'F', 'M' or '' from a (lowercased) discipline string."""
    if re.search(r"femen|dones?\b|female", d):
        return "F"
    if re.search(r"mascul|homes\b|\bmasc\b|male\b", d):
        return "M"
    return ""


def detect_category(d):
    d = _collapse(d).lower()
    m = re.search(r"(alev[ií]|infantil|cadet|juvenil|absolu|sub\s?\d+|m-\d+|veteran|master)", d)
    return m.group(1).replace(" ", "") if m else ""


def classify(d):
    """Return (family, spec) where spec carries distance/weight/height.

    family is one of: combined, relay, unknown, or one of the field/track
    families below. spec is a float, tuple, or None -- part of the comparison
    group key, so 'Pes (2 Kg)' never compares against 'Pes (4 Kg)'.
    """
    d = _collapse(d).lower()
    d = re.sub(r"m\.\s*ll\.?", "metres llisos", d)  # '60 m.ll.' abbreviation
    if re.search(r"combinad|pentath|heptath|tetrath|hexath|puntos", d):
        return ("combined", None)
    if re.search(r"\b[34]x\d{2,3}\b", d):
        return ("relay", None)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:m\b|metres|meters|m\.)?\s*(?:m\.\s*)?(ll\.?\s?ll\.?|llisos|lisos)", d)
    if m:
        return ("llisos", float(m.group(1).replace(",", ".")))
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:m\b|metres|meters|m\.)?\s*(?:m\.\s*)?(tanques|vallas|hurdles)", d)
    if m:
        dist = float(m.group(1).replace(",", "."))
        h = re.search(r"\((\d+[.,]\d+)\)", d)
        return ("tanques", (dist, float(h.group(1).replace(",", ".")) if h else None))
    if re.search(r"obstacles|obstacles", d):
        m = re.search(r"(\d+(?:[.,]\d+)?)", d)
        return ("obstacles", float(m.group(1).replace(",", ".")) if m else None)
    if re.search(r"marxa|marcha", d):
        m = re.search(r"(\d+(?:[.,]\d+)?)", d)
        return ("marxa", float(m.group(1).replace(",", ".")) if m else None)
    if re.search(r"al[cç]ada|altura", d):
        return ("alçada", None)
    if re.search(r"p[eé]rtiga|perxa", d):
        return ("perxa", None)
    if re.search(r"triple", d):
        return ("triple", None)
    if re.search(r"llargada", d):
        return ("llargada", None)
    # Hammer before shot put: 'Martell pesat' contains 'pes' and must not
    # inherit the 25 m shot-put ceiling (real hammer marks are 40-80 m).
    if re.search(r"martell|martillo", d):
        return ("martell", None)
    m = re.search(r"pes|shot", d)
    if m:
        w = re.search(r"(\d+(?:[.,]\d+)?)\s*kg", d)
        return ("pes", float(w.group(1).replace(",", ".")) if w else None)
    if re.search(r"disc", d):
        w = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:kg|gr|g\b)", d)
        return ("disc", float(w.group(1).replace(",", ".")) if w else None)
    if re.search(r"javelina|dard", d):
        w = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:kg|gr|g\b)", d)
        return ("javelina", float(w.group(1).replace(",", ".")) if w else None)
    return ("unknown", None)


def parse_performance(perf, family):
    """Return the numeric value or None when the row carries no number.

    Handles: 11.45 / 7,57, mm:ss.cc, hh:mm:ss.cc, legacy 2'00"85 and the
    comma-decimal variant 1:05,44. Pure integers (positions, points) and
    status markers return None.
    """
    p = _collapse(str(perf or ""))
    if p.upper() in STATUS_MARKERS or p == "":
        return None
    m = re.fullmatch(r"(\d{1,2})'(\d{2})\"(\d{2})", p)  # legacy quote format
    if m:
        return int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 100.0
    p = p.replace(",", ".")
    m = re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d{1,2}))?", p)
    if m:
        secs = float(m.group(3)) + (float(m.group(4)) / (10 ** len(m.group(4))) if m.group(4) else 0.0)
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + secs
    m = re.fullmatch(r"(\d{1,3}):(\d{2}\.\d{1,2})", p)
    if m:
        return int(m.group(1)) * 60 + float(m.group(2))
    if re.fullmatch(r"\d+\.\d+", p):
        return float(p)
    return None  # bare integer (position/points) or unparseable


def group_key(discipline, is_short_track):
    family, spec = classify(discipline)
    if family in ("combined", "relay", "unknown"):
        return None
    d = _collapse(discipline).lower()
    return (family, spec, detect_sex(d), detect_category(d), bool(is_short_track))


def ceiling_for(family, spec):
    if family in TIME_FAMILIES:
        if family == "marxa":
            return None  # no reliable WR-level bound for youth race walks
        if family == "tanques":
            return CEILING_HURDLES.get(int(spec[0]))
        return CEILING_TRACK.get(spec)
    return CEILING_FIELD.get(family)


def better_direction(family):
    return "lower" if family in TIME_FAMILIES else "higher"


def load_rows(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, OSError):
        return []
    return [(path, i, r) for i, r in enumerate(data.get("results", []))]


def build_reference(all_rows):
    """group_key -> list of (value, path, idx). Every stored numeric row."""
    ref = {}
    for path, idx, r in all_rows:
        key = group_key(r.get("discipline", ""), r.get("is_short_track"))
        if key is None:
            continue
        family = key[0]
        val = parse_performance(r.get("performance"), family)
        if val is None:
            continue
        ref.setdefault(key, []).append((val, path, idx))
    return ref


def flag_row(r, key, ref):
    """Return list of (flag, detail) for one candidate row."""
    family, spec, _, _, _ = key
    val = parse_performance(r.get("performance"), family)
    if val is None:
        return []
    flags = []

    ceil = ceiling_for(family, spec)
    if ceil is not None:
        if family in TIME_FAMILIES:
            # impossibly FAST for a time: below the WR-level floor
            if val < ceil:
                flags.append(("ceiling_hit", f"value {val} faster than ceiling {ceil}"))
        elif val > ceil:
            flags.append(("ceiling_hit", f"value {val} above ceiling {ceil}"))

    others = [v for (v, p, i) in ref.get(key, []) if not (p == r["_path"] and i == r["_idx"])]
    if others:
        if better_direction(family) == "higher":
            best = max(others)
            if val > best * (1 + BETTER_MARGIN):
                flags.append(("better_than_best", f"value {val} > {BETTER_MARGIN:.0%} over best other {best}"))
        else:
            best = min(others)
            if val < best * (1 - BETTER_MARGIN):
                flags.append(("better_than_best", f"value {val} < {BETTER_MARGIN:.0%} under best other {best}"))
    return flags


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", required=True, help="season to flag, e.g. 2015")
    ap.add_argument("--csv", default=None, help="output CSV path (default reports/flags_<season>.csv)")
    args = ap.parse_args(argv)

    target = sorted(glob.glob(os.path.join(REPO, "seasons", args.season, "json", "*.json")))
    if not target:
        print(f"no JSON files for season {args.season}", file=sys.stderr)
        return 1

    # Reference = every stored row in every season (METHODOLOGY.md phase 2:
    # seasons/2005..2026 is our own historical reference).
    all_rows = []
    for f in sorted(glob.glob(os.path.join(REPO, "seasons", "*", "json", "*.json"))):
        all_rows.extend(load_rows(f))
    ref = build_reference(all_rows)

    out_csv = args.csv or os.path.join(REPORTS_DIR, f"flags_{args.season}.csv")
    rows_out = []
    counts = {"ceiling_hit": 0, "better_than_best": 0}
    for path in target:
        for path_, idx, r in load_rows(path):
            key = group_key(r.get("discipline", ""), r.get("is_short_track"))
            if key is None:
                continue
            r = dict(r)
            r["_path"], r["_idx"] = path_, idx
            for flag, detail in flag_row(r, key, ref):
                counts[flag] += 1
                rows_out.append({
                    "file": os.path.relpath(path_, REPO),
                    "athlete_name": r.get("athlete_name", ""),
                    "discipline": r.get("discipline", ""),
                    "performance": r.get("performance", ""),
                    "event_date": r.get("event_date", ""),
                    "flag": flag,
                    "detail": detail,
                })

    rows_out.sort(key=lambda x: (x["file"], x["athlete_name"], x["discipline"], x["performance"]))
    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows_out[0].keys()) if rows_out
                           else ["file", "athlete_name", "discipline", "performance",
                                 "event_date", "flag", "detail"])
        w.writeheader()
        w.writerows(rows_out)

    total = sum(len(load_rows(f)) for f in target)
    print(f"season {args.season}: {len(target)} files, {total} rows scanned")
    print(f"  ceiling_hit:      {counts['ceiling_hit']}")
    print(f"  better_than_best: {counts['better_than_best']}")
    print(f"report: {os.path.relpath(out_csv, REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())