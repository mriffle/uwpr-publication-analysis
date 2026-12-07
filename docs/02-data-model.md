# Phase 2 — Data Model & Local Storage Specification

**Status:** **Frozen** · 2026-09-19 · the input to Phases 3–5. Changes from here are made
deliberately, dated, and noted in this header. The schemas (`schemas/`) and validator
(`tools/validate_store.py`) are part of the frozen spec.

**Changes since freezing** (all made 2026-09-19, from the Phase 3 review):
- *§13, active evidence:* "active" now means **not superseded**, which is what the validator
  always checked. Evidence on a record whose text could not be re-read after a rule change
  stays active until the record is re-evaluated (Phase 3 §6.2). The old wording ("produced by
  the current rule version") would have removed such works during a source outage.
- *§1, §12, §13, the cache:* the cache is an accelerator only. GitHub Actions runs often start
  with an empty cache, so re-evaluation reads the cache when it can and otherwise downloads
  again (Phase 3 §1).
- *§3, §4, what triggers re-evaluation:* the **rules fingerprint** covers `rules.yaml` and
  `staff.yaml`, because R7 depends on staff name forms and tenure. A change to either requires
  a new `rule_version`. Other configuration changes do not re-evaluate works.
- *§5.3, §6, §7, `last_seen`:* in work files and `candidates.jsonl`, `last_seen` is advanced only
  once it is at least 28 days old. Advancing it every week would rewrite every work file every
  week. `official_list/entries.jsonl` keeps exact dates.
- *§4, §5.2 and `common.schema.json`, list-only works:* `ids` gains a `list` key (the
  official-list entry key), accepted as a record's only identifier. Phase 1 §8 requires a
  list-only work when an entry matches nothing — 8 of 306 entries have no PMID — and invariant 5
  requires that work to be included, which the old `ids` rule made unrepresentable. The pipeline
  tries a title match first, so this is a last resort.
- *§6 and §11, excluded works:* `former_evidence` is written for `override_exclude` too, not only
  for `no_longer_meets_rules`; otherwise a work excluded by override loses its evidence and, since
  its line carries the current rule version, is never re-evaluated. `overrides.yaml` is part of the
  config fingerprint, so changing it re-evaluates the works it touches.
- *§5.1, §6 and §10, examples:* corrected against the schemas. `rule_version` needs its `.N`
  suffix, the candidates line needs `schema` and `fulltext.cache`, and the metrics line needs
  `schema`. The schemas and `samples/store/` were right; only the illustrations were wrong.
- *§18, the validator:* `tools/validate_store.py` moved into the package as `uwpr_pubs.validate`
  and the `uwpr-pubs validate` command, with the same checks (Phase 3 §14). It also now fails on a
  missing or empty store, and reports malformed JSON instead of raising.
- *§11 and `run.schema.json`, run manifest:* the incremental and full modes are gone, because
  Phase 3 searches everything on every run. `mode` is `live`, `replay`, `record` or `sample`, and
  the run ID ends with it. New required fields: `status`, `degradations` and
  `rules_fingerprint`.

**Changes made while implementing M4** (2026-09-20, both in the validator, §18):
- *§10, §14, metrics history:* a monthly `<YYYY-MM>.jsonl` may name a work that has since left
  `works/`, and a retired work ID in one is resolved through `aliases.json`. A month's file is a
  record of what was true that month, and a work can leave afterwards through a rule change, an
  exclude override or a merge; rewriting history to hide that would be worse than carrying it.
  It is now a warning for a past month and still an error for `latest.jsonl`. Without this, the
  first merge would have made the store invalid at the start of the following month.
- *§9, §14, a merge override not yet applied:* an override naming works that are still separate
  is a warning, not an error. As an error it made the stage-0 check reject the very store the run
  was about to fix, so a merge override could never take effect.

**Changed 2026-09-26, because §15 did not hold** (docs/03's header has the detail; docs/08 §3.6
the measurements). The first week on the seed rewrote all 339 work files and all 477 candidate
lines, with nothing changed but dates:
- *§5.3, R1:* its dates follow the 28-day rule while the paper is listed, and take the list
  entry's exact last day once it has gone, as §7 already said.
- *§5.2 and §5.3, the dates that record when we looked* — `records[].sources`, an evidence
  entry's `source.retrieved`, R6's query date — move only with `last_seen`.
- *§5.1, `updated`* changes only when something else in the file does.

**Changed 2026-09-26, override targets** (docs/08 §8 item 2):
- *§9 and `overrides.schema.json`:* a target is a work ID, or a list of them for `merge`. §9
  allowed "a DOI / PMID for a paper not yet in the store", but nothing ever resolved one: the
  pipeline matches overrides by work ID, so such an entry was loaded, validated with a warning
  and ignored. A paper the pipeline has seen has a work ID, candidates included, and one it has
  not seen has nothing for an override to attach to. The schema now rejects any other target,
  so config load stops the run instead of the entry doing nothing.

**Changed 2026-09-26, the run manifest** (docs/08 §8 item 9; docs/03's header has the detail):
- *§11 and `run.schema.json`:* a manifest may carry `overrides_fingerprint`, the fingerprint of
  the work overrides alone. Stage 4 compares it to decide whether every record must be read
  again, which the config fingerprint had decided, so an edit to any config file did. The field
  is optional, so every manifest written before it stays valid.

**Changed 2026-09-26, funding** ([09](09-funding-impact.md) §8; Phase 9 milestone B4). Additive:
a store without `funding/` is valid and checked exactly as before, and no work file changes:
- *§3:* `store/funding/` holds four line files — the grants each included work lists, the
  grants, the probes that found nothing, and the agencies — beside the work files, never in them,
  as `metrics/` is. Their schemas are `funding-citation`, `grant`, `funding-lookup` and `agency`;
  `common.schema.json` gains `grantKey` and `agencyCode`. Until the funding stage exists, a run
  carries them forward byte for byte.
- *§9 and `overrides.schema.json`:* a fifth action, `grant`, says what one string on one work is:
  `raw` (the string as written) and `grant` (a key, or null for "not a grant"), both required,
  and allowed on no other action. It decides nothing about inclusion. Stage 7 had mapped every
  override with a single target to its action, so a grant override written after an exclude would
  have undone it; status now reads only include and exclude overrides.
- *§14:* invariants F1–F7 for `funding/`, cited as "invariant F1" and so on to keep them apart
  from the eight above and from docs/09's decisions F1–F16. A grant override whose string is not
  on its work is a warning, as an unapplied merge is.
- *§15:* a funding line changes only when its data does.

**Changed 2026-09-26, the manifest's funding block** ([09](09-funding-impact.md) §8.4, §9.6;
Phase 9 milestone B3):
- *§11 and `run.schema.json`:* a manifest may carry `funding`, with the `funding_version` and the
  funding fingerprint the run ran with, both required inside it, and the funding stage's `mode`,
  `grants`, `amount_usd` and `requests` optional for it to fill. Stage 0 compares the version and
  fingerprint as it does the rules'. The block is optional, so every manifest written before it
  stays valid, and a run finding none compares nothing.

**Changed 2026-12-07, an R1 entry follows its list entry** (docs/03's header has the detail;
docs/08 §3.9 the failure it ended):
- *§13:* evidence can change a third way. When a list entry is matched to another work, its R1
  evidence goes with it, and is neither kept on the first work nor superseded there. Invariant 4
  (§14) already required it; the pipeline kept the entry, and the gate refused the store.

**Purpose:** define how the pipeline stores what it finds between runs, precisely enough to
implement.
**Depends on:** [01-discovery-strategy.md](01-discovery-strategy.md) (frozen). This spec uses its
rules (R1–R7), inclusion bar (§2.1), record types (§1), matching and versions (§8), and the
evidence fields it hands on (§13).

---

## 1. Requirements

1. **Accumulate.** A paper, once found, is never lost, even if a source stops returning it.
2. **Record why.**
   - Each included work carries the evidence behind it: rule, source, date and excerpt.
   - Each paper that is not included carries the reason it isn't.
3. **Handle versions.** A preprint and its journal article form one work.
4. **Feed the app.** The store holds everything a publication's detail view needs, or points to
   it in the cache. (Until 2026-09-20 this said "feed the knowledge base"; Phase 4 was retired
   because the store already held all of it but a summary, which is not wanted.)
5. **Re-check cheaply.** When a rule changes or new text appears, the pipeline reassesses from
   the cache when it has one, and otherwise downloads again (changed 2026-09-19).
6. **No human review.** The only human inputs are configuration and a small overrides file.
7. **Readable changes.** Every run's effect on the data is visible as a normal diff.

**Scale (measured 2026-09-19):**
- about 1,100 candidate works, of which about 340 are included;
- growth of perhaps 30–50 included works a year;
- full text of about 110 KB per paper (105 MB for the ~950 downloaded so far).

## 2. Decisions (agreed 2026-09-19)

| # | Decision |
|---|---|
| S1 | **Plain JSON files, no database.** |
| S2 | **One file per included work.** It holds the work's versions, identifiers, authors, evidence and inclusion status, and maps one-to-one onto its entry in the app. Works that are not included go in one table. |
| S3 | **Works that are not included are kept, with the reason.** |
| S4 | **Full text lives in a download cache outside version control.** The store keeps only excerpts and a fingerprint of each cached file. |
| S5 | **Generated content**, if there is ever any, is stored alongside the work with a fingerprint of its inputs, and regenerated only when those inputs change (§8). Nothing writes it today: Phase 4 was retired on 2026-09-20 and no summaries are generated. The envelope stays because it costs nothing and is the door left open. |
| S6 | **Permanent work IDs,** never reused. DOIs, PMIDs and similar are aliases. |
| S7 | **An overrides file** to force a paper in or out, with a reason. It is a correction tool, not a routine step. |
| S8 | **The project is a git repository** (initialised 2026-09-19, local). Each run's changes are committed. Hosting is decided in Phase 7. |

## 3. Repository layout

```
config/                         human-maintained; rules.yaml or staff.yaml changes re-evaluate every work
  settings.yaml                 contact address, API budgets, search window start (2006)
  staff.yaml                    staff: name forms, OpenAlex IDs, ORCID, tenure
  channels.yaml                 channel definitions (Phase 1 §5)
  rules.yaml                    rule vocabularies: patterns, exclusion terms, disqualifiers,
                                record-type filters (Phase 1 §6, §8)
  fixtures.yaml                 positive and negative test papers (Phase 1 §12)
overrides.yaml                  forced include/exclude, merge/split, and grant corrections (§9)
schemas/                        JSON Schemas for every file type below
store/                          machine-written, committed
  works/
    W-000123.json               one file per included work (§5)
    W-000123.generated.json     generated content for that work, if ever any (§8)
  candidates.jsonl              one line per work not included (§6)
  aliases.json                  every external ID and retired work ID → current work ID
  official_list/
    entries.jsonl               parsed list entries with first/last seen (§7)
    pages/<YYYY-MM-DD>/*.html   raw pages, saved only when their content changes
  metrics/
    latest.jsonl                citation figures from the most recent run (§10)
    <YYYY-MM>.jsonl             the first run of each month, kept as history
  funding/                      optional (added 2026-09-26; docs/09 §8.1)
    citations.jsonl             one line per included work: the grant strings it lists, and what
                                each resolved to, its NIH links, and the grants they come to
    grants.jsonl                one line per grant some included work lists: facts and amount
    lookups.jsonl               one line per probe that found nothing, or more than one thing
    agencies.jsonl              every agency a grant names, and every parent
  runs/<run-id>.json            one manifest per run (§11)
export/                         generated app input, committed (Phase 5)
cache/                          NOT committed: raw downloads and full text (§12)
```

Anything under `store/` and `export/` can be regenerated from `config/`,
`overrides.yaml`, the official-list snapshots and the cache. It is committed anyway, so that git
history is the audit trail.

## 4. Identifiers

- **Work ID:** `W-` plus six digits, minted sequentially the first time a work is seen, included
  or not. Minted IDs are never reused or renumbered.
  - A work keeps its ID when it moves between `works/` and `candidates.jsonl`.
  - Knowledge-base pages and app links use it.
- **Record ID:** `R-` plus six digits, minted for each version (preprint, journal article,
  repository copy). Internal only.
- **Aliases** (`aliases.json`) map to the current work ID. They cover normalised DOIs
  (lower-case, no resolver prefix), PMIDs, PMCIDs, OpenAlex IDs, PRIDE accessions, official-list
  entry keys, and retired work IDs.
- **Merges.** When two works turn out to be one, the lower ID survives and the other becomes an
  alias. The app resolves a retired ID to the surviving work, so an old link still opens.
- **Splits** (only via `overrides.yaml`) mint a new work ID for the part that leaves.
- **Record matching** order: DOI → PMID → PMCID → OpenAlex ID → normalised title plus year ±1
  (Phase 1 §8).
- **Alias keys** in `aliases.json` carry a type prefix: `doi:`, `pmid:`, `pmcid:`, `openalex:`,
  `pride:`, `list:` (official-list entry key), and `work:` (retired work ID). Example:
  `"doi:10.1021/acs.jproteome.5c00706": "W-000006"`, `"work:W-000005": "W-000004"`.
- **Rule version** format: `YYYY-MM-DD.N`, e.g. `2026-09-19.2`. The version is set in
  `rules.yaml`, and N increases for each change made on the same day.
- **Rules fingerprint:** a hash of `rules.yaml` and `staff.yaml`. It may change only together
  with the rule version (changed 2026-09-19; enforced as in Phase 3 §10.4).

## 5. Included work file (`store/works/W-000123.json`)

### 5.1 Structure

The file has six parts:
- **Status:** whether the work is included, since when, and on what basis (rules or override).
- **Canonical record:** the version shown by default, i.e. the journal article if there is one,
  otherwise the latest preprint.
- **Records:** every version of the work.
- **Evidence:** every reason for inclusion, on any version.
- **Discovery:** which channels found the work, and when.
- **Housekeeping:** created and updated dates, and the rule version used.

Illustrative example (values abbreviated):

```json
{
  "schema": 1,
  "id": "W-000123",
  "aliases": [],
  "status": {"included": true, "since": "2026-09-19", "basis": "rules"},
  "canonical": "R-000321",
  "records": [
    {
      "id": "R-000321",
      "kind": "article",
      "ids": {"doi": "10.1021/acs.jproteome.5c00706", "pmid": null, "pmcid": null, "openalex": "W4…"},
      "title": "Improvements to Casanovo, a Deep Learning De Novo Peptide Sequencer",
      "published": "2026-02-06",
      "year": 2026,
      "venue": {"name": "Journal of Proteome Research", "issn_l": "1535-3893", "publisher": "ACS"},
      "authors": [
        {"name": "…", "orcid": null, "openalex": "A5…", "staff": null, "corresponding": false,
         "affiliations": [{"raw": "…", "ror": "00cvxb145", "name": "University of Washington", "country": "US"}]}
      ],
      "topics": [{"domain": "…", "field": "…", "subfield": "…", "topic": "…", "score": 0.99}],
      "oa": {"status": "hybrid", "url": "…", "license": "cc-by"},
      "retracted": false,
      "fulltext": {"status": "unavailable", "checked": "2026-09-19", "recheck_after": "2026-12-18", "cache": null},
      "abstract": {"cache": "sha256:…"},
      "version_link": null,
      "sources": {"openalex": "2026-09-19", "crossref": "2026-09-19"}
    },
    {
      "id": "R-000322",
      "kind": "preprint",
      "ids": {"doi": "10.1101/2025.07.25.666826", "openalex": "W4…"},
      "title": "Improvements to Casanovo, a deep learning de novo peptide sequencer",
      "published": "2025-07-29",
      "year": 2025,
      "version_link": {"to": "R-000321", "method": "crossref_relation"},
      "…": "…"
    }
  ],
  "evidence": [
    {
      "rule": "R2", "criterion": 2,
      "label": "UWPR award code in the publisher's funding metadata",
      "record": "R-000321",
      "source": {"name": "OpenAlex", "url": "https://api.openalex.org/works/W4…", "retrieved": "2026-09-19", "cache": "sha256:…"},
      "section": "metadata",
      "excerpt": "UWPR95794",
      "detail": {"field": "awards[].funder_award_id"},
      "rule_version": "2026-09-19.1",
      "first_seen": "2026-09-19", "last_seen": "2026-09-19"
    }
  ],
  "discovery": [
    {"channel": "B1", "record": "R-000321", "first_seen": "2026-09-19", "last_seen": "2026-09-19"},
    {"channel": "B1", "record": "R-000322", "first_seen": "2026-09-19", "last_seen": "2026-09-19"}
  ],
  "rule_version": "2026-09-19.1",
  "created": "2026-09-19",
  "updated": "2026-09-19"
}
```

### 5.2 Records

| Field | Notes |
|---|---|
| `kind` | `article`, `review`, `letter`, `data-paper`, `book-chapter` or `preprint`. Excluded types (Phase 1 §1) never become records of an included work. |
| `authors[].staff` | Staff key (`eng`, `riffle`, …) when the author is matched by verified OpenAlex ID or ORCID (Phase 1 §5.1), else `null`. |
| `authors[].affiliations` | Keep the raw string as published; the ROR ID and name come from OpenAlex. |
| `topics` | From OpenAlex, stored with the record because they change rarely. |
| `fulltext.status` | One of `pmc_xml`, `epmc_xml`, `abstract_only`, `unavailable`. Records how hard we looked, which distinguishes "no evidence" from "could not read". |
| `fulltext.recheck_after` | When to look again for readable text (Phase 3 sets the interval). |
| `abstract` | A pointer into the cache, not the text. Abstracts are often copyrighted and stay out of git. **Decided 2026-09-20 (D11): they are never quoted.** The app links to the paper instead. |
| `version_link` | How this record was linked to its sibling: `crossref_relation`, `biorxiv_published`, `openalex_locations`, `title_author` or `override`. |
| `sources` | The date each source was last consulted for this record, advanced under the same 28-day rule as `last_seen` (changed 2026-09-26). |

### 5.3 Evidence

One entry per distinct reason, on any record of the work. The fields follow Phase 1 §13.

| Field | Values |
|---|---|
| `rule` | `R1`–`R7`, `R3d` (R3 applied to a dataset description), or `override` |
| `criterion` | 1 official list · 2 UWPR code as funding · 3 staff in their UWPR role · 4 facilities used. Mapping: R1→1; R2→2; R3→3 if the matched sentence names a staff member, else 4; R3d→4; R4→4; R5→3; R6→2 if the matched phrase is `UWPR95794`, else 4; R7→3. |
| `label` | Plain-language text for the app, taken from `rules.yaml` |
| `record` | The record the evidence was found on. `null` only for `override` evidence, which applies to the whole work. |
| `source.name` | `UWPR website`, `OpenAlex`, `Crossref`, `PMC`, `Europe PMC`, `PRIDE` or `overrides.yaml` |
| `section` | `official list`, `metadata`, `acknowledgements`, `funding`, `methods`, `main text`, `affiliation`, `author notes`, `dataset description`, `full-text index` or `override`. Located structurally (Phase 1 §6.1). |
| `excerpt` | The matching sentence, at most about 300 characters. For R1, none (see `detail`). For R6, none: the page says "phrase found in OpenAlex full-text index". |
| `detail` | Rule-specific facts. **R1:** list page, first seen, last seen. **R6:** phrase and query date. **R7:** staff key. **R3d:** dataset accession. **R2:** metadata field. |
| `rule_version` | The rule-set version that produced the entry (§13) |
| `first_seen`, `last_seen` | `last_seen` stops advancing if the source stops showing the evidence; the entry is not deleted. It is advanced only once it is at least 28 days old (`settings.last_seen_refresh_days`), so weekly runs don't rewrite every work file (changed 2026-09-19). The same applies to discovery entries and to `candidates.jsonl`. R1 follows it while the paper is listed, and takes the entry's exact last day once it has gone (§7). `source.retrieved` and R6's query date move only with `last_seen` (changed 2026-09-26). |
| `superseded` | Present only when a later rule version no longer produces this entry: `{"by_rule_version": …, "date": …}`. Superseded entries are inactive (§13). |

**Override evidence.** An `include` override adds an entry with `rule: "override"`,
`criterion: null`, `record: null`, `section: "override"`, source `overrides.yaml`, and the
override's reason as its label.

## 6. Works not included (`store/candidates.jsonl`)

One JSON object per line, sorted by work ID:

```json
{"schema": 1, "id": "W-000789",
 "records": [{"id": "R-001402", "kind": "article", "ids": {"doi": "…", "pmid": "…"}, "title": "…", "year": 2019}],
 "reason": "no_rule_fired",
 "signals": ["staff_coauthor:riffle", "core_named:drc"],
 "channels": ["G", "E"],
 "fulltext": {"status": "pmc_xml", "checked": "2026-09-19", "recheck_after": null, "cache": "sha256:…"},
 "rule_version": "2026-09-19.1",
 "first_seen": "2026-09-19", "last_seen": "2026-09-19"}
```

- `records` may be of any type, including excluded ones (`peer-review`, `dissertation`, …).
- `reason_detail` is required when `reason` is `excluded_record_type` (it names the type).
- `former_evidence` is required when `reason` is `no_longer_meets_rules`. It holds the work's
  evidence entries, each marked `superseded`, so the page history of why the work was once
  included is not lost when its work file is removed.

`reason` is one of:
- `no_rule_fired`
- `excluded_record_type` (with the type)
- `before_window` (published before 2006)
- `override_exclude`
- `no_longer_meets_rules`: the work lost its evidence because a rule changed (§13)

`signals` lists anything suggestive that is deliberately not sufficient: a staff co-author, a
staff member thanked outside R7, an excluded core named, a UWPR tool or hardware mention. They
answer "why isn't paper X listed?" without re-running anything.

## 7. Official list (`store/official_list/`)

`entries.jsonl` has one line per list entry:

```json
{"key": "list:2025:5f1c…", "page": "2025", "title": "…", "authors_text": "…", "venue_text": "…",
 "pmid": "40446802", "links": ["https://pubmed.ncbi.nlm.nih.gov/40446802/"],
 "work": "W-000045", "first_seen": "2026-09-19", "last_seen": "2026-09-19"}
```

- **Entry key:** a hash of the year page plus the normalised title, so entries without a PMID
  still have a stable identity.
- **Removed entries:** an entry that disappears from the site keeps its line; `last_seen`
  stops advancing, and the R1 evidence records both dates (Phase 1 §6.0).
- **Exact dates:** unlike work files, `entries.jsonl` advances `last_seen` on every run, so a
  disappearance is noticed in the run where it happens. The R1 evidence then takes the entry's
  exact `last_seen` (changed 2026-09-19).
- **Raw pages:** saved under `pages/<date>/` only when a page's content hash changes. They are
  small, and they are the primary source, so they are committed.

## 8. Generated content (`store/works/W-000123.generated.json`)

**Nothing writes this today** (changed 2026-09-20). It was the home for Phase 4's summaries and
subject tags; Phase 4 was retired because the store already held everything else it wanted, and
summaries were not. The envelope is kept, validated and carried forward by stage 13, so that
generated content has a defined home, a regeneration trigger and an owned-paths rule if it is
ever wanted. Subjects come from `records[].topics` instead, as OpenAlex reports them.

- **Why a separate file:** it keeps regenerated text out of the work file's diffs.
- **Content:** undefined. This spec fixes only the envelope:

```json
{"schema": 1, "work": "W-000123",
 "inputs": {"fingerprint": "sha256:…", "parts": ["canonical abstract", "full text", "evidence"]},
 "generator": {"name": "…", "version": "…", "date": "2026-09-19"},
 "content": {}}
```

- **When it is regenerated:** only when the input fingerprint or the generator version changes.
- **The app** renders a publication from the work file, plus this file if it ever exists.

## 9. Overrides (`overrides.yaml`)

The only routine human input besides configuration. Used when someone reports a mistake.

```yaml
- target: W-000210            # a work ID; `uwpr-pubs explain <DOI|PMID>` gives a paper's
  action: include             # include | exclude | merge | split | grant (below)
  reason: "PI confirmed samples were run at UWPR."
  by: mriffle
  date: 2026-09-20
- target: [W-000301, W-000377]
  action: merge
  reason: "Preprint and article; titles differ too much to link automatically."
  by: mriffle
  date: 2026-09-20
```

**Effects:**
- An `include` override creates evidence with `rule: "override"`, criterion `null`, and the
  reason as its label, so it is shown like any other reason.
- An `exclude` override moves the work to `candidates.jsonl` with `reason: override_exclude`.
- Overrides beat rules, except R1: a paper on the official list cannot be excluded by
  override (Phase 1 §6.0).
- A target that no longer resolves is reported by validation (§14).
- A `split` override lists the records that leave: `records: [R-000123]`.
- Dates may be written quoted or unquoted; YAML reads an unquoted date as a date object, and the
  validator treats it as the same ISO string.

**Grant overrides** (added 2026-09-26; [09](09-funding-impact.md) §6.6, §8.5). A `grant` override
says what one string on one work is — the grant it names, or `null` for "not a grant":

```yaml
- target: W-000222
  action: grant
  raw: U19AG02312              # the string as the work writes it
  grant: NIH:U19AG023122       # a grant key (docs/09 §8.2), or null
  reason: "The only RePORTER core one edit away; seven corpus papers are NIH-linked to it."
  by: mriffle
  date: 2026-10-03
```

- `raw` and `grant` are required, and allowed on no other action. `raw` is matched ignoring case,
  whitespace and dashes, and nothing else. A string of digits alone must be quoted, or YAML reads
  it as a number and the schema rejects it.
- **It decides nothing about inclusion.** Status reads only `include` and `exclude` overrides, so
  a grant override on a work, excluded or not, changes nothing about whether it is included; nor
  does it re-read any text (§11's overrides fingerprint leaves it out).
- Its target resolves like any other (§14, invariant 7). A string not seen on its work is a
  warning, like a merge not yet applied: it is the normal state until the next run reads the
  string, and in a store with no `funding/` yet the check is skipped with one warning. Two
  grant overrides answering one string on one work differently are an error.

## 10. Metrics (`store/metrics/`)

- **Kept apart from work files** so that weekly citation changes don't rewrite every work file.
- **One line per record** of an included work:

```json
{"schema": 1, "work": "W-000123", "record": "R-000321", "date": "2026-09-19", "source": "OpenAlex",
 "cited_by": 4, "cites_by_year": {"2026": 4}, "fwci": 1.8, "citation_percentile": 0.91}
```

- **Files:** `latest.jsonl` is replaced every run. The first run of each month is also kept as
  `<YYYY-MM>.jsonl`, giving a citation history at small cost (about 70 KB a month).
- **Scope:** which figures the app shows, and how they are defined, belongs to Phase 5.

## 11. Run manifest (`store/runs/<run-id>.json`)

Each manifest records:
- the run ID (start time plus mode: `live`, `replay`, `record` or `sample`), start and end, code
  version, the config and rules fingerprints (changed 2026-09-19), the overrides fingerprint
  (added 2026-09-26; older manifests lack it), and the funding version and fingerprint, with what
  the funding stage did (added 2026-09-26, [09](09-funding-impact.md) §9.6; older manifests lack
  them);
- the run status: `ok`, `degraded` or `alert` (Phase 3 §9). A failed run writes nothing, so it
  has no manifest;
- each degradation, with its source and cause;
- per channel: queries run, records nominated, new records, and errors;
- per rule: how many works it fired on, and how many new;
- recall on the official list (Phase 1 §11), and the fixture results;
- the changes: works added, works removed (with reasons), merges, list entries appeared or
  disappeared, and rule-version changes;
- API calls and cost per source.

## 12. Cache (`cache/`, not committed)

- **Content-addressed:** each response body is saved as `cache/blobs/ab/cd/<sha256>`.
  `cache/index.jsonl` records the URL, parameters, status, retrieval time, content type and
  hash.
- **Secrets are stripped before indexing:** the API key never appears in the cache. The contact
  address (`mriffle@uw.edu`) may appear.
- **Full text and abstracts are immutable once fetched successfully.** Search and metadata
  responses are refetched as Phase 3 specifies.
- **The store refers to cached files by hash** (`"cache": "sha256:…"`).
- **Loss is survivable:** if the cache is lost, refetching rebuilds it. Evidence excerpts already
  in the store keep inclusions explained even when text is no longer retrievable.
- **Size:** about 120 MB for the current corpus, growing a few MB a year.
- **An accelerator only** (changed 2026-09-19). Runs must be correct with an empty cache, as on
  a fresh GitHub Actions runner (Phase 3 §1). A warm cache only saves downloads.

## 13. Status, lifecycle and rule versions

**Inclusion status is recomputed every run:**

```
included = override_include
        or on_official_list                          # R1: always wins
        or (not override_exclude and any_active_evidence and passes_record_type_filter)
```

**Active evidence** is evidence that is not superseded (changed 2026-09-19; this is what the
validator checks). After a rule change, each record's evidence is re-derived, and entries the
new version no longer produces are superseded. Evidence on a record whose text could not be
re-read stays active, at its old rule version, until the record is re-evaluated (Phase 3 §6.2).
Three things can change evidence, with different effects:

| Change | Effect on evidence | Effect on the work |
|---|---|---|
| A source stops showing evidence (a page changes, an API drops a field) | Kept; `last_seen` stops advancing | Stays included (requirement 1) |
| A rule changes (new `rule_version` in `rules.yaml`) | Every work is re-evaluated, from the cache when present. Entries that the new version no longer produces are marked `superseded` and kept in the file | If a work has no active evidence left, it moves to `candidates.jsonl` with `reason: no_longer_meets_rules`, carrying its superseded entries as `former_evidence`, and the run report lists it |
| A list entry is matched to another work, e.g. once the paper it names is first stored (added 2026-12-07) | The entry's R1 evidence leaves the work it was on and is derived on the entry's new work, with the entry's own dates. It is not `superseded`: no rule changed | The first work stays included on its other active evidence. With none, it moves to `candidates.jsonl` with `reason: no_rule_fired`, and the run report lists it. A merge override joins the two if they are one paper (§9) |

**Lifecycle of a new record:**
1. Nominated by a channel.
2. Matched to an existing record or work (§4), or given a new record and work ID.
3. Text fetched, rules applied, and version links resolved.
4. Status computed.
5. If included, the work file is written; if not, the candidates line is written.
6. If two works turn out to be versions of one, they are merged (§4).

## 14. Invariants (checked before and after every run)

1. Every work ID is in exactly one place: `works/` or `candidates.jsonl`.
2. Every record belongs to exactly one work, and every external ID resolves to exactly one work.
3. Every included work has a canonical record of an included type.
4. Every included work has at least one active evidence entry, or is on the official list, or
   has an `include` override.
5. Every official-list entry maps to a work, and that work is included.
6. Every `cache` hash referenced by the store exists in the cache index (a warning, not an
   error, since the cache may be rebuilt).
7. Every override target resolves.
8. Every file validates against its schema in `schemas/`.

A failed invariant stops the run before anything is exported (Phase 3).

**`store/funding/`** (added 2026-09-26; [09](09-funding-impact.md) §8.6) has seven more, checked
only where the directory exists, and always cited as "invariant F1" and so on — never "F1" alone,
which is one of docs/09's decisions. Each error the validator reports names its invariant.

- **Invariant F1.** Every funding file validates against its schema, and holds one line per work,
  grant, probe (source and query) or agency.
- **Invariant F2.** Every citations line names an included work. A retired ID is an error.
- **Invariant F3.** A line's `grants` equals the union of its strings' grants and its NIH links'.
- **Invariant F4.** Every listed key is in `grants.jsonl`, and every grant there is listed.
- **Invariant F5.** Every grant's agency, and every parent, is in `agencies.jsonl`; no cycles.
- **Invariant F6.** Each amount agrees with itself: `usd == round(original × rate)`, halves to
  even, and `usd == Σ fiscal_years` for `reporter_fiscal_years`. It reads no config, so editing
  the rates cannot turn committed data red.
- **Invariant F7.** No `resource_code`, `facility_contract` or `not_a_grant` string lists a
  grant, and no grant's key or number contains the resource code (`rules.r2.code`).

A work with no citations line is allowed: a new work in a degraded run has none yet.

## 15. File conventions

- UTF-8 JSON with 2-space indentation, sorted keys, and a trailing newline.
- Arrays are sorted deterministically: records by kind then date, evidence by rule then record,
  and so on.
- Dates are ISO 8601.
- Writes are atomic (write a temporary file, then rename).
- Every file carries a `schema` version. Additive changes keep the number; breaking changes bump
  it and ship with a migration.
- Result: running twice on unchanged inputs produces no diff. Verified on the sample store: a
  rebuild from live sources was byte-identical.
- Weekly runs on unchanged sources change only `official_list/entries.jsonl`, `metrics/` and
  `runs/`, plus a `last_seen` refresh about once a month (§5.3; changed 2026-09-19).
- **A funding line changes only when its data does** (added 2026-09-26): a new string, link,
  grant, fact or probe, or a date moved by the same 28-day rule (docs/09 §8.1). Every array in a
  line is sorted, so writing the lines back, in whatever order they were built, gives the same
  bytes: citations by work, grants by key, lookups by source and query, agencies by code.

## 16. Left to later phases

- ~~**Phase 4:** the content of `generated.json` and the `kb/` pages.~~ Retired 2026-09-20;
  `generated.json` stays an empty envelope and abstracts are never quoted.
- **Phase 5:** which metrics are exported, and the app JSON derived from `store/`.
- **Phase 3:** refetch and recheck intervals, budgets, and the order in which stages run.
- **Phase 7:** where the repository and cache live, and whether the repository is public. Short
  evidence excerpts are quotations with attribution; a public repository is not expected to be
  a problem, but it should be confirmed then.

## 17. What building the sample taught us (2026-09-19)

Building a real sample store exposed several gaps. All are now fixed in this spec or in Phase 1.

| Finding | Fix |
|---|---|
| A work dropped by a rule change lost its history once its work file was removed | `former_evidence` on the candidates line (§6) |
| Flattened text glued headings onto sentences and started excerpts inside journal front matter | Structural sentence splitting (Phase 1 §6.1, dated change) |
| A listed paper's R3 match was a software credit ("Sequest HT search engine (…Proteomics Resource)") | `SEQUEST` and `search engine` added to the software exclusions (Phase 1 §6.3, dated change) |
| Affiliation excerpts began with footnote numbers ("3University of Washington…") | `<label>` dropped from affiliations (Phase 1 §6.1) |
| Affiliations can sit inside the author block, which text search skips | R5 searches `<aff>` elements separately |
| Hand-written YAML dates broke validation | The validator accepts quoted or unquoted dates (§9) |
| Section, source and rule vocabularies needed `main text`, `overrides.yaml` and `override` | Added to §5.3 |

## 18. Artifacts

| Path | What it is |
|---|---|
| `schemas/*.schema.json` | JSON Schemas (draft 2020-12) for every file type: work, candidate line, list entry, generated envelope, metrics line, run manifest, overrides and aliases, and the four funding lines (2026-09-26). `common.schema.json` holds shared definitions. |
| `uwpr_pubs.validate` (`uwpr-pubs validate`) | Checks a store against the schemas and the §14 invariants, plus cross-file references. Mutation-tested: deliberately broken stores in `tests/test_validate.py`, all caught for the right reason, and one or more per funding invariant F1–F7, each failing for that invariant alone. |
| `tests/fixtures/funding/` | A synthetic `funding/` over the sample store's works (2026-09-26): every key family, outcome and method of docs/09 §8.2–§8.3. |
| `samples/sample_works.yaml` | The sample definition: real papers and excerpts, plus synthetic scenarios marked SAMPLE |
| `samples/build_sample_store.py` | Builds `samples/store/` from live sources |
| `samples/store/`, `samples/overrides.yaml` | The sample store: 13 included works, 7 works not included, 4 official-list entries |

Commands (from the repository root, after `uv sync`; `requirements.txt` was replaced by
`pyproject.toml` on 2026-09-19, Phase 3 §14):

```
uv run python samples/build_sample_store.py        # rebuild the sample
uv run uwpr-pubs validate samples/store            # validate it
```

## 19. Exit criteria

- [x] Reviewed and agreed; frozen 2026-09-19.
- [x] JSON Schemas written for the work file, candidates line, list entry, generated envelope,
      metrics line, run manifest, overrides and aliases.
- [x] Sample store covering every rule, a preprint/article pair, a list-only work, a removed
      list entry, a merge and an include override, and a work that fails a rule change.
      Validates with no errors (one expected warning: no cache beside the sample).
