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
- T5 (S2) web repo: PHP value-plausibility gate in the import path — port floor/ceiling rules, discard implausible marks with a recorded reason (pattern of `invalid_format`), report counts; tests. Owner approved Phase 0 2026-12-14. Implemented test-first by scoped worker; web commit 0b69f8b7 on `feature/import-plausibility-gate` (pre-commit hook: 5030 phpunit OK). Extractor-side table correction it uncovered: 2bb77a09. commit: 0b69f8b7 (web) + 2bb77a09 (extractor)
- T6 (S1,S2) docs + verification: DATA_QUALITY.md gate section (9703c33d) + corrected PoC counts (2bb77a09); web plan doc 7356cbbf; verification: extractor suite 311 passed, web suite 5030 passed (commit hook). commit: 9703c33d, 2bb77a09

## Log

- L1 (user, verbatim): "right now I just want to improve our data quality, the historical Json files now are on hold, data already imported in main website in a pending validation status, and new data is retrieved weekly. see @../../didacrios/clubatletismetarragona.dev/ project that has specific commands. we need to make sure new data is better refined"
- L2 (user decision): chose "Both (defense in depth)" for the quality-gate placement question.
- L3 (evidence): PoC tooling committed on branch `quality-gate-new-data`: d6344462 (flag_bad_marks + 2015 flags report), 8242feb9 (cross_validate_ranking + 2015 report). Slice boundary: 4,467 authored lines across 3 commits, of which ~380 are the two generated CSV reports; code slices are ~600 lines each. Suite 306 passed.
- L4 (evidence): T1-T3 committed as 8d5249a2; T4 plan draft written (uncommitted) in the web repo; DATA_QUALITY.md gate section added.
- L5 (user decisions 2026-12-14): file issue + commit plan (yes); Phase 0 scope approved → implement T5; push extractor branch (yes, done).
- L6 (evidence): issue web-issues#198 filed; plan committed web repo 7356cbbf; extractor branch pushed (d6344462..9703c33d).
- L7 (evidence): T5 worker report — RED→GREEN across 4 test files (service 20 tests, resolver 2, use-case 1, wiring), `make test-unit` 5030 OK, phpstan L8 clean, lint:container OK; read-only blast radius vs local dev DB: 54/11 039 stored marks flagged, all physically impossible, zero false positives. Deviations: 60 m hurdle premium 0.9/ceiling 7.5 (source tables wrong for 60 mH), dead sub-minute exemption dropped, martell matched before pes.
- L8 (evidence): extractor table fix committed 2bb77a09 (premium 1.5→0.9, ceiling 8.0→7.5, hammer-before-shot ordering; +5 regression tests, suite 311 passed; flags_2015.csv regenerated: ceiling_hit 137→135, only the two false-positive junior 60 mH rows dropped). Web T5 committed 0b69f8b7 on feature/import-plausibility-gate (slice: 699 authored lines, hook 5030 OK); branch NOT pushed — PR/publish pending owner decision.
- L9 (user decisions 2026-12-14, round 2): open web PR (done: Club-Atletisme-Tarragona/web#366); extractor — "check, ensure all tests are passing, open a pr to check pipelines" (PR #35 opened; pipeline red: scope test committed in a temp repo without git identity — CI runners have none. Fixed hermetically; main was green before this branch).
- L10 (evidence): web repo AGENTS.md requires an RDD `approved` receipt for a planned feature to reach `done`; RDD is off in this session, so no receipt was invented — flagged to the owner for merge time.
- L11 (user decision 2026-12-14): "merge this feature / PR — I continue in another session for web repository". Extractor PR #35 MERGED to main 2026-12-14T09:04:14Z (merge commit 933bb3b0, owner instruction). The quality gate is live for the next weekly cron run from main. Web PR #366 stays OPEN — handoff to another session (RDD receipt at merge is the owner's).