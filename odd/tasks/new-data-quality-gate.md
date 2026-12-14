# New-data quality gate (defense in depth)

Protect the weekly extraction flow from bad marks: the extractor gate keeps
physically impossible rows out of the pushed JSONs (quarantine + report), and
the website import gate (clubatletismetarragona.dev) catches what slips through.
Historical seasons JSON are ON HOLD — the gate runs only on new/changed data.

## Specs

- S1 (user, verbatim): "right now I just want to improve our data quality, the historical Json files now are on hold, data already imported in main website in a pending validation status, and new data is retrieved weekly." / "we need to make sure new data is better refined"
- S2 (user decision, verbatim): "Both (defense in depth)" — "Extractor excludes clearly impossible rows with a report, AND the website import gate catches anything that slips through and flags suspicious marks for priority review in the validation queue."
- S3 (project rules, METHODOLOGY.md §5, verbatim): "Mai editar un número per 'arreglar-lo.' Re-extreure de la font o deixar-lo visible amb el seu flag." / "Mai esborrar a cegles. Els filtres generen flags, no destrueixen files." / "Tota regla ha de ser determinista i reexecutable (idempotent)." / "El contracte d'importació no canvia."
- S4 (inherited, AGENTS.md): weekly pipeline is `.github/workflows/cat-results.yml` (cron 06:00/18:00 UTC) → `process_all.py` → `git add seasons/ track-catt.json` → commit → push; the website pulls `seasons/<year>/json/*.json` nightly (Rundeck `app:extractor:import-seasons`, 04:00 Europe/Madrid).

## Tasks

- T1 (S1,S2,S3) extractor: `scripts/quality_gate.py` — per-row classification of season JSONs: IMPLAUSIBLE (floor violation per `check_plausibility` OR `ceiling_hit` per `flag_bad_marks`) → quarantined to `seasons/<year>/quarantine/<name>.quarantine.json` and removed from the main JSON (total_results updated, trailing newline kept); SUSPICIOUS (`better_than_best` only) → kept, listed in `reports/quality_gate_latest.md`. Scope: changed files by default (`--changed` via git), `--season Y`, `--files`; `--apply` explicit, dry-run default; deterministic, no timestamps in output. commit: 8d5249a2
- T2 (S1,S4) extractor: wire the gate into `cat-results.yml` between `process_all.py` and the commit step (run with `--apply --changed`), plus a `make quality-gate` target. commit: 8d5249a2
- T3 (S2,S3) extractor: tests — quarantine moves rows and rewrites the main JSON, suspicious rows stay, idempotent re-run, floor and ceiling both trigger quarantine. commit: 8d5249a2
- T4 (S2) web repo: draft the `Club-Atletisme-Tarragona/web-issues` issue + `docs/planning/` plan for the import-time gate (owner agreement gates implementation per the repo's SDD governance). commit: n/a (draft only, filing needs approval) — draft: `clubatletismetarragona.dev/docs/planning/2026-12-14-porta-de-qualitat-marques-import.md` (uncommitted)
- T5 (S2) web repo: PHP value-plausibility gate in the import path — port floor/ceiling rules, discard implausible marks with a recorded reason (pattern of `invalid_format`), report counts; tests. BLOCKED on T4 owner agreement. commit: pending
- T6 (S1,S2) docs + verification: DATA_QUALITY.md / IMPORT_RUNBOOK.md updates, full test suites green in both repos. commit: pending

## Log

- L1 (user, verbatim): "right now I just want to improve our data quality, the historical Json files now are on hold, data already imported in main website in a pending validation status, and new data is retrieved weekly. see @../../didacrios/clubatletismetarragona.dev/ project that has specific commands. we need to make sure new data is better refined"
- L2 (user decision): chose "Both (defense in depth)" for the quality-gate placement question.
- L3 (evidence): PoC tooling committed on branch `quality-gate-new-data`: d6344462 (flag_bad_marks + 2015 flags report), 8242feb9 (cross_validate_ranking + 2015 report). Slice boundary: 4,467 authored lines across 3 commits, of which ~380 are the two generated CSV reports; code slices are ~600 lines each. Suite 306 passed.
- L4 (evidence): T1-T3 committed as 8d5249a2; T4 plan draft written (uncommitted) in the web repo; DATA_QUALITY.md gate section added.