#!/usr/bin/env python3
"""Cross-validate one season's PDF-extracted JSONs against an aggregated source.

METHODOLOGY.md phase 4 (the Mundo-Atletismo source strategy): instead of
trusting raw PDF extraction, check every stored mark against an aggregated,
curated ranking. Here the source is the club's own Ranking ECAT export
(`ranquing-ecat/*.csv`, standardized marks, event date, venue, wind,
manual-timing and indoor flags).

For every row in seasons/<year>/json this script classifies:

  confirmed          -- the ranking holds the same athlete+event with the same mark
  consistent_slower  -- our mark is worse than the ranking best: a valid
                       attempt/series the ranking does not hold as best
  contradicted       -- our mark is BETTER than the ranking's best registered
                       mark for that athlete+event+year. The curated source
                       should know about it, so this is the strong error signal
                       (corrupted PDF extraction or a registration gap)
  not_in_ranking     -- no ranking row for this athlete+event in that year
                       (ranking lists registered marks, so absence is NOT proof
                       of an error -- it measures coverage, not correctness)
  no_number          -- status marks (DNS/DQ/...) or unparseable performance

The reverse direction is reported too: ranking rows for the year that match no
stored row (missing_from_ours) -- a completeness measure.

Advisory and read-only: nothing is written back to the season JSONs
(METHODOLOGY.md engagement rules 1-2). Deterministic and idempotent.

Usage:
    python3 scripts/cross_validate_ranking.py --season 2015
    python3 scripts/cross_validate_ranking.py --season 2015 --csv reports/cross_validation_2015.csv
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import unicodedata

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from flag_bad_marks import TIME_FAMILIES, classify, parse_performance  # noqa: E402

RANKING_DIR = os.path.join(REPO, "ranquing-ecat")
EVAL_TOLERANCE = 0.011  # absorb rounding between 1-decimal and 2-decimal marks


def norm_name(name):
    """Uppercase, accent-free, punctuation-free normalized name for matching."""
    n = unicodedata.normalize("NFD", name or "")
    n = "".join(c for c in n if unicodedata.category(c) != "Mn")
    n = n.upper()
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def name_tokens(name):
    return frozenset(norm_name(name).split())


def map_ranking_prova(prova):
    """Ranking ECAT prova code -> (family, spec), same shape as classify()."""
    p = (prova or "").strip()
    if re.match(r"^[34]x\d", p):
        return ("relay", None)
    if p.startswith("Combinades"):
        return ("combined", None)
    if p.startswith("Pilota") or p == "Vortex" or "marxa_ruta" in p:
        return ("other", None)
    m = re.match(r"^(\d+(?:\.\d+)?)_ll", p)
    if m:
        return ("llisos", float(m.group(1)))
    m = re.match(r"^(\d+(?:\.\d+)?)_mt", p)
    if m:
        return ("tanques", (float(m.group(1)), None))
    m = re.match(r"^(\d+(?:\.\d+)?)_mm", p)
    if m:
        return ("marxa", float(m.group(1)))
    m = re.match(r"^(\d+(?:\.\d+)?)_obs", p)
    if m:
        return ("obstacles", float(m.group(1)))
    low = p.lower()
    if "al\u00e7ada" in low or "altura" in low:
        return ("al\u00e7ada", None)
    if "llargada" in low:
        return ("llargada", None)
    if "perxa" in low or "p\u00e9rtiga" in low:
        return ("perxa", None)
    if "triple" in low:
        return ("triple", None)
    m = re.match(r"^Pes_(\d+(?:[.,]\d+)?)kg$", p, re.I)
    if m:
        return ("pes", float(m.group(1).replace(",", ".")))
    m = re.match(r"^Disc_.*?(\d+(?:[.,]\d+)?)(kg|grs?|g)$", p, re.I)
    if m:
        w = float(m.group(1).replace(",", "."))
        return ("disc", w * 1000 if m.group(2).lower() == "kg" else w)
    m = re.match(r"^Javelina_(\d+(?:[.,]\d+)?)(kg|grs?|g)$", p, re.I)
    if m:
        w = float(m.group(1).replace(",", "."))
        return ("javelina", w * 1000 if m.group(2).lower() == "kg" else w)
    m = re.match(r"^Martell_(\d+(?:[.,]\d+)?)kg$", p, re.I)
    if m:
        return ("martell", float(m.group(1).replace(",", ".")))
    return ("other", None)


def map_our_discipline(discipline):
    """Stored discipline string -> (family, spec) with units aligned to the ranking.

    classify() gives the family; here throw weights are normalized to grams
    (ranking uses Disc_600g/Javelina_500g; stored values may print '1 Kg' or
    '500 g') and Martell weights are extracted in kg on both sides. Hurdle
    heights are dropped (ranking does not carry them).
    """
    family, spec = classify(discipline)
    d = (discipline or "").lower()
    if family == "tanques" and isinstance(spec, tuple):
        spec = (spec[0], None)
    if family in ("disc", "javelina") and spec is not None and re.search(r"\bkg\b", d):
        spec = spec * 1000
    if family == "martell" and spec is None:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*kg", d)
        spec = float(m.group(1).replace(",", ".")) if m else None
    if family in ("combined", "relay", "unknown", "other"):
        return None
    return (family, spec)


def classify_verdict(val, cand_values, family):
    """Verdict for one stored row against its ranking candidates.

    The ranking holds each athlete's BEST registered mark per event; our JSONs
    hold every attempt/series. So:

    confirmed        -- a candidate equals our mark (within tolerance)
    consistent_slower -- our mark is worse than the ranking best: a valid
                       attempt/series the ranking simply does not hold as best
    contradicted     -- our mark is BETTER than the ranking best: the curated
                       source should know about it, so it is the strong error
                       signal (corrupted PDF extraction or a registration gap)
    """
    if any(abs(v - val) <= EVAL_TOLERANCE for v in cand_values):
        return "confirmed"
    if family in TIME_FAMILIES:
        better = val < min(cand_values) - EVAL_TOLERANCE
    else:
        better = val > max(cand_values) + EVAL_TOLERANCE
    return "contradicted" if better else "consistent_slower"


def load_ranking_rows(year):
    """Ranking rows whose event date falls in `year`. Skipped: relays,
    combined events, unmapped proves, unparseable marks."""
    rows = []
    for f in sorted(glob.glob(os.path.join(RANKING_DIR, "*.csv"))):
        if os.path.basename(f) == "RANQUING-ECAT.md":
            continue
        with open(f, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if not (r.get("data") or "").startswith(str(year)):
                    continue
                key = map_ranking_prova(r.get("prova", ""))
                if key is None:
                    continue
                val = parse_performance(r.get("marca", ""), key[0])
                if val is None:
                    continue
                rows.append({
                    "prova": r.get("prova", ""),
                    "key": key,
                    "value": val,
                    "nom": r.get("nom", ""),
                    "norm": norm_name(r.get("nom", "")),
                    "tokens": name_tokens(r.get("nom", "")),
                    "data": r.get("data", ""),
                    "lloc": r.get("lloc", ""),
                    "manual": r.get("manual", ""),
                    "pc": r.get("pc", ""),
                    "marca_raw": r.get("marca", ""),
                })
    return rows


def match_type(our_name, rrow):
    if norm_name(our_name) == rrow["norm"]:
        return "exact"
    if name_tokens(our_name) and name_tokens(our_name) == rrow["tokens"]:
        return "tokens"
    return None


def load_our_rows(season):
    out = []
    for f in sorted(glob.glob(os.path.join(REPO, "seasons", str(season), "json", "*.json"))):
        with open(f, encoding="utf-8") as fh:
            try:
                data = json.load(fh)
            except json.JSONDecodeError:
                continue
        for i, r in enumerate(data.get("results", [])):
            out.append((os.path.relpath(f, REPO), i, r))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", required=True)
    ap.add_argument("--csv", default=None)
    args = ap.parse_args(argv)

    ranking = load_ranking_rows(args.season)
    ours = load_our_rows(args.season)

    out_csv = args.csv or os.path.join(REPO, "reports", f"cross_validation_{args.season}.csv")
    out_rows = []
    counts = {"confirmed": 0, "contradicted": 0, "consistent_slower": 0,
              "not_in_ranking": 0, "no_number": 0, "missing_from_ours": 0}
    matched_ranking_idx = set()

    for rel, idx, r in ours:
        key = map_our_discipline(r.get("discipline", ""))
        base = {
            "direction": "ours_to_ranking", "file": rel, "row": idx,
            "athlete_name": r.get("athlete_name", ""),
            "discipline": r.get("discipline", ""),
            "performance": r.get("performance", ""),
            "event_date": r.get("event_date", ""),
        }
        if key is None:
            continue  # relays/combined/unmapped: out of scope for this oracle
        val = parse_performance(r.get("performance"), key[0])
        if val is None:
            counts["no_number"] += 1
            out_rows.append({**base, "verdict": "no_number"})
            continue
        cands = []
        for ri, rr in enumerate(ranking):
            if rr["key"] != key:
                continue
            mt = match_type(r.get("athlete_name", ""), rr)
            if mt:
                cands.append((ri, rr, mt))
        if not cands:
            counts["not_in_ranking"] += 1
            out_rows.append({**base, "verdict": "not_in_ranking"})
            continue
        equal = [(rr, mt) for (_, rr, mt) in cands
                 if abs(rr["value"] - val) <= EVAL_TOLERANCE]
        if equal:
            counts["confirmed"] += 1
            rr = min(equal, key=lambda x: x[0]["data"])[0]
            out_rows.append({**base, "verdict": "confirmed",
                             "ranking_mark": rr["marca_raw"], "ranking_date": rr["data"],
                             "ranking_venue": rr["lloc"], "ranking_manual": rr["manual"],
                             "match_type": "exact" if any(m == "exact" for _, m in equal) else "tokens"})
        else:
            verdict = classify_verdict(val, [rr["value"] for (_, rr, _) in cands], key[0])
            counts[verdict] += 1
            best = min(cands, key=lambda x: x[1]["data"])[1]
            out_rows.append({**base, "verdict": verdict,
                             "ranking_mark": best["marca_raw"], "ranking_date": best["data"],
                             "ranking_venue": best["lloc"], "ranking_manual": best["manual"],
                             "match_type": cands[0][2],
                             "detail": f"ours {val} vs ranking {[c[1]['marca_raw'] for c in cands[:3]]}"})
        for ri, _, _ in cands:
            matched_ranking_idx.add(ri)

    for ri, rr in enumerate(ranking):
        if ri in matched_ranking_idx:
            continue
        counts["missing_from_ours"] += 1
        out_rows.append({
            "direction": "ranking_to_ours", "file": "", "row": "",
            "athlete_name": rr["nom"], "discipline": rr["prova"],
            "performance": rr["marca_raw"], "event_date": rr["data"],
            "verdict": "missing_from_ours", "ranking_venue": rr["lloc"],
        })

    out_rows.sort(key=lambda x: (x["direction"], x["file"], x["athlete_name"], x["discipline"]))
    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    fields = ["direction", "verdict", "file", "row", "athlete_name", "discipline",
              "performance", "event_date", "ranking_mark", "ranking_date",
              "ranking_venue", "ranking_manual", "match_type", "detail"]
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(out_rows)

    print(f"season {args.season}: ranking rows in year: {len(ranking)}; our rows checked: "
          f"{sum(1 for r in out_rows if r['direction'] == 'ours_to_ranking')}")
    for k in ("confirmed", "contradicted", "consistent_slower", "not_in_ranking",
              "no_number", "missing_from_ours"):
        print(f"  {k}: {counts[k]}")
    print(f"report: {os.path.relpath(out_csv, REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())