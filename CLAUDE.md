# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

A pipeline plus a single-page web app that documents the publication impact of the UW Proteomics
Resource (UWPR).
- The pipeline finds publications supported by UWPR, decides inclusion **fully automatically**,
  and keeps a committed JSON store current via a weekly GitHub Actions run.
- The web app is one fixed template driven by an exported JSON file.
- Clicking a publication in the app shows its detail: subject, authors, affiliations, and the
  evidence for why it counts as UWPR's. All of that is already in the store.

**Current state: every phase is specified and built, and the whole thing is live.** Phases 1-3
frozen, Phase 4 retired, 5-7 agreed 2026-09-20 and 9 on 2026-09-26, with dated changelogs.
- **The pipeline runs itself** weekly via `update.yml` — about $0.01 a run. `store/` is seeded and
  committed (338 works); its work and record IDs are **permanent and must never be renumbered**.
- **The app is built and deployed** at https://mriffle.github.io/uwpr-publication-analysis/, from
  the `gh-pages` branch. `web/` is React + TypeScript + Vite; `export/` holds the two JSON files
  it reads, rebuilt and committed by every run.
- **Funding impact (Phase 9) is built, and live since 2026-09-27.** The grants the papers list,
  resolved and valued from each funder's own record, are in `store/funding/` (755 grants),
  written by stage 8b every run; the export carries them (contract 1.2); the app shows them in
  its Funding impact view, agency and grant pages, and each publication's Funding section.
  Funding never affects inclusion, and a funding failure never holds up the publication update.
  **Its totals are counted amounts** (`docs/09` F17, §7.4): each grant's funding from 2006 through
  the year of the latest publication listing it, not its lifetime total, which stays on its page.
- **What is left** is small and listed in `docs/07` §16 and `docs/08` §8 (Phase 9's own open
  items are `docs/09` §16):
  - visual-regression tests (`docs/06` §12.2);
  - the rollback rehearsal and the 60-day schedule check (`docs/07` §17);
  - `uwpr-pubs run --mode record` records nothing: no recordings folder is passed (`docs/08` §8
    item 10);
  - renumbered NIH grants (e.g. NCRR's `P41RR011823` → NIGMS's `P41GM103533`, 2012) are not
    linked, and a grant's years can run past its funding. It is display only; the counting is
    unaffected. Researched, with a recommendation, in `docs/09` §16 item 18.

  The fallback maintainer is Michael Hoopmann, named 2026-09-26 (`RUNBOOK.md` §1).

**`docs/08-implementation.md` is the record**: status, measurements, decisions taken while
building, and the gotchas — read §4 and §5 before changing pipeline code. Public repo:
mriffle/uwpr-publication-analysis.

Work proceeds phase by phase. **`docs/README.md` is the manifest** — what each spec is, its
status, and the order to read them in; `docs/00-project-phases.md` is the index of the phases
themselves. `README.md` at the root is the project's own description. Superseded documents live
in `docs/archive/`.

| Phase | Status |
|---|---|
| 1 Discovery | **Frozen** |
| 2 Data model | **Frozen** |
| 3 Pipeline | **Frozen** |
| 4 Knowledge base | **Retired 2026-09-20** — the store already held all of it but a summary, which is not wanted |
| 5 Metrics / app JSON | **Agreed 2026-09-20.** Decisions A1-A8; every figure measured against the real store |
| 6 Web app | **Agreed 2026-09-20.** Decisions B1-B11: React + TypeScript + Vite, visx charts, in `web/` |
| 7 Operations | **Agreed 2026-09-20.** Decisions O1-O8: Pages from `gh-pages`, data publish decoupled from the app build |
| 8 Implementation | Done: pipeline, export, app and publishing all built and live |
| 9 Funding impact | **Agreed 2026-09-26; built and live 2026-09-27.** Decisions F1–F17: the grants listed on included papers, valued by NIH RePORTER, NSF, USAspending or OpenAlex, stored in `store/funding/`, never in work files; F17 counts each from 2006 to its latest listing paper |

## How specs are handled

- **Frozen specs change only deliberately.** Each change is dated and noted in the spec's header
  (see the "Changes since freezing" note in `docs/01-discovery-strategy.md`).
- **Discuss a phase before drafting its spec.** Don't write substantive specs for phases not yet
  discussed.
- **Agreed specs (05-07) change the same way**, via a "Changes since agreement" note in the
  header. Building the app corrected the contract repeatedly; each entry says what was wrong and
  how it was found.
- **Measure before deciding.** Claims in specs come from live API measurements. When changing a
  rule, re-measure its effect (recall on the official list, and new works found).

## Commands

`pyproject.toml` + `uv.lock` define the `uwpr_pubs` package (in `src/`) and its tools. uv is pinned to 0.13.x (`[tool.uv] required-version`; an older uv refuses to run). `uv sync` creates `.venv` (Python 3.12, from `.python-version`):

```
uv sync --locked --all-groups                                  # setup; fails if uv.lock is stale
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest   # = check.yml
uv run pytest tests/test_evidence.py::test_the_28_day_rule     # single test
uv run uwpr-pubs validate store                                # schemas + invariants; exit 1 on error
uv run uwpr-pubs export --store store --out DIR                # build the app's JSON (export/ is a store sibling)
uv run uwpr-pubs config                                        # fingerprints and config summary
uv run uwpr-pubs smoke                                         # live source check (~$0.001)
uv run uwpr-pubs run --store /tmp/scratch-store                # live run (~$0.010, ~150 s, warm cache)
uv run uwpr-pubs run --store DIR --funding full|skip           # a full funding refresh by hand (only inside
                                                               #   RePORTER's window), or no funding at all
uv run uwpr-pubs explain <DOI|PMID|W-id> --store DIR           # why a paper is, or is not, included
uv run uwpr-pubs explain <grant key> --store DIR               # a grant (NIH:R01GM086688): facts, works, listings
uv run uwpr-pubs fixtures --store DIR                          # the Phase 1 §12 test papers
uv run uwpr-pubs report [RUN_ID] --store DIR                   # a run report (default: the latest)
uv run python samples/build_sample_store.py                    # rebuild sample store from live APIs
```

The web app (`web/`, Node 24 from `.nvmrc`):

```
cd web && npm ci                                               # from the committed lockfile
npm run dev                                                    # serves samples/export/ by default
UWPR_EXPORT_DIR=$PWD/../export npm run dev                     # ...or the real export, committed at export/ (338 works)
npm run check:types-fresh && npm run lint && npm run format:check && npm run typecheck
npm test -- --run && npm run build && npm run check:budget && npm run check:data-budget && npm run e2e
UWPR_EXPORT_DIR=$PWD/../export npm test -- --run               # the unit suite against the real export (check.yml runs it)
```

- **Types are generated from `schemas/`**, not hand-written, so contract drift is a build failure.
  `check:types-fresh` regenerates and fails on any difference.
- **`aggregate/` and `filter/` import no React** — a lint rule enforces it. Metric definitions are
  tested as arithmetic.
- **The summary cross-check is the highest-value test**: the app's unfiltered figures must equal
  the `summary` block the pipeline computed independently.
- **Playwright runs against the built app** behind `vite preview`; the 404 fallback and the
  on-demand lookup fetch do not exist in the dev server. For e2e on the real export, set
  `UWPR_EXPORT_DIR` for **both** the build and `npm run e2e`, or the preview serves the sample.
- **Whole-page axe tests need a 30 s timeout** (`30_000`): CI's runner is slower than a laptop,
  and Vitest's 5 s default has failed `check` while passing locally.

- **Quality gate:** `.github/workflows/check.yml` runs exactly these checks. Tests are offline:
  `tests/conftest.py` blocks sockets. Actions are pinned to commit SHAs (Dependabot updates
  them).
- **`samples/build_sample_store.py`** is a spec-phase record of how the sample was built and is
  excluded from ruff and mypy. The validator now lives in the package as `uwpr_pubs.validate`.
- **The sample build** needs `OPEN_ALEX_API_KEY` in `.env` (read automatically). It checks every
  PMC evidence excerpt against the paper's live text, and a rebuild must be byte-identical
  apart from `metrics/` and `funding/` (and any metadata OpenAlex has revised since; see
  `samples/README.md`). It runs the funding stage live, so it runs only inside RePORTER's window.

## Architecture (big picture)

**Discovery vs inclusion** (`docs/01-discovery-strategy.md`).
- **Channels** (A, B1…J) only *nominate* candidates.
- **Rules** decide inclusion. Any one of these includes a work:
  - R1: on UWPR's own publications list, which always wins;
  - R2: the code `UWPR95794` in funding metadata or text;
  - R3: the resource named (R3d: named in a PRIDE dataset description);
  - R4: the early-era name "South Lake Union Mass Spec Facility";
  - R5: an author's affiliation is the resource;
  - R6: an OpenAlex full-text phrase hit, used when we can't read the text;
  - R7: a staff member thanked for analysis or technical help, within tenure.
- **Each rule maps to one of four criteria:** listed on the site; UWPR code as funding; staff in
  their UWPR role; facilities used.
- **Many near-misses are deliberately *not* evidence:**
  - staff co-authorship;
  - the DRC Quantitative & Functional Proteomics Core, or the Dept. of Medicine MS Resource;
  - UWPR software, web tools or hardware designs (Comet, SEQUEST, the fragment calculator, the
    nanospray source).

  Check §6 and `docs/01a-discovery-calibration.md` before changing rule behaviour.

**Versions and merges** (Phase 1 §8; stage 6).
- Four signals link a preprint to its article, in descending order of trust: a Crossref relation
  (**both** directions — `has-preprint` on the article is far commoner than `is-preprint-of` on
  the preprint), bioRxiv's `published` field, a DOI among an OpenAlex record's locations, and
  only then title + first author + year.
- **Only preprint-only works are asked about.** A work already holding both versions needs no
  request, which is what keeps this cheap.
- Merging is union-find over work IDs: **the lowest ID survives**, the rest become `work:`
  aliases, and everything that named a retired ID is repointed.
- Some real pairs no source links at all. Those need a **merge override** (`overrides.yaml`);
  the NUP153 preprint/article pair is the worked example, in `samples/store/`.

**Store** (`docs/02-data-model.md`; `samples/store/` is a real, validated example of the layout).
- **One JSON file per included work:** `store/works/W-000123.json`. It holds the work's records
  (preprint and article versions), evidence and discovery. Works not included go in
  `candidates.jsonl`, with a reason and "signals".
- **IDs:** work IDs `W-` and record IDs `R-` are permanent. External IDs map to work IDs through
  `aliases.json`, using type-prefixed keys.
- **Evidence** carries `rule_version` (`YYYY-MM-DD.N`). A rule change supersedes evidence and can
  remove a work, which then keeps its `former_evidence`. A source outage never removes anything.
  An R1 entry follows its list entry: when the entry is matched to another work, the evidence
  moves with it and is not superseded (`docs/08` §3.9).
- **Citations** live in `store/metrics/`, apart from the work files, so weekly citation changes
  don't rewrite every work.

**Schemas** (`schemas/`).
- JSON Schema draft 2020-12.
- `common.schema.json` holds the shared `$defs`; other schemas reference it by relative `$ref`.
  All `$id`s live under `https://uwpr-pubs.local/schemas/`.
- The validator builds a `referencing.Registry` from every `*.schema.json`.
- Cross-file invariants (Phase 2 §14) are enforced in `uwpr_pubs.validate`, not in the schemas.

**Pipeline (Phase 3, frozen).**
- Pure core (text extraction, rules, matching, status) and a thin impure shell (HTTP, cache,
  file writes).
- Three modes: `live`, `replay` (tests; no network) and `record`.
- A full sweep every run, with a validation gate before any write.
- **The download cache (`cache/`, git-ignored) is only an accelerator.** `update.yml` restores
  it between runs (`dlcache-v2-`), but a miss starts cold, so the pipeline must be correct with an
  empty cache.

## Data-source gotchas (learned the hard way)

- **OpenAlex is usage-priced.**
  - Costs: lookup by ID is free; list/filter pages are $0.0001; search and full-text search
    pages are $0.001.
  - The key allows $1/day. The key is `OPEN_ALEX_API_KEY`; it must be stripped from any URL
    that is logged or cached.
- **Contact address.** Use `mriffle@uw.edu` for `mailto=`, `email=` and the User-Agent contact.
  Never use any other personal address.
- **PMC full text:**
  - Europe PMC `fullTextXML` returns HTTP 500 for non-open-access records; use NCBI
    `efetch?db=pmc` instead.
  - Some PMC records have no `<body>` (publisher restriction).
- **NCBI ID converter:** mixing PMIDs and DOIs in one request fails; send separate
  `idtype=pmid` and `idtype=doi` batches.
- **JATS text must be parsed structurally** (Phase 1 §6.1):
  - block elements end sentences;
  - `<label>` is dropped;
  - don't split sentences after initials ("P. D. von Haller").

  Flattening the XML glues headings onto sentences and breaks the excerpts.
- **Match `UWPR` case-sensitively,** and exclude URL/software/hardware contexts, e.g.
  `github.com/UWPR/Comet` or "UWPR nanospray source". Fred Hutch also has a "Proteomics
  Resource" in Seattle.
- **Hand-written YAML dates** (`date: 2026-09-20`) load as date objects; normalise them to ISO
  strings before schema validation.
- **Europe PMC reports its errors inside an HTTP 200**, as `{"errCode": …, "errMsg": …}` with no
  `hitCount`. Unchecked, that reads as zero results. An unknown field also answers a well-formed
  zero, so a zero alone never says "outage"; smoke asks a control query to tell (docs/03 §8).
- **bioRxiv's `details` endpoint can answer HTTP 200 with an empty body** — to every request, for
  hours (2026-09-26), while `pubs` still works. An unparseable reply is `MalformedReplyError`, a
  source failure that degrades the run; it must never escape as a bare `JSONDecodeError`.
- **Crossref's 404 is an answer, not an outage.** `HttpError.status` carries the distinction; a
  real outage must degrade the run rather than read as "this DOI has no preprint relation".
- **Preprint servers mint a DOI per revision** (`…-33v24-v2`, `…/v2`), so a stated relation may
  name a revision the store does not hold.
- **Funding (Phase 9).** The ones most likely to bite are below; the rest are in `docs/08` §5 and
  `docs/09` §5.
  - **NIH RePORTER's window:** large jobs only at weekends or 21:00–05:00 Eastern, at most one
    request a second, or the address can be blocked. Every request sends a `sort_field`
    (`publications/search` answers 500 to `appl_id`: sort by `coreproject`) and
    `exclude_subprojects: true`.
  - **USAspending:** the amount is `total_obligation`, not `total_funding`; `award_ids` match
    exactly; mixing award-type groups is HTTP 422. TLS verifies under httpx; never `verify=False`.
  - **OpenAlex award amounts:** DFG's `gepris` amounts are refused (they look invented). ANID's
    are used as given: OpenAlex has converted its thousands of pesos since December 2026, and our own
    ×1,000 on top put $25 billion in the headline. Never add a unit correction without a check that
    notices when the source fixes itself.
  - **G.5A quotes AUD, EUR, NZD and GBP as dollars per unit** and the rest as units per dollar.
    Rates are stored as dollars per unit, the inverted ones rounded to ten significant digits.
  - **Any edit to `config/funding.yaml` must bump `funding_version`**, or stage 0 refuses the run.
  - **The headline counts, it does not add lifetime totals:** each grant from 2006 to the year of
    its latest listing publication (instruments in full; ended before 2006, the last five years;
    begun after its last paper, $0; other funders spread evenly). The constants are in
    `funding/counting.py`, not `config/funding.yaml`: changing one is a code change plus a
    `docs/09` note, never a `funding_version` bump. `amount_usd`, the run report's total and its
    drop alert stay lifetime.
  - **Pipeline dates are UTC:** a Saturday-evening run in New York is dated Sunday, and so is a
    `funding_version` or override written for it.
  - **`178013_1` must stay quoted in `overrides.yaml`:** YAML 1.1 reads it as the integer 1780131.

## Measuring

- **`docs/08` §3's figures go stale.** Before claiming a change moved a number, re-run the
  *previous commit* against the same cache the same day. Comparing against a recorded table once
  showed a 392-candidate regression that had never happened.
- **Run twice and diff the store — on two different days.** It has now found seven identity and
  date bugs, and no unit test caught one of them first. A same-day rerun cannot see a date bug:
  every run was on the seed's own day until 2026-09-26, when a week's run turned out to rewrite
  all 339 work files. `tests/test_pipeline.py` now runs a week apart, and a scratch script can
  build a `RunContext` for any day.
- **Read the channel table in the run report before believing any number under it.** A whole
  class of channels silently didn't run during M3 while recall still looked fine.

## Repository rules

- **The repository is public, and Apache-2.0 licensed** (`LICENSE`, `NOTICE`). Never commit full
  text (it lives in `cache/`), abstracts, `.env` or the API key. The store may hold short
  attributed excerpts (≤ ~300 characters); `NOTICE` is where that is explained to a reader.
- **Scratch exploration scripts and their outputs lived outside the repo** and are not
  available. The figures they produced are recorded in the specs.
