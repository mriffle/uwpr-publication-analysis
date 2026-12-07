# Phase 3 — Retrieval Pipeline Specification

**Status:** **Frozen** · 2026-09-19 · the input to implementation. Changes from here are made
deliberately, dated, and noted in this header. Draft 2 was reviewed against the frozen Phase 1
and 2 specs on 2026-09-19; the review's decisions are P10–P15 (§2), and the matching Phase 2
changes are dated in that spec's header.
**Purpose:** specify the code that finds publications, decides inclusion, and keeps the store and
the app's data current, running unattended on GitHub Actions every week.
**Depends on:**
- [01-discovery-strategy.md](01-discovery-strategy.md) (frozen): channels, rules, text
  sources, matching;
- [02-data-model.md](02-data-model.md) (frozen): every file the pipeline writes, with schemas
  and a validator.

**Hands off to:** Phase 5 (the app's JSON), as pipeline stage 11. Stage 10 was Phase 4's, and
was retired with it on 2026-09-20.

**Changes since freezing** (all 2026-09-19, found while planning the implementation):
- *§5 stage 13, owned paths:* the write step removes only work files whose works have left
  `works/`. As written it would also have deleted page snapshots, monthly metrics, past run
  manifests and `.generated.json` files, none of which a normal run regenerates.
- *§5 stage 1:* the previous run's list total comes from `entries.jsonl`, since the manifest has
  no field for it.
- *§6.1 and §10.4:* a change to `overrides.yaml` also triggers re-evaluation. It is part of the
  config fingerprint.
- *§8:* `run` gains `--store DIR` (default `store/`) so development and tests never touch the real
  store, and `--summary-out PATH` for the report of a run that fails before stage 13. It writes
  its run id as well as its status to `$GITHUB_OUTPUT`.
- *§9:* degradation sources use a controlled vocabulary, or the three-runs-in-a-row rule can never
  match across manifests.
- *§10.6:* the report is accumulated as the stages run, not built from the finished store, because
  a failed run must still produce one.

**Changes made while implementing stage 11** (2026-09-20, Phase 5):
- *§10.1, `settings.yaml` gains a `resource` block* — the facility's name, short name and URL.
  The app holds no UWPR-specific text of its own ([00](00-project-phases.md), principle 5), so
  every name it displays has to arrive through `export/`, and config is where it comes from. The
  award identifier is already in `rules.yaml` and the staff list in `staff.yaml`; only these three
  had no home.
- *§5 stage 11 and stage 13:* the export is written to `export/`, a **sibling** of `store/`
  ([02](02-data-model.md) §3), derived from `--store` rather than carried separately, so a run
  against a scratch store writes a scratch export. Stage 11 stages it inside the staging tree and
  stage 13 publishes it beside the store.

**Changed 2026-09-20, after the first hand-triggered weekly run** (§8, §11.3):
- *`uwpr-pubs smoke` degrades on an outage instead of blocking the run.* Europe PMC answered 503
  on two of channel E's nine queries, the smoke step failed, and the whole weekly update was
  skipped — for a source the pipeline is explicitly built to proceed without. The re-run proved
  it: the same outage, taken as a degradation, produced a complete run that changed no works and
  named both failed queries in its report. **The gate was stricter than the pipeline's own failure
  policy** (P4), and it converted "one channel is partly missing this week" into "nothing ran this
  week", which is strictly worse for the same outage.

  Smoke now classifies each failure the way §9 already classifies one during a run, using
  `HttpError.status`:
  - **an outage** — a 5xx, a timeout or a connection failure — is reported and does **not** fail
    the command. The run proceeds and degrades honestly, and three degraded runs still raise an
    alert. **The budget guard is the exception**: it is an `HttpError` raised before anything is
    sent, so it carries no status, and a status-only reading would take a run that begins with no
    OpenAlex budget left as an outage and wave it through. It blocks;
  - **a problem** — an authentication failure (401/403), any other 4xx, or a check whose *content*
    assertion fails (too few list entries, an unexpected identifier, a response that cannot be
    parsed) — still fails the command and blocks the run. Those mean a key, a query or a source's
    shape has changed, and spending a run on them is pointless.

  The distinction matters because the two need opposite responses: an outage needs patience, and a
  changed source needs a person. Conflating them is what made a transient 503 cost a week.

**Changed 2026-09-26, after the first scheduled weekly run** (§8, §9):
- *The run of 2026-09-21 was blocked by "Europe PMC search: 0 results; expected at least 185".*
  Europe PMC answered 185 on the days either side. The 2026-09-20 change above could not help,
  because nothing failed: the source answered, and a failed content assertion was always a
  problem. Three things were wrong, and each is fixed:
  - **Europe PMC reports its errors inside an HTTP 200** — `{"errCode": 404, "errMsg": …}`, with
    no `hitCount` and no results (measured 2026-09-26). `count()` read the missing total as zero,
    and `search()` read the missing results as an empty page, so a Europe PMC failure during a
    run was an empty channel, never a degradation, and the three-runs alert could not count it.
    The adapter now raises `HttpError` with `errCode` as the status, so a 5xx there is an outage
    and a 4xx a problem, exactly as a real one would be. Which of the two the 2026-09-21 reply
    was, the log cannot say.
  - **Every count defaulted a missing total to zero** (Europe PMC, OpenAlex, Crossref). A reply
    of a changed shape read as a small number. They are strict now: no total is a changed shape,
    which is a problem.
  - **A count below its floor asks a control query** on the same source, one it answers in the
    millions. Below its floor a count cannot say whether our query stopped matching (a problem)
    or the source is answering empty for everything (an outage), and a zero is no evidence
    either way: Europe PMC answers an unknown field with an ordinary, well-formed zero. If the
    control collapses too the check is an outage, and the run proceeds; if it holds, the query is
    at fault and the run is blocked. The control is asked only on a failure, so a passing smoke
    costs what it did.
- *§9, a reply that will not parse is a source failure.* The catch-up run the same day got past
  smoke and failed in stage 6: bioRxiv's `details` endpoint answered **HTTP 200 with an empty
  body** to every request (both servers, by DOI and by date; `pubs` answered normally), and
  `json.loads` raised a bare `JSONDecodeError`, which no stage catches. §9 already says a source
  that fails degrades the run; it was only the exception's type that made this one fatal.
  `Response.json()` now raises `MalformedReplyError`, an `HttpError` (and still a `ValueError`),
  so every stage that degrades on a source failure degrades on this one. An empty body carries no
  status, like a timeout, and smoke reads it as an outage; a body that is there but will not
  parse keeps its status, and reads as a problem.
- *§11.1, uv is pinned to a minor version.* `setup-uv` installed the newest uv on every run, so a
  uv release could change what the weekly run does with no commit here. `pyproject.toml` now
  carries `[tool.uv] required-version = ">=0.12,<0.13"`, which `setup-uv` reads, and the
  `uv_build` bound moves with it (docs/07, changed 2026-09-26).
- *The floors sit about 10% below the live counts,* re-measured the same day. Two of them had
  equalled their live counts exactly (Crossref 63, Europe PMC 185), and a live index drifts down
  as well as up — OpenAlex's award count fell from 140 to 139 between 2026-09-21 and -26 — so one
  withdrawn record would have blocked a week. A floor is there to catch a collapse, not a dip.

**Changed 2026-09-26, so a weekly run stops rewriting every file** (Phase 2 §15; docs/08 §3.6):
- *§6.3, R1's dates.* The merging bullet said R1 keeps the list entry's dates exactly, always. The
  P11 paragraph under §5, and Phase 2 §7, say it takes them exactly *once the entry has gone*.
  The code followed §6.3. The list's `last_seen` moves every week, so all 306 listed work files
  were rewritten every week, which Phase 2 §15 rules out. R1 now follows P11 while the entry is
  listed, and takes the entry's exact last day once it has left. When the list cannot be fetched,
  R1 is left exactly as it was (§9): its entries' frozen dates must not read as a delisting.
- *§6.3 and P11, the dates that record when we looked.* An evidence entry's `source.retrieved`
  and R6's `detail.query_date`, and a record's `sources`, say when the run looked, not what it
  found. They are not content, and they move only when `last_seen` does. R6's query date had
  counted as content, so every R6 entry was rewritten weekly with its `source` too.
- *P11 reaches discovery entries and candidate lines, as Phase 2 §5.3 already said.* The code
  applied it to evidence only.
- *A work file's `updated` changes only when something else in the file does.*
- *§6.1, a candidate is not read again every week.* A candidate line keeps one text status
  (Phase 2 §6), and it was never put back on the record when the line was read, so every
  re-nominated candidate looked new (§6.1 item 1) and its text was fetched on every run. It is now
  restored to the line's lowest-numbered record, the one it is written from, unless the rule
  version has changed (item 3). Its records' identifiers now accumulate as an included work's do:
  the re-reads had been what kept 304 candidates' PMCIDs, which only the ID converter knows.
- *A refresh keeps the source a reason was found in.* It moves `retrieved` only when this run
  looked at the same source. One R5 affiliation can arrive from the PMC text and from OpenAlex
  with one identity, and the first refresh had traded six entries' PMC source for OpenAlex's.
- *Stage 11 takes the exact dates from where they are kept* ([05](05-metrics-and-data-contract.md),
  changed 2026-09-26): a listing's from `entries.jsonl`, and a source's last read from the run.

**Changed 2026-09-26, with rule version 2026-09-26.1** ([08](08-implementation.md) §3.7):
- *§5 stage 6, a revision DOI:* when a preprint-only work's DOI names a revision (`-v2`, `/v2` or
  `.v1`) and its own Crossref record states no relation, the DOI without the revision is asked
  too. It is the same Crossref relation signal, read from the record that states it. It cost one
  request.
- *§6.1 item 3, which evidence counts:* only live entries. A superseded entry keeps the version
  that produced it, as history. Counting it would have read its work again, and rewritten its
  file, every week after the bump that superseded it. A run a week after the bump found this.
- *§6.1 and §13, the rule-change run:* measured on a cold cache, replacing the estimate: 6m 38s,
  $0.0100, 703 requests, 604 of them NCBI. The estimate was a normal run plus about 6 minutes, and
  about 1,100 NCBI requests; a record with no PMCID is never fetched.

**Changed 2026-09-26, so only an overrides change reads every record again**
([08](08-implementation.md) §8 item 9):
- *§6.1 item 4 and §10.4, what stage 4 compares.* It compared the whole config fingerprint,
  which covers every `config/*.yaml` as well as `overrides.yaml`, so an edit to `channels.yaml`
  alone read every text again. The 2026-09-19 note above put the overrides in the config
  fingerprint so that they would count; it made everything else count too. Stage 4 now compares
  an **overrides fingerprint**, over the `include`, `exclude`, `merge` and `split` entries alone,
  which every run manifest records (an optional field; [02](02-data-model.md) §11). An override
  of any other kind, which none is yet, will read nothing again.
- *A manifest written before this has no such field,* and then the config fingerprint decides,
  as it did. The committed store's latest manifest carries today's config fingerprint, so the
  first run after the change reads nothing it would not have read anyway.
- *§10.4 said an overrides change re-evaluates "the works the overrides name".* The code has
  always read every record, and it has to: a lifted override is gone from the file, so nothing
  left in it names the work that now needs reading. The text now says so.
- *Verified offline* (`tests/test_pipeline.py`), each run on a cold cache so that a text read
  again shows as a request. After an edit to `channels.yaml` a run reads no text, where the old
  comparison fetched all three test papers' PMC texts again. Adding an exclusion reads its work;
  the same overrides a week on read nothing; lifting it reads the work again. A manifest stripped
  of the field falls back both ways: nothing read on an unchanged config, everything after an
  edit.

**Changed 2026-09-26, so the funding sources can be asked** (Phase 9; §7, §11.3, §12.3):
- *§7, the client can POST.* NIH RePORTER and USAspending answer only a JSON body, so
  `post_json` sends one through the same retries, spacing, budget guard, cache and three modes as
  a GET. The body is canonical — sorted keys, no spaces — so a payload built in another order is
  the same request. A POST's cache key covers its method, URL, query and the hash of its body,
  taken after any key value in it is redacted. **A GET's key is unchanged**, pinned by a test
  against real cache lines, so no cache entry or recording made before is lost. A POST's index
  line adds `method` and `body_sha256`; a GET's line is byte for byte what it was, and the loader
  ignores fields it does not know.
- *§7, three hosts and their rates:* NIH RePORTER 1/s, as its API documentation asks; NSF's award
  search 2/s; USAspending 2/s. Each is required by the settings schema.
- *§7, USAspending's certificate verifies under httpx.* The funding research called it with
  urllib, which failed TLS verification there, and fell back to curl. Measured 2026-09-26 with one
  request through `post_json` and httpx's default verification — its bundled `certifi` roots,
  under uv's Python and OpenSSL 3.5, with no system trust store involved, as on a runner: HTTP 200,
  verified. So `truststore` is not added (§3.1), and verification is never turned off. The same
  check against RePORTER answered HTTP 200: 13 rows for P41GM103533 without its subprojects, the
  first (FY2012) awarded $2,078,690.
- *§12.3, what a recording loses:* RePORTER's `abstract_text` and `phr_text` join the stripped
  fields, and PubMed's XML loses its `<Abstract>` and `<OtherAbstract>` elements. XML that still
  holds an `<AbstractText>` after that is not recorded at all, and the guard test flags one.
- *§11.3, the download cache's key is `dlcache-v2-`.* Code from before POST reads an index line
  strictly and fails on the two new fields, so a rolled-back workflow, which asks for
  `dlcache-v1-`, must never restore a cache this code wrote. This code reads a v1 cache, so
  `dlcache-v1-` is its fallback restore key and the first v2 run starts warm
  ([07](07-operations.md), changed 2026-09-26).

**Changed 2026-09-26, so the weekly run falls inside NIH RePORTER's window** (Phase 9, B10;
C4, §8, §11.3; [09](09-funding-impact.md) F12, §13):
- *C4 and §11.3, Saturdays 07:17 UTC* (`17 7 * * 6`), where it was Mondays 13:17. RePORTER asks
  for large jobs at weekends or between 9 PM and 5 AM Eastern, and the funding refresh is one
  ([09](09-funding-impact.md) §5.1); Monday 13:17 UTC is 08:17 or 09:17 in New York, a weekday
  morning. 07:17 UTC is 03:17 Eastern in summer and 02:17 in winter, Saturday both ways. NCBI
  asks the same window of any series of more than 100 E-utilities requests, as a cold-cache run
  makes (313 on the first, 604 on the rule change above; [08](08-implementation.md) §5), and the
  Monday schedule was outside it. "The first Saturday" cannot be written in cron, whose
  day-of-month and day-of-week are ORed when both are set, so anything monthly is decided in code,
  as the funding refresh's 28 days are. The commit that changes the line makes its author the
  recipient of the scheduled run's failure email ([07](07-operations.md) §6).
- *§8, `smoke` checks the funding sources, and they never block.* Each has a known answer,
  confirmed live on 2026-09-26: NIH RePORTER (P41GM103533's 13 parent rows, FY2012–2021, every one
  with an amount; PMID 19070509 linked to S10RR017262), the NSF award 1908587's
  `fundsObligatedAmt`, USAspending's `total_obligation` for NNX14AJ87G ($796,089.19, within 1%),
  PubMed's grant list for 19070509, OpenAlex's `amount` for award G3111500291, and one Crossref
  funder batch answering both of two DOIs (its requests are counted, since the adapter's per-DOI
  fallback would hide a batch filter that stopped working). Eight requests, $0.0001 of OpenAlex.
  They are classified as every check is, an outage `DOWN` and a changed shape `FAIL`, but
  **funding must never block the publication update** ([09](09-funding-impact.md) F16), so none of
  them can make `smoke` exit non-zero: the verdict names them apart, and the funding stage
  degrades without them. An exception of any kind in one is caught for the same reason.

**Changed 2026-09-26, two configuration files for funding** (Phase 9, B3; §10; [09](09-funding-impact.md)
§8.4, §7.2):
- *§10, `funding.yaml` and `exchange_rates.yaml`* join the validated config (§10.7), with
  `schemas/config/funding.schema.json` and `exchange_rates.schema.json`. `funding.yaml` ships with
  `enabled: false`, so nothing reads it yet but stage 0.
- *§10.4's guard has a twin.* The **funding fingerprint** covers `funding.yaml` without its
  `funding_version`, and may change only with it: every manifest now records
  `funding: {version, fingerprint}`, and stage 0 fails a run whose file changed under the same
  version, as it does for `rule_version`. A manifest from before 2026-09-26 has no block and is not
  compared. The exchange rates are outside the fingerprint, since every amount is recomputed from
  them each run, and grant overrides are too ([09](09-funding-impact.md) §6.6). Neither file is in
  the rules or the overrides fingerprint, so an edit to one re-reads no text and re-evaluates no
  work; like any config file, both are in the config fingerprint.

**Changed 2026-09-26, the funding stage, 8b, off by default** (Phase 9, B7; P1, §5, §8, §9;
[09](09-funding-impact.md) §9):
- *§5, stage 8b.* Between stages 8 and 9, after status so that work IDs are final after merges,
  and before the quality checks so that its degradations count towards the three-runs alert. It
  decides the grants each included work lists and what each is worth, and hands the four files of
  `store/funding/` to stage 9, which writes them in place of the copied ones, and to stage 11,
  which exports them; stage 13 no longer carries `funding/` forward. It first checks its own
  output against the store's funding invariants (F1–F7) and builds from it the export stage 11
  would, so nothing in it can stop the run at the gate or at the export. `funding.yaml` ships
  with `enabled: false`, and then the stage carries the stored funding forward and asks nothing:
  a run is the run it was.
- *§8, `run --funding auto|full|skip`.* `auto`, the default, makes a full refresh when one is
  due and the run started inside NIH RePORTER's window; `full` makes one now, inside the window or
  not; `skip` decides nothing. `--channels` implies `skip`, since a partial run must change
  nothing, and so does `enabled: false`. A skipped run still moves a merged work's funding line
  onto the work that survives and drops a departed work's, or the gate would refuse the store.
- *§9, the failure rows below.* Each funding source degrades on its own, a reply of a changed
  shape included, since `smoke` does not stop the run for them; a work whose answers are
  incomplete keeps its stored funding, and a new one gets none until a source answers. RePORTER's
  HTTP 403 is an alert: a possible block of the runner's address. An unexpected error in the
  stage, or output its own check refuses, degrades `stage:funding`, alerts, and carries the
  stored funding forward, and the publication data is written as usual.
- *P1, "search everything on every run", governs discovery.* Funding facts are asked on a
  schedule instead ([09](09-funding-impact.md) §9.2): RePORTER's links and OpenAlex's awards every
  run, PubMed and Crossref for new records and every 28 days, JATS once per record, and a miss
  again only after 90 days. A missed week of discovery is a missed paper; a grant's lifetime total
  moves slowly, and RePORTER asks for restraint. It is the same reading as unreadable text's
  recheck under P9.

**Changed 2026-09-27, the funding stage switched on and measured** (Phase 9, B9; §13;
[09](09-funding-impact.md) §17): the seed enabled stage 8b. §13 gains its time and cost, taken
from the seed's full refresh and a same-day incremental rerun on a copy of the seeded store.

**Changed 2026-12-07, R1 follows its list entry** (§6.3; Phase 2 §13; [08](08-implementation.md)
§3.9):
- *§6.3, an R1 entry whose list entry is matched to another work.* Stage 3b matches every list
  entry again on each run, and an entry with no PMID is matched by title, so a paper stored for
  the first time can take an entry from the work that had only resembled it. §6.3 kept the stored
  R1 entry on the first work, as "not reproduced, the source stopped showing it". The entry then
  named one work while another carried its evidence, which Phase 2 §14's invariant 4 refuses, so
  the gate stopped every run from 2026-11-28 and nothing was written for two weeks. The stored
  entry now leaves the work the list entry has left. It is not marked `superseded`, since no rule
  changed, and nothing is lost: the entry's new work derives the same evidence with the entry's
  own dates. The run report notes each one. It applies when the list could not be fetched too
  (§9): the stored list is matched against this run's works all the same.

**Changes made while implementing M5** (2026-09-20):
- *§8 and §11.3:* `run` writes **`commit`** to `$GITHUB_OUTPUT` as well as `status` and `run_id`.
  The workflow has no other way to know whether the run committed anything, and it needs the
  hash twice: to decide whether to push at all, and to say which commit the key scan reads.
- *§12.4, the coverage threshold:* set to **80%**, measured at 84%. The shortfall is the
  live-only shell (`smoke.py`, `runtime.py`), which no offline test can reach. It lives in
  `[tool.coverage.report]`, so it applies wherever coverage runs rather than slowing a local
  `pytest`.

**Changes made while implementing M4** (2026-09-20):
- *§5 stage 6, the record a version link creates:* it is written with `fulltext.status`
  `unavailable`, checked today and rechecked in the ordinary 90 days. The stage's own wording —
  "the article needs no text of its own, because evidence applies to the whole work" — settles
  the question its status enum leaves open, and dating the recheck today instead made the next
  run rewrite the record, which breaks Phase 2 §15's no-diff rule for one run.
- *§9, a source that answers "no such record":* Crossref's 404 is a fact about the DOI, not an
  outage, so it does not degrade the run. Anything else does, and stage 6 then stops asking that
  source for the rest of the run rather than spending minutes of backoff on the same answer.

**What the review changed (Draft 2 → 3):**
- Metadata for every record is refreshed each run, before the rules (stage 3). Draft 2 took it
  from stage 8, which runs after the rules and never touched works that weren't included.
- Preprint-only works are checked each run for a published version (stage 6).
- A fourth run outcome, **alert** (§9).
- `last_seen` is advanced at most every 28 days in work files (P11).
- Test recordings never contain full text or abstracts (P10, §12.3).
- Staff config is part of the rules fingerprint (P15, §10.4).
- Secret handling covers the NCBI key; secrets are scoped to single workflow steps; actions are
  pinned (§7, §11).
- `defusedxml` added (P14).
- The staged write and a clean-tree check (§5).
- Phase 1 items that had no home: the ORCID check and the misspelling searches (§10.2, §10.3).

---

## 1. Requirements

1. **Unattended and correct.** No human review (Phase 1 §2). A run either finishes with a
   validated store, or changes nothing.
2. **Starts cold.** A GitHub Actions runner has no dependencies installed and no download cache.
   The pipeline must be correct with an empty cache; a warm cache only makes it faster.
3. **Idempotent and deterministic.** Two runs on the same day on unchanged sources produce no
   data diff (Phase 2 §15). Weekly runs on unchanged sources change only the files listed in
   Phase 2 §15.
4. **Never loses a work by accident.**
   - A source outage or empty response never removes anything.
   - Works leave only through a rule-version change or an exclude override (Phase 2 §13).
5. **Polite and cheap.** Rate limits, retries and a contact address. OpenAlex spend stays well
   under the free $1/day.
6. **Everything tested, type-checked and linted.** pytest, mypy (strict) and ruff. Tests run
   offline with no secrets.
7. **Auditable.** Every run writes a readable report. With no human review, the report is the
   audit trail, and anything that needs a person raises an alert (§9).

## 2. Decisions

Agreed 2026-09-19 (Draft 2):

| # | Decision |
|---|---|
| P1 | **Search everything on every run.** No date watermarks. Text is downloaded only when a record needs evaluating (§6). *Discovery only: funding facts are refreshed on a schedule ([09](09-funding-impact.md) §9.2; changed 2026-09-26).* |
| P2 | **Fixed stage order with a validation gate** (§5). Nothing after validation runs if validation fails. |
| P3 | **The pipeline commits each successful run.** The update workflow pushes it. |
| P4 | **A failing source degrades the run, never shrinks the data** (§9). |
| P5 | **Python 3.12 package** with a command-line interface. Few dependencies. |
| P6 | **Everything tunable in `config/*.yaml`.** Changing the rules means bumping `rule_version`, which re-evaluates every work. |
| P7 | **A readable report every run,** shown on the Actions page and committed with the data. |
| P8 | **Tests:** the Phase 1 test papers become automated tests; the sample store is the expected output; tests replay recorded responses; live checks run only in the update workflow. |
| P9 | **Weekly schedule, plus a manual trigger.** Papers with unreadable text are re-checked every 90 days. |
| C1 | **`pyproject.toml` + `uv.lock`**, replacing `requirements.txt`. Development tools go in a dev group. The same `uv` commands work locally and in CI. |
| C2 | **ruff** (lint and format), **mypy --strict**, **pytest** with coverage reported. A coverage threshold is set once the code settles. |
| C3 | **Data commits go directly to `main`,** one bot commit per run, after validation. |
| C4 | **Weekly** (Saturdays since 2026-09-26; Mondays before), plus manual `workflow_dispatch`. |
| C5 | **The OpenAlex key is a GitHub Actions secret.** The contact address lives in `config/settings.yaml`. An NCBI key is an optional secret. |
| C6 | **Run report** in the workflow's job summary and in `store/runs/`. A failed or alerting run triggers GitHub's standard failure email. |
| R1 | **The repository is public.** This affects secrets, the cache, test recordings and inactivity handling (§11.4, §12.3). |

From the review (2026-09-19):

| # | Decision |
|---|---|
| P10 | **No full text and no abstracts in the repository, including test recordings.** Text tests use synthetic JATS documents; recordings are scrubbed of abstract fields when made (§12.3). |
| P11 | **`last_seen` in work files and `candidates.jsonl` advances at most every 28 days.** Weekly advancing would rewrite every work file every week. `official_list/entries.jsonl` keeps exact dates (Phase 2 §5.3, §7). |
| P12 | **A fourth run outcome, `alert`:** data written and committed as usual, but the workflow fails so GitHub emails the maintainer (§9). |
| P13 | **R6 evidence is kept when our own text later becomes readable** and shows no mention, and the report flags it. It follows the ordinary rules afterwards: at the next rule-version change it is re-derived, and superseded if not reproduced (§6.3). |
| P14 | **XML is parsed with `defusedxml`,** not bare `xml.etree`. The text comes from outside, and ruff's `S` rules (S314) flag the standard-library parser. |
| P15 | **The rules fingerprint covers `rules.yaml` and `staff.yaml`.** R7 depends on staff name forms and tenure, so a staff change is a rule change (§10.4). |

## 3. Architecture

**Pure core, thin impure shell.** Everything that decides anything (text extraction, rules,
matching, status) is a pure function of its inputs, so it can be unit-tested without the
network. Network access, the cache and file writes sit at the edges, behind small interfaces
that tests replace.

```
             ┌──────────────────────────── impure shell ──────────────────────────────┐
  config/ ──►│ config.py   http.py ◄──► cache.py      sources/*  (one adapter each)     │
             │                  ▲                         │                            │
             │                  └──── replay / record ────┘                            │
             │ store/ (read, write, IDs, aliases)   git.py   report.py                 │
             └───────────────▲──────────────────────────────────┬─────────────────────┘
                             │  plain data in, plain data out   │
             ┌───────────────┴──────────── pure core ───────────▼─────────────────────┐
             │ text.py (JATS → blocks, sentences, sections)   rules/ (R1–R7, R3d)      │
             │ match.py (records → works)   versions.py (links, merges)                │
             │ status.py (inclusion, lifecycle)   evidence.py (identity, merge)        │
             │ validate.py (schemas + Phase 2 §14 invariants)                          │
             └─────────────────────────────────────────────────────────────────────────┘
                                     pipeline.py orchestrates the stages; cli.py wraps it
```

### 3.1 Repository layout (code)

```
pyproject.toml, uv.lock          packaging, pinned dependencies, ruff/mypy/pytest settings
src/uwpr_pubs/
  cli.py                         `uwpr-pubs` command (§8)
  pipeline.py                    stage orchestration (§5)
  config.py                      loads and validates config/*.yaml into typed objects
  http.py                        client: rate limits, retries, budget guard, secret stripping, modes (§7)
  cache.py                       content-addressed cache (Phase 2 §12)
  sources/                       uwpr_site, openalex, europepmc, ncbi, crossref, biorxiv, pride
  channels.py                    channel definitions → nominations (Phase 1 §5)
  store/                         typed models, reading and writing, ID minting, aliases
  text.py                        structural JATS parsing (Phase 1 §6.1)
  rules/                         one module per rule; pure functions returning evidence
  evidence.py                    evidence identity and merging across runs (§6.3)
  match.py, versions.py, status.py, metrics.py, overrides.py
  validate.py                    replaces tools/validate_store.py (same checks)
  report.py                      markdown report and run manifest
  stages/export.py               hook for Phase 5 (a no-op until specified)
  git.py                         commit step
config/                          settings, staff, channels, rules, fixtures (§10)
schemas/                         Phase 2 schemas, plus schemas/config/ for config files
tests/                           unit/, fixtures/, recordings/, test_*.py (§12)
.github/workflows/check.yml, update.yml   (§11)
.github/dependabot.yml           keeps pinned actions current (§11.1)
```

**Dependencies:**
- runtime: `httpx`, `pyyaml`, `jsonschema`, `defusedxml` (P14);
- dev group: `pytest`, `pytest-cov`, `mypy`, `ruff`, and type stubs for the runtime libraries
  that lack their own (`types-PyYAML`, `types-defusedxml`, `types-jsonschema`).

Nothing else without a reason recorded here. The official-list pages are parsed with the
standard library's `html.parser`.

## 4. Run modes

| Mode | Network | Used by |
|---|---|---|
| `live` | Yes; responses are written to the cache | Update workflow, local runs |
| `replay` | None. Every request is answered from recordings; a missing recording is an error. | Tests, offline debugging |
| `record` | Yes; responses are also saved as test recordings, scrubbed (§12.3) | Creating or refreshing test recordings |

One more switch: `--dry-run` runs every stage but writes nothing and doesn't commit. The mode is
part of the run ID (Phase 2 §11).

## 5. Stages

`uwpr-pubs run` executes these in order. Stages 0–8 work on the in-memory store. Stage 9
serialises the new store to a staging directory and validates the files there. Stages 10–12 add
their outputs to the staging directory. Only stage 13 touches the real `store/` and `export/`.

| # | Stage | What it does | Spec |
|---|---|---|---|
| 0 | **Pre-check** | Load config (schema-checked) and the committed store. Refuse to run if `store/` or `export/` has uncommitted changes (except with `--dry-run`); a half-finished earlier run is reset with `git checkout`. Run the validator; if the committed store is invalid, stop. Rules-fingerprint guard (§10.4). | Phase 2 §14 |
| 1 | **Official list** | Fetch the index page and the year pages it links to (`settings.official_list`); parse the entries. The "year page" in an entry's key (Phase 2 §7) is the page's year heading ("2026"), or `older` for the page headed "2021 and Previous Years", not its URL. That keeps keys stable when the current year moves from `/publications/` to its own page. Save raw pages only when their hash changes. Update `entries.jsonl` first/last seen (exact dates). Parse check: every page must yield entries, and the total must not fall more than 10% from the last run — that total being the number of entries in `entries.jsonl` last seen on the previous run's date — otherwise treat the list as a failed source (§9). | Phase 1 §5 A; Phase 2 §7 |
| 2 | **Discover** | Run every enabled channel (Phase 1 §5). Output: nominations (external IDs + channel). Kept for later stages: the B1 and B2 result records (R2 metadata), and the DOI sets of the three R6 phrase queries. Check the staff OpenAlex IDs against ORCID (§10.2). | Phase 1 §5, §5.1, §6.5 |
| 3 | **Resolve and refresh** | Match each nomination to an existing record or work (Phase 2 §4), else create a record and work. Apply the record-type filter and the 2006 window. Update discovery first/last seen. Then **refresh OpenAlex metadata for every record** in the store, included or not, by batched ID filter (50 per request; about 22 requests, ≈ $0.002). This single fetch supplies R2 and R5 metadata and the citations for stage 8. | Phase 1 §8; Phase 2 §4, §6 |
| 4 | **Fetch text** | For each record that needs evaluation (§6.1), get readable text in source order (Phase 1 §7). | Phase 1 §7 |
| 5 | **Apply rules** | Run R1–R7 and R3d; produce evidence under the current `rule_version`. Merge with stored evidence (§6.3). Record signals (§6.4). | Phase 1 §6 |
| 6 | **Versions** | Link preprints and articles; merge works (lower ID survives); apply merge and split overrides. **Check every preprint-only work for a published version** (bioRxiv `published`, Crossref relation, OpenAlex locations). Create the article's record even if no channel nominated it. The article needs no text of its own, because evidence applies to the whole work. | Phase 1 §8; Phase 2 §4, §9 |
| 7 | **Status** | Compute inclusion (Phase 2 §13). Move works between `works/` and `candidates.jsonl`. Record reasons and signals. | Phase 2 §6, §13 |
| 8 | **Citations** | Build the metrics for every record of every included work from the stage 3 refresh. Write `latest.jsonl`; copy it to `<YYYY-MM>.jsonl` on the month's first run. | Phase 2 §10 |
| 8b | **Funding** | The grants each included work lists and what each is worth: the lines of `store/funding/`, which stage 9 writes and stage 11 exports. Checked against the funding invariants and the export before it is handed on; on failure the stored funding is carried forward. Off (`enabled: false`) until the seed. *Added 2026-09-26.* | [09](09-funding-impact.md) §9 |
| 9 | **Validate (gate)** | Write the new store to a staging directory and run the same validator as stage 0 on it (schemas and invariants). The positive test papers present in the store must still be included (§12.2). **Failure ⇒ stop; nothing is written.** | Phase 2 §14 |
| 10 | ~~Knowledge base~~ | **Retired 2026-09-20** with Phase 4. The number is not reused, so stages 11–13 keep their identities in every manifest written before then. | — |
| 11 | App export | Write `export/` (Phase 5). No-op until Phase 5 is specified. | Phase 5 |
| 12 | Report | Build the run report and manifest (§10.6, Phase 2 §11), including the run status (§9). | |
| 13 | Write and commit | Move the staged files into place, one atomic rename per file. Delete only work files whose works have left `works/`; everything else the pipeline did not regenerate this run (page snapshots, monthly metrics, earlier run manifests, `.generated.json`) is carried forward untouched. `funding/` is stage 8b's to write, every run. `git commit` with a summary message (skipped with `--dry-run` or `--no-commit`). | Phase 2 §15 |

**`last_seen` (P11).** Wherever a stage "updates `last_seen`" in a work file or
`candidates.jsonl`, it advances the date only when the stored value is at least
`settings.last_seen_refresh_days` (28) old. When an official-list entry disappears, its R1
evidence takes the entry's exact dates from `entries.jsonl`.

## 6. Evaluation details

### 6.1 Which records need text

A record is (re)evaluated in stages 4–5 when any of the following holds:
1. it is new;
2. its `fulltext.recheck_after` date has passed (90 days after an unreadable result);
3. its evidence has a `rule_version` older than the current one. For a work that is not
   included, the `rule_version` on its `candidates.jsonl` line plays this role;
4. the work overrides in `overrides.yaml` changed since the last run: their fingerprint differs
   from the latest manifest's (§10.4; changed 2026-09-26). Every record is read, not only the
   works the overrides name. Without this, a work excluded by an override that is later removed
   would never be reconsidered, and once removed, the override no longer names it.

**Evidence that needs no text is refreshed every run for every record:**
- R1, from the official list (stage 1);
- R2 metadata:
  - OpenAlex `awards`, from the stage 3 refresh;
  - Crossref `funder[].award[]`, from the B2 channel's result records;
- R5 from OpenAlex raw affiliation strings (stage 3 refresh). R5 from JATS `<aff>` needs text;
- R6, from the phrase queries in stage 2. As Phase 1 §6.5 says, it fires only on records with
  no readable text of our own;
- R3d, from PRIDE in stage 2.

**Load on a normal week:** text for a handful of new papers. **After a rule change:** text for
every record: 604 NCBI requests, and 6m 38s for the whole run on a cold cache (measured
2026-09-26).

### 6.2 Text for evaluation

- **Cold cache:** fetch the text again. **Warm cache:** use the cached copy (full text is
  immutable once fetched; Phase 2 §12).
- **If text is needed but can't be fetched** (source down):
  - the record's existing evidence is kept unchanged, not superseded;
  - it stays active (Phase 2 §13, as changed 2026-09-19), so the work stays included;
  - the work is flagged "re-evaluation pending" in the report, and the run is degraded.

### 6.3 Evidence identity and merging

Each evidence entry has an identity key, so repeated runs update it rather than duplicating it:

| Rule | Identity key |
|---|---|
| R1 | rule + list entry key |
| R2 (metadata) | rule + record + source + metadata field |
| R2 (text), R3, R4, R5, R7 | rule + record + section + hash of the normalised excerpt |
| R5 (OpenAlex) | rule + record + hash of the normalised affiliation string |
| R3d | rule + record + dataset accession |
| R6 | rule + record + phrase |
| override | rule + hash of the override's target, action and reason |

**Merging:**
- **Same rule version:**
  - a reproduced entry has its `last_seen` updated (subject to P11). R1's dates are the
    official-list entry's own: while the entry is listed they follow P11 too, and once it has
    gone R1 takes its exact last day (Phase 2 §7), so "listed from X to Y" is true to the day
    where it matters (changed 2026-09-26). The dates that record when we looked (`source.retrieved`,
    R6's `query_date`) move only with `last_seen`;
  - a new entry is added;
  - an entry not reproduced keeps its `last_seen` (the source stopped showing it); it is not
    superseded;
  - except an R1 entry whose list entry now names another work (changed 2026-12-07). Its identity
    is the list entry, which names one work, so it leaves the work it was on and is derived on
    the entry's new one, with the entry's own dates. It is not superseded either. The report
    notes it, and lists the first work as removed if that was its only evidence.
- **New rule version:** every entry is re-derived.
  - A reproduced entry takes the new `rule_version` and keeps its `first_seen`.
  - An entry that is not reproduced is marked `superseded`.
  - Exception: when the record's text couldn't be fetched (§6.2), its entries are left as
    they were.

**R6 after text becomes readable (P13).** A 90-day recheck may find readable text for a record
that has R6 evidence. R6 then no longer applies to that record, so it is not reproduced, and
under the same rule version it is kept like any other entry. The report lists such records
("R6 not confirmed by our own text") when this happens. At the next rule-version change the
entry is re-derived and superseded, and the report shows any work that leaves as a result.

### 6.4 Signals for works not included

Stage 5 computes the `signals` of Phase 2 §6 in the same pass that applies the rules; stage 7
records them. Works not re-evaluated this run keep their stored signals. Each signal is a near-miss
that the rules deliberately don't count:
- `staff_coauthor`;
- `staff_ack_other`;
- `core_named`;
- `uwpr_tool_mention`;
- `uwpr_hardware_mention`;
- `uwpr_software_mention`;
- `near_miss_identifier`.

## 7. HTTP layer (`http.py`)

- **One client for all sources.**
- **Per-host rate limits:**

| Host | Limit |
|---|---|
| NCBI | 3/s (10/s with an optional key) |
| Europe PMC | 5/s |
| OpenAlex | 5/s |
| Crossref (polite pool) | 5/s |
| PRIDE | 2/s |
| bioRxiv | 2/s |
| UWPR site | 1/s |
| NIH RePORTER (added 2026-09-26) | 1/s |
| NSF award search (added 2026-09-26) | 2/s |
| USAspending (added 2026-09-26) | 2/s |

- **Retries:** exponential backoff with jitter on timeouts, 429 and 5xx, honouring
  `Retry-After`. At most 4 attempts, then the request fails and the channel or stage is marked
  failed (§9).
- **POST** (added 2026-09-26): `post_json` sends a canonical JSON body (sorted keys, no spaces)
  with the same retries, spacing, budget guard, cache and modes as a GET. Its cache key adds the
  method and the hash of the body; a GET's key and index line are unchanged.
- **Identification:** `User-Agent: uwpr-pubs/<version> (mailto:<contact>)`. OpenAlex and
  Crossref also get `mailto=<contact>`, and NCBI gets `tool=uwpr-pubs&email=<contact>`. The
  contact comes from `config/settings.yaml`.
- **Secrets:**
  - the OpenAlex key comes from `OPEN_ALEX_API_KEY`, and the optional NCBI key from
    `NCBI_API_KEY`;
  - every secret query parameter (`api_key`) is stripped from a URL before the URL is logged,
    cached, recorded or reported. Stripping is one function used by all of these paths;
  - an offline test sets fake keys and asserts that neither value reaches a log line, cache
    index, recording or report;
  - the update workflow checks its own commit for the real key before pushing (§11.3).
- **Budget guard:**
  - read `x-ratelimit-remaining-usd` on each OpenAlex response;
  - stop OpenAlex search requests if the run's spend exceeds `settings.openalex.max_run_usd`
    (default $0.50) or the remaining daily budget falls below $0.10;
  - either way the run raises an alert (§9); ID lookups and filters continue.
- **Measured spend: $0.0100 a run** (the first unattended run, 2026-09-20: 435 requests, of
  which 28 go to OpenAlex and the rest are free). The earlier $0.05 estimate was five times too
  high because it assumed paging through full-text searches, which `max_results` now stops at
  the first page. Every manifest records the real figure (`api.cost_usd`).

## 8. Command-line interface

```
uwpr-pubs run [--mode live|replay|record] [--dry-run] [--no-commit] [--channels A,B1,…]
              [--store DIR] [--summary-out PATH] [--funding auto|full|skip]
uwpr-pubs validate [STORE]            schemas + invariants (Phase 2 §14)
uwpr-pubs fixtures                    evaluate the Phase 1 test papers; exit non-zero on regression
uwpr-pubs smoke                       live check that each source still answers in the expected shape
uwpr-pubs explain <W-id|DOI|PMID>     everything known about one work: channels, evidence, status, reason
uwpr-pubs report [RUN_ID]             print a run report
```

`explain` is the tool for "why is (or isn't) this paper listed?"

`smoke` exits non-zero only when a publication source needs a person. An outage is reported and
forgiven, and a funding source never blocks, whatever it answered (changed 2026-09-26; see this
spec's header and [09](09-funding-impact.md) §13.2).

`run` exits 0 when it wrote a store (status `ok`, `degraded` or `alert`), and non-zero when it
failed. It writes its status and run id to `$GITHUB_OUTPUT` when that variable is set (§11.3).
`--store` (default `store/`) keeps development and tests away from the real store.
`--summary-out` receives the report even when the run fails before stage 13, so the workflow can
post it without guessing a filename. `--channels` implies `--no-commit`: a partial run must not
mark the channels it skipped as failed, advance any `last_seen`, or remove anything.

`--funding` (added 2026-09-26) chooses what stage 8b does: `auto` makes a full refresh when one is
due and the run started inside RePORTER's window, `full` makes one now, and `skip` carries the
stored funding forward. `--channels` implies `skip`, and so does `funding.yaml`'s
`enabled: false` ([09](09-funding-impact.md) §9.1–9.3).

## 9. Failure handling

Four outcomes:

| Outcome | Data | Workflow |
|---|---|---|
| **OK** | Written and committed | Passes |
| **Degraded:** some source failed; the next run is expected to make good | Written and committed; nothing is removed because of the failure | Passes; the report lists each degradation |
| **Alert:** something needs a person | Written and committed | **Fails** after pushing, so GitHub emails the maintainer |
| **Failed** | Nothing written or committed | **Fails** |

| Situation | Behaviour | Outcome |
|---|---|---|
| A channel's source fails | That channel's nominations are missing this run. Nothing is removed; `last_seen` isn't advanced for what it would have seen. | Degraded |
| Official-list fetch fails, or the parse check fails (§5 stage 1) | Existing list entries and R1 evidence are kept unchanged; no list entry is treated as removed. | Degraded |
| Text fetch fails for a record that needs evaluation | §6.2 | Degraded |
| Metadata refresh or citations fail | Stored metadata is kept; the previous `latest.jsonl` is kept | Degraded |
| The same source degraded in 3 consecutive runs | As degraded | **Alert** |
| OpenAlex budget guard trips | Remaining OpenAlex searches are skipped (§7) | **Alert** |
| Recall on the official list falls more than 5 points below the 82% baseline (Phase 1 §11) | Reported with the per-rule counts | **Alert** |
| A staff ORCID carries an OpenAlex ID missing from `staff.yaml` (§10.2) | Reported; channel G may be missing papers until the config is updated | **Alert** |
| Validation fails, or a positive test paper regresses | Stop before writing | **Failed** |
| Rules fingerprint changed without a new `rule_version` (§10.4) | Stop in stage 0 | **Failed** |
| A known-miss test paper starts passing (e.g. OpenAlex indexes its text) | Reported as good news | OK |
| An unexpected error | Stop before writing | **Failed** |
| A funding source fails, or answers in a changed shape ([09](09-funding-impact.md) §9.4) | Not asked again this run; a work whose answers are incomplete keeps its stored funding line, facts and all; nothing is removed | Degraded |
| NIH RePORTER answers HTTP 403 | As above; "possible IP block — RUNBOOK" | **Alert** |
| An error in the funding stage, or output its own check refuses (§5 stage 8b) | The stored funding is carried forward; the publication data is written as usual | **Alert** |
| A grant override names an NIH grant RePORTER does not hold | Reported; the override still applies | **Alert** |

- Consecutive degradations are counted from the `degradations` recorded in earlier run
  manifests (Phase 2 §11). Their `source` field uses a controlled vocabulary — `channel:<id>`,
  `source:<adapter>` or `stage:<name>` — so the same failure matches across runs.
- Sharp changes in per-rule and per-channel counts (§10.6) are warnings in the report only. They
  are too noisy to email about.

## 10. Configuration (`config/`)

All config files are validated against `schemas/config/*.schema.json` in stage 0. Every file
carries `schema: 1` (Phase 2 §15).

**Drafted 2026-09-19:** the five schemas and the real `config/*.yaml`, transcribed from Phase 1.
`tests/test_config.py` checks the following on every push:
- each file against its schema;
- every regex compiles;
- each Phase 1 §6.6 name form matches exactly its own staff member, and bare surnames match
  no one;
- every Phase 1 channel is configured;
- the R6 phrases are among the OpenAlex queries;
- the evidence labels equal those in the sample store.

It stands in for `uwpr_pubs.config` until that module exists.

### 10.1 `settings.yaml`

```yaml
contact: mriffle@uw.edu              # sent to APIs as mailto/email (public)
window_start: 2006
resource:                            # what the app names; added 2026-09-20 for Phase 5
  name: University of Washington Proteomics Resource
  short_name: UWPR
  url: https://proteomicsresource.washington.edu/
openalex: {max_run_usd: 0.50, min_remaining_usd: 0.10}
recheck_days: 90
last_seen_refresh_days: 28           # P11
list_drop_tolerance: 0.10            # §5 stage 1
recall_alert_points: 5               # §9
degraded_to_alert_after: 3           # §9
timezone_for_dates: UTC
```

### 10.2 `staff.yaml`

Per person:
- key and display name;
- the full-name forms used by R7 (including the `Hal+er` misspelling);
- verified OpenAlex author IDs and ORCID;
- tenure start and end (end `null` means current).

Contents are from Phase 1 §5.1. The file is part of the rules fingerprint (P15).

**ORCID check (Phase 1 §5.1).** Stage 2 asks OpenAlex for all author IDs that carry each staff
ORCID (a filter, about $0.0005 a run). An ID not in the file raises an alert (§9). The pipeline
never adds IDs itself: same-name authors exist, so a person confirms each ID.

### 10.3 `channels.yaml`

One entry per Phase 1 §5 channel and source. D3 and F each run on Europe PMC and OpenAlex, so
each has two entries.

```yaml
- id: C1
  source: europepmc
  description: UWPR award code or acronym in Europe PMC full text
  enabled: true
  queries:
    - '"UWPR95794" OR "UWPR 95794" OR UWPR*'
  max_results: 3000        # safety valve: more than this fails the channel loudly
```

A channel may have several queries. Channel G has none. It sets `queries_from_staff: true`, and
its queries are built from the staff OpenAlex IDs, each limited to that person's tenure. The early-era misspelling searches of Phase 1 §9
(`"Van Haller"`, `"vonHaller"`) are extra queries in channels E and D3, so the channel IDs in
the schemas are unchanged.

### 10.4 `rules.yaml`

- `rule_version` (format `YYYY-MM-DD.N`, Phase 2 §4);
- every pattern and word list from Phase 1 §6: resource-name forms, exclusion terms,
  thanks/work/disqualifier vocabularies, sentence-split exceptions, block elements, the section
  map, record-type filters and DOI-prefix exclusions;
- the plain-language evidence labels (Phase 2 §5.3).

**Rule changes (P15):**
- The **rules fingerprint** is the SHA-256 of the canonical JSON of the parsed `rules.yaml`
  (without `rule_version`) and `staff.yaml`. Comments and formatting don't count.
- The **config fingerprint** covers every `config/*.yaml` and `overrides.yaml`. A change to it
  alone re-evaluates nothing (changed 2026-09-26).
- Each run manifest records it (`rules_fingerprint`). Stage 0 compares it with the latest
  manifest: a changed fingerprint with an unchanged `rule_version` fails the run. An offline
  test runs the same check against the committed store, so the mistake is caught on push.
- The first run after a version bump re-evaluates every work (§6.1).
- The **overrides fingerprint** covers the `include`, `exclude`, `merge` and `split` overrides
  alone. Each run manifest records it (`overrides_fingerprint`), and a change re-reads every
  record (§6.1 item 4). A manifest from before 2026-09-26 lacks it, and then a changed config
  fingerprint does instead.

### 10.5 `fixtures.yaml`

The Phase 1 §12 test papers:
- real identifiers (DOI, PMID or PMCID) and the expected outcome: `include` with the expected
  rules, `exclude`, or `known_miss`;
- for offline tests, which recording or synthetic document backs each one (§12.3).

Several negative fixtures are described in Phase 1 §12 without an identifier. Each gets a real
paper where one is known from calibration, for example SAWN (10.1021/ac100372c) and the Hunt
Lab guide (10.1016/j.mcpro.2024.100875). Otherwise the fixture is synthetic, offline only.

### 10.6 Run report

A markdown file committed as `store/runs/<run-id>.md`, beside the JSON manifest, and also posted
to the workflow's job summary. The stages accumulate it as they run, rather than it being built
from the finished store, so a run that fails at the gate still produces one (written to
`--summary-out`, outside the store, since a failed run commits nothing). It contains:
- **Headline:** run status (OK, degraded or alert), duration, and OpenAlex spend. Failed runs
  post their report to the job summary only.
- **Alerts first,** each with what to do about it.
- **New works:** title, link, and each reason with its excerpt.
- **Works removed:** title and reason (rule change or override).
- **Works merged,** and **official-list entries appeared or disappeared.**
- **Quality checks:**
  - recall on the official list against the 82% baseline (Phase 1 §11);
  - per-rule and per-channel counts against the trailing 8-run average, with sharp changes
    flagged;
  - test-paper results;
  - R6 entries not confirmed by our own text (§6.3).
- **Degradations and their causes,** and works with re-evaluation pending (§6.2).

### 10.7 `funding.yaml` and `exchange_rates.yaml`

Added 2026-09-26 for Phase 9; [09](09-funding-impact.md) §8.4 is the specification.
- **`funding.yaml`**: `funding_version` and `enabled`; the refresh intervals and RePORTER's
  request window; NIH's institute codes, phase pairs and activity-code categories; the agencies,
  each with the OpenAlex funder IDs, Crossref funder DOIs and PubMed agency patterns that name it,
  its number prefixes and pattern and where its amounts come from; the DOE facility contracts;
  the institution-wide awards; the not-grants; OpenAlex's excluded and corrected provenances; and
  two alert thresholds. Any change needs a new `funding_version` (§10.4's guard, for funding).
- **`exchange_rates.yaml`**: US dollars per unit, by currency and year, as decimal strings, from
  the Federal Reserve's G.5A and, for currencies G.5A lacks, OECD's annual averages, with each
  source's release and retrieval date. Updated each January; outside the funding fingerprint.

`tests/test_funding_config.py` and `tests/test_config.py` check both against their schemas, every
pattern compiles, one funder ID names one agency, and every activity code among the grants NIH
links to the corpus has a category.

## 11. GitHub Actions

### 11.1 Environment setup (both workflows)

A fresh runner has only git and a system Python. Each workflow:

1. `actions/checkout`
2. `astral-sh/setup-uv` with its own dependency cache enabled, installing the newest uv that
   `[tool.uv] required-version` in `pyproject.toml` allows
3. `uv python install 3.12`
4. `uv sync --locked --all-groups`, which creates `.venv` and fails if `uv.lock` is stale

Locally the commands are identical, so "works on my machine" and "works in CI" mean the same
thing.

Every action is pinned to a full commit SHA, with the version in a comment. The update job can
push to `main`, so a moved tag must not be able to change what runs. Dependabot proposes updates
to the pins.

### 11.2 `check.yml` — on every push and pull request

```yaml
on: {push: {branches: ["**"]}, pull_request: {}}
permissions: {contents: read}
steps:                       # after §11.1
  - uv run ruff check .
  - uv run ruff format --check .
  - uv run mypy
  - uv run pytest --cov=uwpr_pubs --cov-report=term-missing
  - uv run uwpr-pubs validate store          # the committed store, once it exists
  - uv run uwpr-pubs validate samples/store  # the Phase 2 sample
```

No secrets and no network access by tests (§12.1), so it runs identically on forks' pull
requests.

### 11.3 `update.yml` — weekly data update

```yaml
on:
  schedule: [{cron: "17 7 * * 6"}]       # Saturdays 07:17 UTC (≈ 03:17 Eastern), in RePORTER's window; off the hour
  workflow_dispatch: {}
permissions: {contents: write}
concurrency: {group: update, cancel-in-progress: false}
timeout-minutes: 60
steps:                                   # after §11.1; no job-level secrets
  - actions/cache/restore  key: dlcache-v2-${{ github.run_id }}  restore-keys: dlcache-v2-   # v2: 2026-09-26
  - uv run uwpr-pubs smoke                                 # env: OPEN_ALEX_API_KEY, NCBI_API_KEY
  - id: run
    uv run uwpr-pubs run --mode live     # stages 0–13; commits locally; env: the same two secrets
  - append store/runs/<run-id>.md to $GITHUB_STEP_SUMMARY   (always, even on failure)
  - secret check: fail if the new commit contains either key's value   # env: the same two secrets
  - git pull --rebase && git push        # as github-actions[bot]; only if a commit was made
  - actions/cache/save  key: dlcache-v2-${{ github.run_id }}   (if the run wrote a store)
  - fail the job if steps.run.outputs.status == 'alert'   # GitHub emails the maintainer
```

Secrets are passed only to the steps that need them. Dependency installation (`uv sync`) and
the push never see them.

### 11.4 Consequences of the setup

- **Bot commits don't trigger `check.yml`.** GitHub doesn't start workflows from commits made
  with `GITHUB_TOKEN`. So the update run validates and checks the test papers itself (stage 9)
  before committing.
- **Code and data never race.** Runs can't overlap (`concurrency`). The pipeline pulls the latest
  `main` before pushing; if the rebase conflicts, the run fails, and the next run starts clean.
- **The download cache is an accelerator only.**
  - GitHub evicts caches unused for 7 days, so a weekly run may start cold (requirement 2).
  - Size: about 120 MB, against a 10 GB repository limit.
  - A new cache is saved each run, and older ones age out automatically.
- **Public-repository specifics:**
  - The API keys are available only to the update workflow on `main`. Forks' pull requests
    never receive secrets.
  - The download cache holds only publicly readable content (PMC, OpenAlex and the other APIs'
    responses) and never a key. Pull-request workflows can read caches created on `main`, and
    that is acceptable for this content.
  - GitHub disables scheduled workflows in public repositories after 60 days without activity.
    The weekly data commit should count as activity; §15 has an item to confirm this after the
    first two months. If it doesn't count, a monthly keep-alive step is added.
- **Branch protection.** If `main` is protected, the bot must be allowed to push: either
  exempt `github-actions[bot]`, or push with a deploy key or GitHub App token. This is decided
  when branch protection is enabled.
- **Later additions (Phases 4, 6 and 7):**
  - deploying the web app, e.g. to GitHub Pages, becomes a final job in `update.yml`;
  - no further secret is expected: with Phase 4 retired, nothing in the pipeline calls an LLM.

## 12. Testing

### 12.1 Rules for all tests

- **No network.** A pytest fixture blocks sockets; any real request fails the test.
- **No real secrets.** Tests never read `OPEN_ALEX_API_KEY` or `NCBI_API_KEY`; the secret tests
  use fake values (§7).
- **Deterministic.** Fixed dates (the run date is injected, never read from the clock); no
  randomness.

### 12.2 What is tested

| Level | Tests |
|---|---|
| **Unit** (the bulk) | `text.py`: blocks, sentence splitting (initials, "et al."), sections, labels. Each rule: positive and negative sentences from Phase 1 §6 and 01a, including every exclusion and disqualifier. `match.py`: every matching path and title normalisation. `evidence.py`: identity and all merge cases in §6.3, including P11 and P13. `status.py`: every row of Phase 2 §13, R1 always wins, overrides, rule-change removal. `versions.py`: links, merges (lower ID survives), splits, a preprint gaining its article. `http.py`: retries, `Retry-After`, secret stripping, budget guard. `validate.py`: broken-store cases, one per invariant and schema (the 11 mutation cases from Phase 2 were scratch work and must be recreated). Config loading and the rules-fingerprint guard (§10.4). |
| **Test papers** | Every Phase 1 §12 fixture, through the real code: A, C, D, E, F, G, H, I, J pass; B and B2 are `known_miss`; the negative fixtures are excluded. Each is backed by scrubbed recordings and, where text matters, a synthetic document (§12.3). |
| **Replay** | The whole pipeline, stages 0–13, in `replay` mode over a small recorded corpus. It runs as a scripted two-run scenario: run 1 at one rule version, then run 2 at a new version with an overrides file. That reproduces the sample store's merge, override and rule-change removal, which one run cannot. The result is compared with an expected store built from the Phase 2 sample. |
| **Determinism** | The replay run twice on the same date gives a byte-identical store. |
| **Degradation** | The replay with one source's recordings removed: the run is degraded, and nothing is removed from the store. Three such runs in a row raise an alert. |
| **Live smoke** (`uwpr-pubs smoke`, update workflow only) | Each source returns the expected response shape for one known query. |

### 12.3 Recordings and synthetic documents (P10)

- **Location:** `tests/recordings/`, in the same content-addressed format as the cache.
- **Never committed:** full text or abstracts, whatever the paper's licence (CLAUDE.md,
  repository rules).
- **Text:** every case that needs a paper's text uses a **synthetic** JATS document in
  `tests/fixtures/`, labelled as synthetic. It reproduces the structure and only the relevant
  sentences, each within the excerpt limit (about 300 characters) and attributed to its paper.
  These are the same quotations the store already holds as evidence.
- **Metadata responses** (OpenAlex, Crossref, Europe PMC, PRIDE, bioRxiv) are recorded, but
  scrubbed when recorded:
  - OpenAlex `abstract_inverted_index`, Europe PMC `abstractText` and Crossref `abstract` are
    removed, and since 2026-09-26 NIH RePORTER's `abstract_text` and `phr_text`, and PubMed
    XML's `<Abstract>` and `<OtherAbstract>` elements; XML still holding an `<AbstractText>` is
    not recorded;
  - full-text responses (`efetch`, `fullTextXML`) are never recorded; a test that needs one is
    pointed at a synthetic document instead;
  - a test fails if any recording contains one of those fields, an `<AbstractText>` or a JATS
    `<body>`.
- **Refreshing:** `uwpr-pubs run --mode record` rebuilds the recordings. Updates are reviewed in
  the pull request diff.

### 12.4 Code quality settings (`pyproject.toml`)

- **ruff:** line length 110; rule sets `E, F, W, I, B, UP, SIM, RUF, PL, N, S`. In tests,
  `S101` (assert) and `PLR2004` (literal values) are off. `ruff format` for formatting, not
  applied to Markdown: the code blocks in the specs are illustrations.
- **mypy:** `strict = true`; no untyped definitions; `warn_unused_ignores`; checks `src` and
  `tests`.
- **pytest:** `--strict-markers`, `--strict-config`, strict xfail. Coverage (with branches) is
  reported every run; a threshold is enforced once the code settles.
- **Not checked:** the spec-phase scripts `tools/validate_store.py` and
  `samples/build_sample_store.py` (§14). They are records, and the validator is replaced by
  `uwpr_pubs.validate`.

## 13. Run time and cost

| Run | Time | OpenAlex | Other APIs |
|---|---|---|---|
| Normal weekly | **4m 34s measured** (2026-09-20, cold cache) | **$0.0100 measured** | Free |
| After a rule change | **6m 38s measured** (2026-09-26, cold cache; 604 NCBI requests) | **$0.0100 measured** | Free |
| Funding's full refresh (the seed) | **4m 46s measured** (2026-09-27, warm cache; stage 8b about 2 min) | **$0.0130 measured** | Free |
| Funding incremental (a normal week) | **1m 45s measured** (2026-09-27, warm cache, same day; stage 8b about 20 s) | **$0.0108 measured** | Free |
| Check workflow | 2–4 min | none | none |

Well within GitHub's free minutes for public repositories, and the OpenAlex free tier. The
metadata refresh of stage 3 adds about 22 filter requests (≈ $0.002).

**The funding stage (8b), measured at the seed** ([09](09-funding-impact.md) §9). Its span is read
from the timestamps of its first and last requests:

| | Full refresh | Incremental |
|---|---|---|
| Stage 8b (UTC) | 02:17:58–02:19:58, about 2 min | 02:24:55–02:25:14, about 20 s |
| Added to the run | 2.1 min: the whole run took 286 s, against 160 s with funding skipped (B9a, the same code and cache) | about 20 s |
| Requests | RePORTER 58, NSF 56, USAspending 26, OpenAlex 30, Crossref 9, PubMed 2 | RePORTER 13, NSF 6, USAspending 4, OpenAlex 8 |
| OpenAlex | $0.0030 of the run's $0.0130 | $0.0008 of the run's $0.0108 |

- Both runs are well inside docs/09's limits of +5 and +1 minutes.
- A full refresh comes every 28 days, after a `funding_version` bump, or with `--funding full`.
- The seed also re-read all 377 records once, because the last committed manifest had no
  overrides fingerprint. So its 286 s is a first run's, not a normal full refresh's.
- The other sources are free. RePORTER is sent at most one request a second.

## 14. Migration from the spec-phase tools

- `requirements.txt` is replaced by `pyproject.toml` + `uv.lock` (done 2026-09-19).
- `tools/validate_store.py` moved into the package as `uwpr_pubs.validate` and the
  `uwpr-pubs validate` command, with the same checks (done 2026-09-19).
- `samples/build_sample_store.py` stays as the spec-phase record of how the sample was made. The
  replay test (§12.2) becomes the maintained way to produce the expected store.
- Done 2026-09-19: the run manifest schema has the Phase 3 modes, `status`, `degradations` and
  `rules_fingerprint` (Phase 2 header). The sample was rebuilt to match; only its manifest
  changed.

## 15. Open items

1. ~~Knowledge-base generation (Phase 4).~~ **Retired 2026-09-20:** no generation, no LLM, no
   extra secret.
2. **App export (Phase 5) and deployment (Phases 6/7):** GitHub Pages from `update.yml`.
3. **Confirm the scheduled workflow stays enabled** after 60 days on bot commits alone
   (§11.4). If it doesn't, add a keep-alive.
4. **Branch protection** on `main`, and how the bot is allowed to push (§11.4).
5. ~~Measure OpenAlex spend in the first live runs and replace the §7/§13 estimates.~~ **Done
   2026-09-20:** $0.0100 a run, 4m 34s. The rule-change row of §13 was measured on 2026-09-26, on
   a local cold cache: 6m 38s.

## 16. Exit criteria

- [x] Reviewed and agreed (2026-09-19).
- [x] Draft 2 reviewed against Phases 1–2; gaps resolved (P10–P15, Phase 2 changes dated
      2026-09-19).
- [x] Config schemas (`schemas/config/`) drafted, with the real `config/*.yaml` validated
      against them (2026-09-19, §10).
- [x] `pyproject.toml` with ruff/mypy/pytest settings and an empty package that passes all three
      checks (2026-09-19; also rehearsed on a clean copy of the repository).
- [x] `check.yml` running green on GitHub (2026-09-19, run 35472415062), so the quality gate
      exists before any pipeline code.
