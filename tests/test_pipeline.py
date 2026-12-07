"""A whole run, offline: stages 0-3, 5, 7, 8, 9, 12 and 13 (docs/03 §5)."""

import datetime as dt
import json
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from uwpr_pubs import config as config_module
from uwpr_pubs import git as git_module
from uwpr_pubs import pipeline as pipeline_module
from uwpr_pubs.cache import Cache
from uwpr_pubs.config import load_config
from uwpr_pubs.context import RunContext
from uwpr_pubs.http import Budget, HttpClient, HttpError, Mode, RateLimiter, Response
from uwpr_pubs.pipeline import RunOptions, run_pipeline
from uwpr_pubs.schemas import schema_errors
from uwpr_pubs.sources.uwpr_site import UwprSite
from uwpr_pubs.stages import export as export_stage
from uwpr_pubs.stages.export import build_from_store, export_dir, resource_block
from uwpr_pubs.stages.export import read as read_export
from uwpr_pubs.store import io
from uwpr_pubs.validate import validate_export, validate_store

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT / "tests" / "fixtures"
TODAY = "2026-09-21"
INDEX = "https://proteomicsresource.washington.edu/publications/"

# Three publications, matching the committed page fixture; the first carries the award code.
LISTED_PMIDS = ["38665238", "37615442", "37305927"]
UNLISTED_PMID = "99999999"  # nominated by a channel, but on no list and with no award
PREPRINT_DOI = "10.1101/2023.04.01.535000"  # the preprint of work 1, under a different title


def openalex_work(index: int, *, award: bool = False, year: int = 2023) -> dict[str, Any]:
    work: dict[str, Any] = {
        "id": f"https://openalex.org/W{index}",
        "doi": f"https://doi.org/10.1234/example.{index}",
        "ids": {
            "openalex": f"https://openalex.org/W{index}",
            "doi": f"https://doi.org/10.1234/example.{index}",
            "pmid": "https://pubmed.ncbi.nlm.nih.gov/"
            + (LISTED_PMIDS[index - 1] if index <= len(LISTED_PMIDS) else UNLISTED_PMID),
        },
        "display_name": f"Example work {index}",
        "publication_date": f"{year}-05-0{index}",
        "publication_year": year,
        "type": "article",
        "primary_location": {"source": {"display_name": "J Example", "issn_l": "1234-5678"}},
        "authorships": [
            {
                "author": {"id": "https://openalex.org/A5011565192", "display_name": "Jimmy K. Eng"},
                "institutions": [
                    {
                        "display_name": "University of Washington",
                        "ror": "https://ror.org/00cvxb145",
                        "country_code": "US",
                    }
                ],
                "raw_affiliation_strings": ["University of Washington, Seattle"],
                "is_corresponding": False,
            }
        ],
        "topics": [],
        "open_access": {"oa_status": "gold"},
        "best_oa_location": {"landing_page_url": "https://example.org"},
        "is_retracted": False,
        "cited_by_count": 3 + index,
        "counts_by_year": [{"year": 2024, "cited_by_count": 3 + index}],
        "fwci": 1.5,
        "citation_normalized_percentile": {"value": 0.9},
    }
    if award:
        work["awards"] = [{"funder_award_id": "UWPR95794", "funder_display_name": "UW"}]
    return work


def preprint_work() -> dict[str, Any]:
    """The preprint of work 1. Its title differs, so only a stated relation can link them.

    Its DOI sorts before every `10.1234/…`, so it is minted first and its work ID is the lower
    one — which is the ID the merge must keep (docs/02 §4).
    """
    return {
        "id": "https://openalex.org/W5",
        "doi": f"https://doi.org/{PREPRINT_DOI}",
        "ids": {"openalex": "https://openalex.org/W5", "doi": f"https://doi.org/{PREPRINT_DOI}"},
        "display_name": "A preliminary account of the first example",
        "publication_date": "2023-04-01",
        "publication_year": 2023,
        "type": "preprint",
        "primary_location": {"source": {"display_name": "bioRxiv", "issn_l": None}},
        "authorships": [],
        "topics": [],
        "open_access": {"oa_status": "green"},
        "best_oa_location": {},
        "is_retracted": False,
        "cited_by_count": 0,
        "counts_by_year": [],
        "fwci": None,
        "citation_normalized_percentile": {},
        "awards": [{"funder_award_id": "UWPR95794", "funder_display_name": "UW"}],
    }


# Each listed paper has a PMC copy; the ID converter is what links them (Phase 1 §7).
PMCIDS = {LISTED_PMIDS[0]: "PMC1000001", LISTED_PMIDS[1]: "PMC1000002", LISTED_PMIDS[2]: "PMC1000003"}

# Synthetic JATS (P10), one per listed paper, each exercising a different text rule. Every one
# has a `<body>`: a record without one is what Phase 1 §6.5 means by "no readable text of our
# own", and R6 rather than these rules would then apply.
BODY = "<body><sec><title>Results</title><p>The experiment worked.</p></sec></body>"
JATS = {
    "PMC1000001": f"""<article>{BODY}<back><ack><p>This work was supported in part by the
      University of Washington Proteomics Resource (UWPR95794).</p></ack></back></article>""",
    "PMC1000002": f"""<article>{BODY}<back><ack><p>We also thank Michael Riffle for assistance
      with data analysis and visualization.</p></ack></back></article>""",
    "PMC1000003": f"""<article><front><article-meta><contrib-group><aff><label>1</label>
      University of Washington Proteomics Resource, Seattle, WA 98109, USA</aff></contrib-group>
      </article-meta></front>{BODY}</article>""",
}

STAFF_AUTHOR_IDS = ["A5011565192", "A5067746093", "A5134114528", "A5018903678", "A5101918119"]


def page(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def route(url: str, params: Mapping[str, str]) -> Response:  # noqa: PLR0911, PLR0912 - one branch per source
    """A stand-in for every source this milestone talks to."""
    body: Any
    if url.startswith(INDEX) and url.rstrip("/").endswith("publications"):
        body = '<a href="/publications/2023/">2023</a>'
        return Response(url, 200, body.encode(), {"content-type": "text/html"})
    if "publications/2023" in url:
        return Response(url, 200, page("uwpr_publications_2023.html").encode(), {"content-type": "text/html"})
    if "api.openalex.org/authors" in url:
        # The ORCID check (Phase 1 §5.1): every ID found is already in staff.yaml.
        authors = [{"id": f"https://openalex.org/{i}", "orcid": None} for i in STAFF_AUTHOR_IDS]
        return Response(url, 200, json.dumps({"results": authors, "meta": {}}).encode(), {})
    if "idconv" in url:
        wanted = params.get("ids", "").split(",")
        records = [{"pmid": p, "pmcid": PMCIDS[p]} for p in wanted if p in PMCIDS]
        return Response(url, 200, json.dumps({"records": records}).encode(), {})
    if "efetch.fcgi" in url:
        xml = JATS.get(f"PMC{params.get('id', '')}", "<article/>")
        return Response(url, 200, xml.encode(), {"content-type": "application/xml"})
    if "api.openalex.org/works" in url:
        expression = params.get("filter", "")
        if "awards.funder_award_id" in expression:
            results = [openalex_work(1, award=True), preprint_work()]
        elif expression.startswith("pmid:"):
            wanted = expression.removeprefix("pmid:").split("|")
            results = [openalex_work(i, award=(i == 1)) for i in (1, 2, 3) if LISTED_PMIDS[i - 1] in wanted]
        elif "fulltext.search:UWPR95794" in expression:
            # An R6 phrase, but work 1's own text is readable, so R6 must not fire for it (P13).
            results = [openalex_work(1, award=True)]
        elif '"Proteomics Resource" "University of Washington"' in expression:
            results = [openalex_work(4)]  # the 93% query: nominates only, never includes
        elif "fulltext.search" in expression:
            results = []
        elif expression.startswith("openalex_id:"):
            wanted = expression.removeprefix("openalex_id:").split("|")
            results = [openalex_work(i, award=(i == 1)) for i in (1, 2, 3, 4) if f"W{i}" in wanted]
            results += [preprint_work()] if "W5" in wanted else []
        else:
            results = []
        payload = {"results": results, "meta": {"next_cursor": None}}
        return Response(url, 200, json.dumps(payload).encode(), {})
    if url.endswith(f"/works/{PREPRINT_DOI}"):
        # Crossref states the relation outright, which is the signal version linking trusts most.
        relation = {"message": {"relation": {"is-preprint-of": [{"id": "10.1234/example.1"}]}}}
        return Response(url, 200, json.dumps(relation).encode(), {})
    if "api.crossref.org" in url:
        empty: dict[str, Any] = {"message": {"items": [], "next-cursor": None}}
        return Response(url, 200, json.dumps(empty).encode(), {})
    if "api.biorxiv.org" in url:
        unknown: dict[str, Any] = {"collection": []}
        return Response(url, 200, json.dumps(unknown).encode(), {})
    if "ebi.ac.uk" in url:
        nothing: dict[str, Any] = {"resultList": {"result": []}, "nextCursorMark": ""}
        return Response(url, 200, json.dumps(nothing).encode(), {})
    raise AssertionError(f"unexpected request: {url}")


@pytest.fixture
def client(tmp_path: Path) -> HttpClient:
    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        return route(url, params)

    return HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / "cache"),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline_module, "api_keys", lambda: (None, None))


def context_at(store: Path, day: str = TODAY) -> RunContext:
    started = dt.datetime.fromisoformat(f"{day}T09:00:00+00:00")
    return RunContext(today=started.date(), started=started, mode="live", store=store)


def do_run(
    client: HttpClient,
    store: Path,
    day: str = TODAY,
    overrides: Path | None = None,
    config_dir: Path | None = None,
    **kwargs: Any,
) -> Any:
    config = load_config(config_dir=config_dir, overrides_path=overrides)
    options = RunOptions(store=store, check_clean=False, **kwargs)
    return run_pipeline(config, client, context_at(store, day), options)


def test_a_run_builds_a_store_that_validates(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    result = do_run(client, store)

    assert result.status == "ok", result.errors
    assert result.written
    report = validate_store(store)
    assert report.errors == []
    assert report.counts["works"] == 3
    assert report.counts["candidates"] == 1  # nominated, but no rule fired
    assert report.counts["list entries"] == 3


def test_listed_works_carry_r1_and_the_award_carries_r2(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    do_run(client, store)
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    rules = {work["id"]: sorted(e["rule"] for e in work["evidence"]) for work in works}

    # One paper states the award code and names the resource, one thanks a staff member, and one
    # gives the resource as an author's address. The first carries a third R2 as well, from the
    # metadata of the preprint stage 6 merged into it.
    assert sorted(rules.values()) == [["R1", "R2", "R2", "R2", "R3"], ["R1", "R5"], ["R1", "R7"]]

    award_work = next(w for w in works if any(e["rule"] == "R2" for e in w["evidence"]))
    r2 = next(e for e in award_work["evidence"] if e["section"] == "metadata")
    assert r2["criterion"] == 2
    assert r2["rule"] == "R2"
    assert r2["excerpt"] == "UWPR95794"
    assert r2["detail"]["field"] == "awards[].funder_award_id"
    r1 = next(e for e in award_work["evidence"] if e["rule"] == "R1")
    assert r1["excerpt"] is None
    assert r1["detail"]["page"] == "2023"


def test_text_evidence_carries_its_excerpt_and_cache(client: HttpClient, tmp_path: Path) -> None:
    """Evidence read from the paper quotes the sentence and points at the cached copy."""
    store = tmp_path / "store"
    do_run(client, store)
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    evidence = [e for work in works for e in work["evidence"]]

    text_r2 = next(e for e in evidence if e["rule"] == "R2" and e["section"] == "acknowledgements")
    assert text_r2["detail"] == {"match": "text"}
    assert text_r2["source"]["name"] == "PMC"
    assert text_r2["source"]["cache"].startswith("sha256:")
    assert "UWPR95794" in text_r2["excerpt"]

    r7 = next(e for e in evidence if e["rule"] == "R7")
    assert r7["criterion"] == 3
    assert r7["detail"] == {"staff": "riffle"}
    assert r7["excerpt"].startswith("We also thank Michael Riffle")

    r5 = next(e for e in evidence if e["rule"] == "R5")
    assert r5["section"] == "affiliation"
    assert r5["excerpt"].startswith("University of Washington Proteomics Resource")


def test_r6_does_not_fire_on_a_paper_we_can_read(client: HttpClient, tmp_path: Path) -> None:
    """R6 stands in only for text we cannot read ourselves (Phase 1 §6.5, P13).

    The award-code phrase query returns the one listed paper whose text we have, so R6 must stay
    out of the store even though the phrase matched.
    """
    store = tmp_path / "store"
    do_run(client, store)
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    assert not [e for work in works for e in work["evidence"] if e["rule"] == "R6"]


def test_a_preprint_and_its_article_become_one_work(client: HttpClient, tmp_path: Path) -> None:
    """Stage 6: the two records a channel found separately are one work (Phase 1 §8).

    Their titles differ, so the only thing that can join them is Crossref's stated relation —
    which is what Phase 1 §4.3's duplicate preprints need.
    """
    store = tmp_path / "store"
    do_run(client, store)
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    merged = next(w for w in works if len(w["records"]) > 1)

    kinds = sorted(record["kind"] for record in merged["records"])
    assert kinds == ["article", "preprint"]
    assert merged["records"][0]["kind"] == "article"  # articles sort first (docs/02 §15)
    canonical = next(r for r in merged["records"] if r["id"] == merged["canonical"])
    assert canonical["kind"] == "article"  # the journal version represents the work

    preprint = next(r for r in merged["records"] if r["kind"] == "preprint")
    article = next(r for r in merged["records"] if r["kind"] == "article")
    assert preprint["version_link"] == {"to": article["id"], "method": "crossref_relation"}
    assert article["version_link"] is None


def test_a_source_answering_an_empty_body_degrades_the_run_instead_of_failing_it(tmp_path: Path) -> None:
    """The catch-up run of 2026-09-26, in miniature (§9, P4).

    bioRxiv's `details` answered HTTP 200 with an empty body to every request. Stage 6 asks it only
    when Crossref states no relation, and it was reached as a bare `JSONDecodeError`, which no
    stage catches: the run failed and wrote nothing, for a source it is built to go without.
    """

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        if url.endswith(f"/works/{PREPRINT_DOI}"):
            return Response(url, 200, b'{"message": {}}', {})  # no stated relation, so bioRxiv is asked
        if "api.biorxiv.org" in url:
            return Response(url, 200, b"", {"content-type": "application/json"})
        return route(url, params)

    client = HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / "cache"),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )
    store = tmp_path / "store"
    result = do_run(client, store)

    assert result.status == "degraded", result.report
    assert result.written
    assert "source:biorxiv: published check unavailable:" in result.report
    assert "HTTP 200 with an empty body" in result.report
    assert validate_store(store).errors == []


def test_a_revision_doi_that_states_nothing_is_asked_about_without_its_revision(tmp_path: Path) -> None:
    """W-000746, in miniature: a second copy of a listed paper's preprint (stage 6).

    ChemRxiv's `10.26434/chemrxiv.12148524.v1` states no relation in Crossref, and OpenAlex holds
    only that DOI, so nothing joined the preprint to its article. It was included on R6 as a work
    of its own, titled with a file name. The DOI without `.v1` names the article.
    """
    revision = f"{PREPRINT_DOI}.v1"

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        if url.endswith(f"/works/{revision}"):
            return Response(url, 200, b'{"message": {"relation": {}}}', {})
        response = route(url, params)
        if "api.openalex.org" in url:  # OpenAlex knows the preprint only by its revision's DOI
            body = response.body.replace(PREPRINT_DOI.encode(), revision.encode())
            return Response(url, response.status, body, response.headers)
        return response

    client = HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / "cache"),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )
    store = tmp_path / "store"
    result = do_run(client, store)

    assert result.status == "ok", result.report
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    assert len(works) == 3
    merged = next(w for w in works if len(w["records"]) > 1)
    preprint = next(r for r in merged["records"] if r["kind"] == "preprint")
    article = next(r for r in merged["records"] if r["kind"] == "article")
    assert preprint["ids"]["doi"] == revision
    assert preprint["version_link"] == {"to": article["id"], "method": "crossref_relation"}


def test_a_merge_retires_the_higher_work_id_and_repoints_everything(
    client: HttpClient, tmp_path: Path
) -> None:
    """The lower ID survives; the other becomes an alias, and the list entry follows it."""
    store = tmp_path / "store"
    result = do_run(client, store)
    aliases = io.read_json(store / "aliases.json")["aliases"]
    retired = {key.removeprefix("work:"): target for key, target in aliases.items() if "work:" in key}
    assert retired  # the article's work was merged into the preprint's, which was minted first

    for old, new in retired.items():
        assert not (store / "works" / f"{old}.json").exists()
        assert old > new
        work = io.read_json(store / "works" / f"{new}.json")
        assert old in work["aliases"]

    # Everything that named the retired work now names the survivor, or validation would fail.
    entries = io.read_jsonl(store / "official_list" / "entries.jsonl")
    assert not {entry["work"] for entry in entries} & set(retired)
    assert not set(aliases.values()) & set(retired)
    manifest = io.read_json(store / "runs" / f"{result.run_id}.json")
    assert manifest["changes"]["merged"] == [
        {"into": new, "retired": old} for old, new in sorted(retired.items())
    ]


def test_a_resolved_pmcid_is_kept_and_aliased(client: HttpClient, tmp_path: Path) -> None:
    """The ID converter's PMCID must survive the next run's OpenAlex refresh, which lacks it."""
    store = tmp_path / "store"
    do_run(client, store)
    do_run(client, store, day="2026-09-22")
    aliases = io.read_json(store / "aliases.json")["aliases"]
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    pmcids = {r["ids"]["pmcid"] for work in works for r in work["records"] if r["ids"].get("pmcid")}
    assert pmcids == set(PMCIDS.values())
    assert all(f"pmcid:{pmcid}" in aliases for pmcid in pmcids)


def test_openalex_pmc_urls_without_the_prefix_still_give_a_pmcid(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Since late October 2026 OpenAlex ends `ids.pmcid` in the bare number, not "PMC…".

    Kept as given, it failed the schema on every refreshed work, and the gate refused three weekly
    runs in a row (2026-10-31 to 2026-11-14). It must also key the same `pmcid:` alias as before.
    """

    def with_bare_pmc_url(index: int, **kwargs: Any) -> dict[str, Any]:
        work = original(index, **kwargs)
        pmid = work["ids"]["pmid"].rsplit("/", 1)[-1]
        if pmid in PMCIDS:
            number = PMCIDS[pmid].removeprefix("PMC")
            work["ids"]["pmcid"] = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{number}"
        return work

    original = openalex_work
    monkeypatch.setattr(sys.modules[__name__], "openalex_work", with_bare_pmc_url)
    store = tmp_path / "store"
    result = do_run(client, store)
    assert result.status == "ok", result.errors
    before = _weekly_data(store)

    later = do_run(client, store, day="2026-09-28")

    assert later.status == "ok", later.errors
    assert _weekly_data(store) == before
    aliases = io.read_json(store / "aliases.json")["aliases"]
    works = [io.read_json(p) for p in sorted((store / "works").glob("W-*.json"))]
    pmcids = {r["ids"]["pmcid"] for work in works for r in work["records"] if r["ids"].get("pmcid")}
    assert pmcids == set(PMCIDS.values())
    assert all(f"pmcid:{pmcid}" in aliases for pmcid in pmcids)


def test_two_works_openalex_merged_upstream_become_one(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenAlex folding one record into another leaves two stored works holding one OpenAlex ID.

    In 2026-11 it folded W4402684882 into W4402684852, held by W-000657 and W-000658, and the
    gate refused the run: an external ID must resolve to exactly one work (docs/02 §14). Here
    work 3's record comes back under work 4's OpenAlex ID, and the two are merged, lower ID
    surviving, with each record keeping its own DOI.
    """
    store = tmp_path / "store"
    assert do_run(client, store).status == "ok"
    aliases = io.read_json(store / "aliases.json")["aliases"]
    third, fourth = aliases["doi:10.1234/example.3"], aliases["doi:10.1234/example.4"]
    assert third < fourth

    def folded_into_w4(index: int, **kwargs: Any) -> dict[str, Any]:
        work = original(index, **kwargs)
        if index == 3:
            work["id"] = work["ids"]["openalex"] = "https://openalex.org/W4"
        return work

    original = openalex_work
    monkeypatch.setattr(sys.modules[__name__], "openalex_work", folded_into_w4)
    result = do_run(client, store, day="2026-09-28")

    assert result.status == "ok", result.errors
    aliases = io.read_json(store / "aliases.json")["aliases"]
    assert aliases[f"work:{fourth}"] == third
    assert aliases["openalex:W4"] == third
    assert not (store / "works" / f"{fourth}.json").exists()
    manifest = io.read_json(store / "runs" / f"{result.run_id}.json")
    assert {"into": third, "retired": fourth} in manifest["changes"]["merged"]
    work = io.read_json(store / "works" / f"{third}.json")
    dois = sorted(record["ids"]["doi"] for record in work["records"])
    assert dois == ["10.1234/example.3", "10.1234/example.4"]

    # Settled: a week later the merged work matches each record by its own DOI, and rewrites nothing.
    before = _weekly_data(store)
    assert do_run(client, store, day="2026-10-05").status == "ok"
    assert _weekly_data(store) == before


def test_every_list_entry_maps_to_an_included_work(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    do_run(client, store)
    entries = io.read_jsonl(store / "official_list" / "entries.jsonl")
    works = {p.stem for p in (store / "works").glob("W-*.json")}
    assert entries
    assert all(entry["work"] in works for entry in entries)


def test_metrics_and_the_run_record_are_written(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    result = do_run(client, store)
    metrics = io.read_jsonl(store / "metrics" / "latest.jsonl")
    assert len(metrics) == 4  # one per record: three articles and the merged preprint
    assert metrics[0]["source"] == "OpenAlex"
    assert (store / "metrics" / "2026-09.jsonl").exists()
    manifest = io.read_json(store / "runs" / f"{result.run_id}.json")
    assert manifest["status"] == "ok"
    assert manifest["rule_version"] == load_config().rule_version
    assert (store / "runs" / f"{result.run_id}.md").exists()


def test_a_second_run_the_same_day_changes_no_data(client: HttpClient, tmp_path: Path) -> None:
    """Idempotence (docs/03 §1): only the run record differs between two identical runs."""
    store = tmp_path / "store"
    do_run(client, store)
    before = {p: p.read_bytes() for p in sorted(store.rglob("*")) if p.is_file() and "runs" not in p.parts}
    do_run(client, store)
    after = {p: p.read_bytes() for p in sorted(store.rglob("*")) if p.is_file() and "runs" not in p.parts}
    assert before == after


def _weekly_data(store: Path) -> dict[Path, bytes]:
    """What a week's run on unchanged sources must leave alone (docs/02 §15)."""
    kept = [*(store / "works").glob("*.json"), store / "candidates.jsonl", store / "aliases.json"]
    return {path: path.read_bytes() for path in sorted(kept)}


def test_a_run_a_week_later_rewrites_no_work_file(client: HttpClient, tmp_path: Path) -> None:
    """Only the list entries, metrics and runs change a week later (docs/02 §15).

    Every run before 2026-09-26 was on the seed's own day, so nothing showed that each one
    rewrote all 339 work files and all 477 candidate lines with the day's date.
    """
    store = tmp_path / "store"
    do_run(client, store)
    before = _weekly_data(store)

    result = do_run(client, store, day="2026-09-28")

    assert result.status == "ok", result.errors
    assert _weekly_data(store) == before

    # The export changes every run anyway, so it says the dates the work files hold back: the list
    # entry's exact last day, and the day this run read each source. A rebuild from the store
    # must say the same, or CI's freshness check fails (docs/07 §3).
    document, lookup = read_export(export_dir(store))
    listed = [e for work in document["works"] for e in work["evidence"] if e["rule"] == "R1"]
    assert listed
    assert {(e["last_seen"], e["detail"]["last_seen"]) for e in listed} == {("2026-09-28", "2026-09-28")}
    assert document["method"]["sources_last_read"]["OpenAlex"] == "2026-09-28"
    config = load_config()
    assert build_from_store(store, resource_block(config), channels=config.channels) == (document, lookup)


def test_the_dates_move_once_they_are_28_days_old(client: HttpClient, tmp_path: Path) -> None:
    """P11's monthly refresh: the dates that say when we looked all move, together."""
    store = tmp_path / "store"
    do_run(client, store)
    later = "2026-10-19"  # 28 days after TODAY

    do_run(client, store, day=later)

    works = [io.read_json(path) for path in sorted((store / "works").glob("W-*.json"))]
    listed = [e for work in works for e in work["evidence"] if e["rule"] == "R1"]
    assert listed
    assert {(e["last_seen"], e["detail"]["last_seen"]) for e in listed} == {(later, later)}
    assert {d["last_seen"] for work in works for d in work["discovery"]} == {later}
    assert {r["sources"]["openalex"] for work in works for r in work["records"] if r["ids"]["openalex"]} == {
        later
    }
    assert {work["updated"] for work in works} == {later}
    assert {line["last_seen"] for line in io.read_jsonl(store / "candidates.jsonl")} == {later}


def test_a_candidate_is_not_read_again_every_week(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """§6.1: text is read when a record is new, due a recheck, or the rules changed.

    A candidate line keeps one text status for the line, and nothing put it back on the record, so
    every re-nominated candidate looked new and was fetched again on every run. Reading it again
    was also what kept its PMCID, which only the ID converter knows: once it stopped, 304 of 477
    candidates lost theirs, until their identifiers accumulated like an included work's.
    """
    monkeypatch.setitem(PMCIDS, UNLISTED_PMID, "PMC1000004")
    asked: list[str] = []

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        asked.append(url)
        return route(url, params)

    def fresh_client(cache: str) -> HttpClient:  # a cold cache, as on every CI runner
        return HttpClient(
            contact="mriffle@uw.edu",
            user_agent="uwpr-pubs/test",
            mode=Mode.LIVE,
            cache=Cache(tmp_path / cache),
            budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
            rate_limiter=RateLimiter({}),
            transport=transport,
            sleep=lambda _: None,
            now=lambda: f"{TODAY}T00:00:00Z",
        )

    store = tmp_path / "store"
    do_run(fresh_client("first"), store)
    candidates = io.read_jsonl(store / "candidates.jsonl")
    assert any((line["fulltext"] or {}).get("checked") for line in candidates)
    assert any(
        record["ids"].get("pmcid") == "PMC1000004" for line in candidates for record in line["records"]
    )
    asked.clear()

    do_run(fresh_client("second"), store, day="2026-09-28")

    assert not [url for url in asked if "efetch" in url or "fullTextXML" in url]
    assert io.read_jsonl(store / "candidates.jsonl") == candidates


# --- §6.1 item 4: what reads every record again ---------------------------------------------

Asked = list[tuple[str, dict[str, str]]]
EVERY_TEXT = ["1000001", "1000002", "1000003"]  # the listed papers' PMC copies; nothing else has one


def counting_client(tmp_path: Path, cache: str, asked: Asked) -> HttpClient:
    """A client on a cache of its own, cold as on every CI runner, that notes what it asks.

    On a warm cache a text read again is answered without a request, which would hide it.
    """

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        asked.append((url, dict(params)))
        return route(url, params)

    return HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / cache),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )


def texts_read(asked: Asked) -> list[str]:
    """The PMC records a run fetched the text of, and any Europe PMC full-text request."""
    return sorted(params.get("id", url) for url, params in asked if "efetch" in url or "fullTextXML" in url)


def channels_edited(tmp_path: Path) -> Path:
    """A config tree whose only change is to `channels.yaml`, which no rule reads."""
    directory = tmp_path / "config-channels"
    shutil.copytree(config_module.default_config_dir(), directory)
    channels = directory / "channels.yaml"
    text = channels.read_text(encoding="utf-8")
    assert "max_results: 3000" in text
    channels.write_text(text.replace("max_results: 3000", "max_results: 2500", 1), encoding="utf-8")
    return directory


def test_editing_channels_yaml_reads_no_text_again(tmp_path: Path) -> None:
    """§6.1: a rule-version change or an overrides change reads every record again; nothing else.

    Stage 4 compared the whole config fingerprint, which covers every `config/*.yaml`, so an edit
    to `channels.yaml` alone read every text again (docs/08 §8 item 9). On CI's warm cache that
    cost time; on a cold one, a request per record.
    """
    asked: Asked = []
    store = tmp_path / "store"
    do_run(counting_client(tmp_path, "first", asked), store)
    assert texts_read(asked) == EVERY_TEXT
    asked.clear()

    edited = channels_edited(tmp_path)
    result = do_run(counting_client(tmp_path, "second", asked), store, day="2026-09-28", config_dir=edited)

    assert result.status == "ok", result.errors
    assert load_config(edited).config_fingerprint != load_config().config_fingerprint
    assert texts_read(asked) == []


def test_an_exclude_override_change_reads_its_work_again(tmp_path: Path) -> None:
    """§6.1 item 4: adding an override reads its work again, and so does lifting it.

    Without the second, a work excluded by an override that is later removed would never be
    reconsidered. In between, the same overrides read nothing: the run records the ones it ran
    with, and the next compares against those. Every paper here is listed, so R1 keeps this one
    included whatever the override says (Phase 1 §6.0); what is tested is only what gets read.
    """
    asked: Asked = []
    store = tmp_path / "store"
    do_run(counting_client(tmp_path, "first", asked), store)
    target = io.read_json(store / "aliases.json")["aliases"]["pmcid:PMC1000002"]
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(
        f"- target: {target}\n  action: exclude\n  reason: 'Not UWPR work.'\n"
        "  by: mriffle\n  date: 2026-09-28\n",
        encoding="utf-8",
    )
    asked.clear()

    added = do_run(counting_client(tmp_path, "second", asked), store, day="2026-09-28", overrides=overrides)
    assert added.status == "ok", added.errors
    assert "1000002" in texts_read(asked)
    asked.clear()

    third = counting_client(tmp_path, "third", asked)
    unchanged = do_run(third, store, day="2026-10-05", overrides=overrides)
    assert unchanged.status == "ok", unchanged.errors
    assert texts_read(asked) == []

    lifted = do_run(
        counting_client(tmp_path, "fourth", asked), store, day="2026-10-12", overrides=tmp_path / "none.yaml"
    )
    assert lifted.status == "ok", lifted.errors
    assert "1000002" in texts_read(asked)


@pytest.mark.parametrize(
    ("edited", "expected"),
    [(False, []), (True, EVERY_TEXT)],
    ids=["config unchanged", "channels.yaml edited"],
)
def test_a_manifest_without_an_overrides_fingerprint_falls_back(
    tmp_path: Path, edited: bool, expected: list[str]
) -> None:
    """Manifests written before 2026-09-26 lack the field, and then the config fingerprint decides.

    So the first run after the change reads what the old code would have: nothing on an unchanged
    config, and every record after any edit, because an old manifest cannot say whether the
    overrides were among the edits. That run records the field, and the next compares it.
    """
    asked: Asked = []
    store = tmp_path / "store"
    first = do_run(counting_client(tmp_path, "first", asked), store)
    path = store / "runs" / f"{first.run_id}.json"
    manifest = io.read_json(path)
    assert manifest["overrides_fingerprint"] == load_config().overrides_fingerprint
    del manifest["overrides_fingerprint"]
    io.write_json(path, manifest)
    asked.clear()

    config_dir = channels_edited(tmp_path) if edited else None
    second = counting_client(tmp_path, "second", asked)
    result = do_run(second, store, day="2026-09-28", config_dir=config_dir)

    assert result.status == "ok", result.errors
    assert texts_read(asked) == expected
    recorded = io.read_json(store / "runs" / f"{result.run_id}.json")
    assert recorded["overrides_fingerprint"] == load_config(config_dir).overrides_fingerprint


def funding_edited(tmp_path: Path, *, bump: bool) -> Path:
    """A config tree whose `funding.yaml` has changed, with or without a new funding_version."""
    directory = tmp_path / ("config-funding-bumped" if bump else "config-funding")
    shutil.copytree(config_module.default_config_dir(), directory)
    funding = directory / "funding.yaml"
    text = funding.read_text(encoding="utf-8")
    assert "weekday_request_cap: 60" in text
    text = text.replace("weekday_request_cap: 60", "weekday_request_cap: 50", 1)
    if bump:
        version = load_config().funding_version
        text = text.replace(f'funding_version: "{version}"', 'funding_version: "2099-01-01.1"', 1)
    funding.write_text(text, encoding="utf-8")
    return directory


def test_a_funding_change_without_a_new_funding_version_stops_the_run(
    client: HttpClient, tmp_path: Path
) -> None:
    """docs/09 §8.4: stage 0 guards the funding fingerprint as it guards the rules'.

    Every run records the version and fingerprint it ran with; the next run fails when
    `funding.yaml` has changed under the same version, and runs when the version moved too.
    """
    store = tmp_path / "store"
    first = do_run(client, store)
    manifest = io.read_json(store / "runs" / f"{first.run_id}.json")
    config = load_config()
    assert manifest["funding"] == {
        "version": config.funding_version,
        "fingerprint": config.funding_fingerprint,
    }

    unbumped = do_run(client, store, day="2026-09-28", config_dir=funding_edited(tmp_path, bump=False))
    assert unbumped.status == "failed"
    assert "funding.yaml changed without a new funding_version" in unbumped.errors[0]
    assert not unbumped.written

    bumped_dir = funding_edited(tmp_path, bump=True)
    bumped = do_run(client, store, day="2026-09-28", config_dir=bumped_dir)
    assert bumped.status == "ok", bumped.errors
    recorded = io.read_json(store / "runs" / f"{bumped.run_id}.json")["funding"]
    assert recorded == {"version": "2099-01-01.1", "fingerprint": load_config(bumped_dir).funding_fingerprint}


def test_a_manifest_without_a_funding_block_skips_the_funding_guard(
    client: HttpClient, tmp_path: Path
) -> None:
    """Manifests written before 2026-09-26 say nothing about funding, so there is nothing to compare."""
    store = tmp_path / "store"
    first = do_run(client, store)
    path = store / "runs" / f"{first.run_id}.json"
    manifest = io.read_json(path)
    del manifest["funding"]
    io.write_json(path, manifest)

    result = do_run(client, store, day="2026-09-28", config_dir=funding_edited(tmp_path, bump=False))
    assert result.status == "ok", result.errors


def test_a_list_that_cannot_be_fetched_leaves_r1_as_it_was(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§9: R1 is rebuilt from the stored list, and its frozen dates must not read as a delisting.

    It takes two good runs to set this up: after the second, the entries say 2026-09-28 while R1,
    held back by the 28-day rule, still says 2026-09-21. Read as a delisting, the outage would move
    every R1 entry to the entries' last day.
    """
    store = tmp_path / "store"
    do_run(client, store)
    do_run(client, store, day="2026-09-28")

    def r1_entries() -> list[Any]:
        works = [io.read_json(path) for path in sorted((store / "works").glob("W-*.json"))]
        return [e for work in works for e in work["evidence"] if e["rule"] == "R1"]

    before = r1_entries()
    assert {e["last_seen"] for e in before} == {TODAY}
    assert {e["last_seen"] for e in io.read_jsonl(store / "official_list" / "entries.jsonl")} == {
        "2026-09-28"
    }

    def down(self: Any) -> Any:
        raise HttpError("pretend outage", status=503)

    monkeypatch.setattr(UwprSite, "entries", down)
    result = do_run(client, store, day="2026-10-05")

    assert result.status == "degraded"
    assert r1_entries() == before


NEAR_TITLE = "Example work 4a"  # the list's title for a paper first stored as "Example work 4"


def near_title_work() -> dict[str, Any]:
    """The paper the list entry really names, which OpenAlex shows only from the second run."""
    work = openalex_work(4, award=True)
    work["id"] = "https://openalex.org/W6"
    work["doi"] = "https://doi.org/10.1234/example.6"
    work["ids"] = {"openalex": work["id"], "doi": work["doi"]}
    work["display_name"] = NEAR_TITLE
    return work


def list_entry_without_a_pmid(tmp_path: Path, *, first_award: bool, later: list[bool]) -> HttpClient:
    """A list entry with no PMID, matched by title: first to a near title, then to its own paper.

    The list gains "Example work 4a", which has no PMID. Work 4 is "Example work 4", near enough
    to be taken for it. While `later` holds a true value OpenAlex also returns a paper with the
    entry's exact title, carrying the award code, as the live index did from 2026-11-28.
    """

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        response = route(url, params)
        if "publications/2023" in url:
            entry = (
                f"<li><b>{NEAR_TITLE}.</b> Eng JK. <i>J Example.</i> 2023. "
                '<a href="https://example.org/4a" target="_blank">Link</a> </li>\n</ul>\n</main>'
            )
            html = response.body.decode().replace("</ul>\n</main>", entry)
            return Response(url, response.status, html.encode(), response.headers)
        if "api.openalex.org/works" not in url:
            return response
        payload = json.loads(response.body)
        expression = params.get("filter", "")
        if first_award:
            for work in payload["results"]:
                if work["id"].endswith("/W4"):
                    work["awards"] = [{"funder_award_id": "UWPR95794", "funder_display_name": "UW"}]
        wanted = expression.removeprefix("openalex_id:").split("|")
        if later[0] and ("awards.funder_award_id" in expression or "W6" in wanted):
            payload["results"].append(near_title_work())
        return Response(url, response.status, json.dumps(payload).encode(), response.headers)

    return HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / "cache-near-title"),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )


def work_titled(store: Path, title: str) -> dict[str, Any] | None:
    for path in sorted((store / "works").glob("W-*.json")):
        work = io.read_json(path)
        if any(record["title"] == title for record in work["records"]):
            return cast(dict[str, Any], work)
    return None


def r1_keys(work: dict[str, Any]) -> list[str]:
    return [e["detail"]["list_key"] for e in work["evidence"] if e["rule"] == "R1"]


def test_a_list_entry_matched_to_another_work_takes_its_r1_with_it(tmp_path: Path) -> None:
    """The failure of 2026-11-28 and 2026-12-05: "has R1 evidence but no official-list entry".

    The entry moved to the paper with its exact title, and the work it had been matched to kept
    the R1 entry, because an entry not reproduced under the same rule version is kept (§6.3).
    The gate refused the store, so the weekly update wrote nothing until this was fixed. The first
    work has the award code as well, as W-000787 has, and so stays included on that.
    """
    store = tmp_path / "store"
    later = [False]
    client = list_entry_without_a_pmid(tmp_path, first_award=True, later=later)
    assert do_run(client, store).status == "ok"
    first = work_titled(store, "Example work 4")
    assert first is not None
    (key,) = r1_keys(first)
    assert work_titled(store, NEAR_TITLE) is None

    later[0] = True
    result = do_run(client, store, day="2026-09-28")

    assert result.status == "ok", result.errors
    assert validate_store(store).errors == []
    first = work_titled(store, "Example work 4")
    named = work_titled(store, NEAR_TITLE)
    assert first is not None and named is not None
    assert r1_keys(first) == []
    assert {e["rule"] for e in first["evidence"]} == {"R2"}
    assert r1_keys(named) == [key]
    (listed,) = [e for e in named["evidence"] if e["rule"] == "R1"]
    assert listed["first_seen"] == TODAY  # the entry's own first day, not the day it moved
    entries = {e["key"]: e["work"] for e in io.read_jsonl(store / "official_list" / "entries.jsonl")}
    assert entries[key] == named["id"]
    assert f"list entry {key} now names {named['id']}, not {first['id']}" in result.report

    # ...and it has settled: the next run moves nothing.
    assert do_run(client, store, day="2026-10-05").status == "ok"
    assert work_titled(store, "Example work 4") == first


def test_a_work_that_had_only_its_list_entry_leaves_when_the_entry_does(tmp_path: Path) -> None:
    """Listed by a near title and nothing else: once the entry names its own paper, no reason is left.

    It becomes a candidate with nothing held against it, and the run report lists it as removed, so
    a person can say with a merge override if the two are one paper after all.
    """
    store = tmp_path / "store"
    later = [False]
    client = list_entry_without_a_pmid(tmp_path, first_award=False, later=later)
    assert do_run(client, store).status == "ok"
    first = work_titled(store, "Example work 4")
    assert first is not None
    assert {e["rule"] for e in first["evidence"]} == {"R1"}

    later[0] = True
    result = do_run(client, store, day="2026-09-28")

    assert result.status == "ok", result.errors
    assert validate_store(store).errors == []
    assert work_titled(store, "Example work 4") is None
    (line,) = [c for c in io.read_jsonl(store / "candidates.jsonl") if c["id"] == first["id"]]
    assert line["reason"] == "no_rule_fired"
    assert "former_evidence" not in line
    manifest = io.read_json(sorted((store / "runs").glob("*.json"))[-1])
    assert {"work": first["id"], "reason": "no_rule_fired"} in manifest["changes"]["removed"]


def test_a_run_never_deletes_what_it_did_not_generate(client: HttpClient, tmp_path: Path) -> None:
    """The owned-paths policy of stage 13."""
    store = tmp_path / "store"
    do_run(client, store)
    snapshot = store / "official_list" / "pages" / "2026-09-01" / "current.html"
    io.write_text_atomic(snapshot, "<html>an earlier snapshot</html>")
    monthly = store / "metrics" / "2026-08.jsonl"
    io.write_jsonl(monthly, io.read_jsonl(store / "metrics" / "latest.jsonl"))
    first_work = sorted((store / "works").glob("W-*.json"))[0].stem
    generated = store / "works" / f"{first_work}.generated.json"
    io.write_json(
        generated,
        {
            "schema": 1,
            "work": first_work,
            "inputs": {"fingerprint": "sha256:" + "0" * 64, "parts": ["evidence"]},
            "generator": {"name": "test", "version": "0", "date": TODAY},
            "content": {},
        },
    )

    do_run(client, store, day="2026-09-22")

    assert snapshot.exists()
    assert monthly.exists()
    assert generated.exists()
    assert len(list((store / "runs").glob("*.json"))) == 2


def test_a_dirty_store_stops_the_run(client: HttpClient, tmp_path: Path) -> None:
    """A crashed run leaves files that must not be read back as committed (stage 0)."""
    store = tmp_path / "store"
    do_run(client, store)
    git = shutil.which("git") or "git"
    subprocess.run([git, "init", "-q"], cwd=tmp_path, check=True)  # noqa: S603
    subprocess.run([git, "add", "-A"], cwd=tmp_path, check=True)  # noqa: S603
    subprocess.run(  # noqa: S603
        [git, "-c", "user.email=t@e.st", "-c", "user.name=t", "commit", "-qm", "seed"],
        cwd=tmp_path,
        check=True,
    )
    (store / "works" / "W-000999.json").write_text("{}", encoding="utf-8")  # an orphan from a crash

    config = load_config()
    result = run_pipeline(config, client, context_at(store), RunOptions(store=store))
    assert result.status == "failed"
    assert "uncommitted changes" in result.report
    assert (store / "works" / "W-000999.json").exists()  # nothing was touched


def test_a_dirty_store_stops_the_run_when_it_is_named_by_a_relative_path(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--store store`, the default, and the only spelling CI and a local run ever use.

    The check runs git with the store as its working directory, so the relative pathspec
    `store` is read as `store/store` and matches nothing — and `git status` answers "nothing
    changed" rather than failing, so the guard passed silently on the one store that matters.
    Its sibling `test_the_store_commits_when_it_is_named_by_a_relative_path` covers stage 13,
    where `git add` on a pathspec matching nothing is an error and so was caught long ago.
    """
    _git_repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    do_run(client, Path("store"))
    (Path("store") / "works" / "W-000999.json").write_text("{}", encoding="utf-8")

    config = load_config()
    result = run_pipeline(config, client, context_at(Path("store")), RunOptions(store=Path("store")))

    assert result.status == "failed"
    assert "uncommitted changes" in result.report


def test_a_failing_gate_writes_nothing_but_still_reports(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§10.6: a run that fails at validation still produces a report, outside the store."""
    store = tmp_path / "store"
    do_run(client, store)
    before = {p: p.read_bytes() for p in sorted(store.rglob("*")) if p.is_file()}

    broken = validate_store(tmp_path / "does-not-exist")
    monkeypatch.setattr(pipeline_module, "validate_store", lambda *a, **k: broken)
    summary = tmp_path / "summary.md"
    result = do_run(client, store, day="2026-09-23", summary_out=summary)

    assert result.status == "failed"
    assert not result.written
    assert {p: p.read_bytes() for p in sorted(store.rglob("*")) if p.is_file()} == before
    assert "FAILED" in summary.read_text(encoding="utf-8")


def test_dry_run_writes_nothing(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    result = do_run(client, store, dry_run=True)
    assert result.status == "ok"
    assert not result.written
    assert not store.exists() or not any(store.rglob("W-*.json"))


def test_record_ids_are_permanent_across_runs(client: HttpClient, tmp_path: Path) -> None:
    """A record id, once minted, never changes — including for a work that is not included."""
    store = tmp_path / "store"
    do_run(client, store)
    first = io.read_jsonl(store / "candidates.jsonl")
    assert first and first[0]["records"]
    before = {line["id"]: [r["id"] for r in line["records"]] for line in first}

    do_run(client, store, day="2026-09-22")

    after = {
        line["id"]: [r["id"] for r in line["records"]] for line in io.read_jsonl(store / "candidates.jsonl")
    }
    assert after == before


def test_a_candidate_keeps_its_metrics_and_metadata_refresh(client: HttpClient, tmp_path: Path) -> None:
    """Every stored record is refreshed each run, not only what a channel named (§6.1)."""
    store = tmp_path / "store"
    do_run(client, store)
    first = io.read_jsonl(store / "metrics" / "latest.jsonl")
    do_run(client, store, day="2026-09-22")
    assert len(io.read_jsonl(store / "metrics" / "latest.jsonl")) == len(first)


def _git_repository(tmp_path: Path) -> str:
    git = shutil.which("git") or "git"
    subprocess.run([git, "init", "-q"], cwd=tmp_path, check=True)  # noqa: S603
    subprocess.run([git, "config", "user.email", "t@e.st"], cwd=tmp_path, check=True)  # noqa: S603
    subprocess.run([git, "config", "user.name", "t"], cwd=tmp_path, check=True)  # noqa: S603
    (tmp_path / "README").write_text("seed", encoding="utf-8")
    subprocess.run([git, "add", "-A"], cwd=tmp_path, check=True)  # noqa: S603
    subprocess.run([git, "commit", "-qm", "seed"], cwd=tmp_path, check=True)  # noqa: S603
    return git


def _log(git: str, cwd: Path) -> list[str]:
    done = subprocess.run(  # noqa: S603
        [git, "log", "--format=%s"], cwd=cwd, capture_output=True, text=True, check=True
    )
    return done.stdout.splitlines()


def test_a_successful_run_commits_its_data(client: HttpClient, tmp_path: Path) -> None:
    """The pipeline makes one bot commit per run; the update workflow pushes it (P3, C3)."""
    git = _git_repository(tmp_path)
    store = tmp_path / "store"
    result = do_run(client, store)

    assert result.commit
    assert _log(git, tmp_path)[0].startswith("Data update ")
    assert not git_module.status([store], store), "the store should be clean after committing"

    # The manifest and the report are committed with the data they describe.
    committed = subprocess.run(  # noqa: S603
        [git, "show", "--name-only", "--format=", "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert f"store/runs/{result.run_id}.json" in committed
    assert f"store/runs/{result.run_id}.md" in committed

    # `export/` is a committed build product beside the store (docs/02 §3), and docs/07 §3 counts
    # it among what a normal week changes. One commit carries both, so the workflow scans and
    # pushes a single hash, and `main` never advertises data the store no longer holds.
    assert "export/uwpr_publications.json" in committed
    assert "export/lookup_index.json" in committed
    assert not git_module.status([export_dir(store)], store), "the export should be clean too"


def test_an_uncommitted_export_stops_the_run(client: HttpClient, tmp_path: Path) -> None:
    """Stage 0 refuses on a dirty `store/` **or `export/`** (docs/03 §5 stage 0)."""
    git = _git_repository(tmp_path)
    store = tmp_path / "store"
    do_run(client, store)
    (export_dir(store) / "uwpr_publications.json").write_text("{}", encoding="utf-8")

    config = load_config()
    result = run_pipeline(config, client, context_at(store), RunOptions(store=store))

    assert result.status == "failed"
    assert "uncommitted changes" in result.report
    assert _log(git, tmp_path)[0].startswith("Data update ")  # nothing new was committed


def test_the_store_commits_when_it_is_named_by_a_relative_path(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--store store`, which is the default and what the weekly run uses.

    The commit runs with the store as its working directory, so a relative "store" pathspec
    would be read as `store/store` and match nothing. The first real seed run hit exactly this,
    and reported OK, because the failure lands after the report has been rendered.
    """
    git = _git_repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = do_run(client, Path("store"))

    assert result.status == "ok", result.report
    assert result.commit
    assert _log(git, tmp_path)[0].startswith("Data update ")
    assert not git_module.status([Path("store")], tmp_path)


def test_a_commit_that_fails_says_so_in_the_report(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report is rendered before the commit, so an alert from it must re-render (§10.6)."""
    _git_repository(tmp_path)
    store = tmp_path / "store"

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise subprocess.CalledProcessError(128, ["git", "commit"], stderr="nothing to commit")

    monkeypatch.setattr(git_module, "commit", refuse)
    result = do_run(client, store)

    assert result.status == "alert"
    assert "could not be committed" in result.report
    assert "could not be committed" in (store / "runs" / f"{result.run_id}.md").read_text()


def test_a_second_run_that_changes_nothing_makes_no_second_data_commit(
    client: HttpClient, tmp_path: Path
) -> None:
    """Only `runs/` differs, so there is something to commit — but it must be one commit, not two."""
    git = _git_repository(tmp_path)
    store = tmp_path / "store"
    do_run(client, store)
    do_run(client, store, day="2026-09-22")
    assert len([line for line in _log(git, tmp_path) if line.startswith("Data update")]) == 2


def test_no_commit_writes_the_store_and_leaves_git_alone(client: HttpClient, tmp_path: Path) -> None:
    git = _git_repository(tmp_path)
    store = tmp_path / "store"
    result = do_run(client, store, no_commit=True)
    assert result.written
    assert result.commit is None
    assert _log(git, tmp_path) == ["seed"]


def test_naming_channels_implies_no_commit(client: HttpClient, tmp_path: Path) -> None:
    """§8: a partial run must not commit, advance any last_seen or remove anything."""
    git = _git_repository(tmp_path)
    store = tmp_path / "store"
    result = do_run(client, store, channels=("B1",))
    assert result.written
    assert result.commit is None
    assert _log(git, tmp_path) == ["seed"]


def test_a_source_failing_three_runs_running_raises_an_alert(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§9: one failure degrades, three in a row need a person. Nothing is ever removed."""
    store = tmp_path / "store"
    do_run(client, store)
    before = len(list((store / "works").glob("W-*.json")))

    def failing(self: Any) -> None:
        self.recorder.degrade("source:openalex", "pretend outage")

    monkeypatch.setattr(pipeline_module.Pipeline, "check_staff_orcids", failing)
    first = do_run(client, store, day="2026-09-22")
    second = do_run(client, store, day="2026-09-23")
    third = do_run(client, store, day="2026-09-24")

    assert [first.status, second.status, third.status] == ["degraded", "degraded", "alert"]
    assert "has now failed in 3 runs in a row" in third.report
    assert len(list((store / "works").glob("W-*.json"))) == before


def test_an_override_merges_two_works_that_nothing_else_can_join(client: HttpClient, tmp_path: Path) -> None:
    """docs/02 §9's worked example: titles too different to link automatically."""
    store = tmp_path / "store"
    do_run(client, store)
    works = sorted(p.stem for p in (store / "works").glob("W-*.json"))
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(
        f"- target: [{works[1]}, {works[2]}]\n"
        "  action: merge\n"
        '  reason: "Preprint and article; titles differ too much to link automatically."\n'
        "  by: mriffle\n"
        "  date: 2026-09-22\n",
        encoding="utf-8",
    )

    result = do_run(client, store, day="2026-09-22", overrides=overrides)

    assert result.status == "ok", result.errors
    assert not (store / "works" / f"{works[2]}.json").exists()
    survivor = io.read_json(store / "works" / f"{works[1]}.json")
    assert works[2] in survivor["aliases"]
    assert io.read_json(store / "aliases.json")["aliases"][f"work:{works[2]}"] == works[1]
    assert validate_store(store, overrides).errors == []


def test_duplicate_openalex_records_for_one_doi_are_chosen_the_same_way(tmp_path: Path) -> None:
    """OpenAlex holds two work records for some DOIs, and returns them in no fixed order.

    One live DOI resolved to a `dissertation` on one run and an `article` on the next, which
    changed both `aliases.json` and the candidate's reason. The choice is now the lowest id,
    whatever order they arrive in.
    """
    high = {"id": "https://openalex.org/W4375844275", "doi": "https://doi.org/10.1/x", "type": "dissertation"}
    low = {"id": "https://openalex.org/W2782300612", "doi": "https://doi.org/10.1/x", "type": "article"}

    assert pipeline_module._preferred([high, low]) is low
    assert pipeline_module._preferred([low, high]) is low
    assert pipeline_module._preferred([]) is None


def test_one_record_fetched_twice_is_not_reported_as_a_duplicate(client: HttpClient, tmp_path: Path) -> None:
    """A paper nominated once by DOI and once by PMID alone comes back from both batches.

    That is the same OpenAlex record twice, and each of its identifiers was noted as having
    "2 records (W1, W1)" — 222 such notes on the 2026-09-26 run, and not one a real duplicate.
    """
    store = tmp_path / "store"
    run = pipeline_module.Pipeline(
        load_config(), client, context_at(store), RunOptions(store=store, check_clean=False)
    )
    same = {"id": "https://openalex.org/W2782300612", "doi": "https://doi.org/10.1/x", "ids": {"pmid": "1"}}
    other = {"id": "https://openalex.org/W4375844275", "doi": "https://doi.org/10.1/x"}

    payloads: dict[str, Mapping[str, Any]] = {}
    run._choose_payloads([same, dict(same)], payloads)
    assert run.recorder.notes == []
    assert set(payloads) == {"doi:10.1/x", "pmid:1", "openalex:W2782300612"}

    payloads = {}
    run._choose_payloads([other, same, dict(same)], payloads)
    assert run.recorder.notes == [
        "OpenAlex has 2 records for doi:10.1/x (W2782300612, W4375844275); taking the lowest id"
    ]
    assert payloads["doi:10.1/x"]["id"] == same["id"]


def test_a_run_writes_the_export_beside_its_store(client: HttpClient, tmp_path: Path) -> None:
    """Stage 11 runs in the pipeline, and stage 13 publishes it outside the store (docs/02 §3)."""
    store = tmp_path / "store"
    result = do_run(client, store)
    assert result.status == "ok", result.errors

    exported = export_dir(store)
    assert exported == tmp_path / "export"
    assert not (store / "export").exists(), "the export must not land inside the store"

    document, lookup = read_export(exported)
    assert schema_errors("export", document) == []
    assert schema_errors("lookup-index", lookup) == []
    assert document["summary"]["publications"] == len(document["works"]) == 3
    assert validate_export(document, lookup, run_year=int(TODAY[:4])).errors == []


def test_a_dry_run_writes_no_export(client: HttpClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    do_run(client, store, dry_run=True)
    assert not export_dir(store).exists()


def test_an_export_over_the_data_budget_alerts_and_is_still_written(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """docs/09 §9.5: stage 11 alerts on size and never fails on it. The weekly export is seen by
    no CI run, so this alert is the only place its growth past the budget can show."""
    monkeypatch.setattr(export_stage, "DATA_BUDGET_BYTES", 1024)
    store = tmp_path / "store"
    result = do_run(client, store)

    assert result.status == "alert"
    assert result.written
    assert "over the 1 KiB data budget" in result.report
    document, lookup = read_export(export_dir(store))
    assert validate_export(document, lookup, run_year=int(TODAY[:4])).errors == []


def test_an_export_exactly_at_the_data_budget_is_within_it(
    client: HttpClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The budget is a ceiling, as in `check-data-budget.mjs`: over it alerts, at it does not."""
    store = tmp_path / "store"
    assert do_run(client, store).status == "ok"
    document, _ = read_export(export_dir(store))
    monkeypatch.setattr(export_stage, "DATA_BUDGET_BYTES", export_stage.data_size(document))
    assert do_run(client, store).status == "ok"


# --- funding (docs/09): grant overrides and store/funding/ ------------------------------------


def award_on_the_unlisted_work(tmp_path: Path) -> HttpClient:
    """The unlisted paper states the award code too, so R2 alone includes it.

    Every other paper here is listed, and R1 beats an exclude override (Phase 1 §6.0); this is the
    one work an exclude override can actually take out.
    """

    def transport(
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
        timeout: float,
        *,
        method: str = "GET",
        body: bytes | None = None,
    ) -> Response:
        response = route(url, params)
        if "api.openalex.org/works" not in url:
            return response
        payload = json.loads(response.body)
        for work in payload["results"]:
            if work["id"].endswith("/W4"):
                work["awards"] = [{"funder_award_id": "UWPR95794", "funder_display_name": "UW"}]
        return Response(url, response.status, json.dumps(payload).encode(), response.headers)

    return HttpClient(
        contact="mriffle@uw.edu",
        user_agent="uwpr-pubs/test",
        mode=Mode.LIVE,
        cache=Cache(tmp_path / "cache-award"),
        budget=Budget(max_run_usd=0.5, min_remaining_usd=0.1),
        rate_limiter=RateLimiter({}),
        transport=transport,
        sleep=lambda _: None,
        now=lambda: f"{TODAY}T00:00:00Z",
    )


def override_yaml(target: str, action: str, extra: str = "") -> str:
    return (
        f"- target: {target}\n  action: {action}\n{extra}"
        "  reason: 'Checked by hand.'\n  by: mriffle\n  date: 2026-09-28\n"
    )


def stored_data(store: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(store): path.read_bytes()
        for path in sorted(store.rglob("*"))
        if path.is_file() and "runs" not in path.parts
    }


def test_a_grant_override_changes_nothing_about_inclusion(tmp_path: Path) -> None:
    """Status reads only include and exclude overrides (docs/09 §6.6, decided for B4).

    Stage 7 mapped every override with a single target to its action, so whichever came last in
    the file stood for the work: a grant override written after an exclude override put the work
    back. Two copies of one store, run the same day with and without grant overrides, must come
    out byte for byte the same — for an excluded work and for an included one.
    """
    client = award_on_the_unlisted_work(tmp_path)
    plain = tmp_path / "plain" / "store"
    do_run(client, plain)
    aliases = io.read_json(plain / "aliases.json")["aliases"]
    unlisted, listed = aliases[f"pmid:{UNLISTED_PMID}"], aliases[f"pmid:{LISTED_PMIDS[1]}"]
    assert (plain / "works" / f"{unlisted}.json").exists()  # included by R2 alone
    granted = tmp_path / "granted" / "store"
    shutil.copytree(plain, granted)

    exclude = override_yaml(unlisted, "exclude")
    (tmp_path / "exclude.yaml").write_text(exclude, encoding="utf-8")
    (tmp_path / "grants.yaml").write_text(
        exclude
        + override_yaml(unlisted, "grant", "  raw: R01 GM086688\n  grant: NIH:R01GM086688\n")
        + override_yaml(listed, "grant", "  raw: PGT121\n  grant: null\n"),
        encoding="utf-8",
    )
    without = do_run(client, plain, day="2026-09-28", overrides=tmp_path / "exclude.yaml")
    with_grants = do_run(client, granted, day="2026-09-28", overrides=tmp_path / "grants.yaml")

    assert without.status == with_grants.status == "ok", (without.errors, with_grants.errors)
    assert stored_data(granted) == stored_data(plain)
    candidates = {line["id"]: line for line in io.read_jsonl(granted / "candidates.jsonl")}
    assert candidates[unlisted]["reason"] == "override_exclude"
    assert (granted / "works" / f"{listed}.json").exists()


def funding_for(works: list[str]) -> dict[str, list[Any]]:
    """A small, valid `store/funding/` over these works: each lists one NIH grant."""
    key = "NIH:R01GM086688"
    listed = {
        "raw": "R01 GM086688",
        "funders": ["NIGMS NIH HHS"],
        "sources": ["pubmed"],
        "first_seen": TODAY,
        "last_seen": TODAY,
        "outcome": "grant",
        "grants": [key],
        "method": "exact",
        "note": None,
    }
    citations: list[Any] = [
        {
            "schema": 1,
            "work": work,
            "funding_version": "2026-09-21.1",
            "strings": [listed],
            "nih_links": [{"core": "R01GM086688", "grant": key, "first_seen": TODAY, "last_seen": TODAY}],
            "jats_checked": {},
            "grants": [key],
        }
        for work in works
    ]
    years = {"2009": 290000, "2010": 295000}
    grant: Any = {
        "schema": 1,
        "key": key,
        "agency": "NIGMS",
        "family": "reporter",
        "number": "R01GM086688",
        "activity": "R01",
        "category": "research",
        "status": "resolved",
        "scope": "project",
        "scope_reason": None,
        "title": "SAMPLE: RESEARCH PROJECT",
        "pis": [],
        "organization": None,
        "start": "2009-04-01",
        "end": "2019-03-31",
        "facts": {
            "reporter": {
                "fiscal_years": years,
                "application_types": ["1", "5"],
                "first_support_year": 1,
                "latest_appl_id": 8000001,
            }
        },
        "amount": {
            "usd": 585000,
            "original": "585000",
            "currency": "USD",
            "rate": "1",
            "rate_year": None,
            "basis": "reporter_fiscal_years",
            "source": "NIH RePORTER",
        },
        "flags": [],
        "openalex_awards": [],
        "first_seen": TODAY,
        "checked": TODAY,
    }
    agencies: list[Any] = [
        {
            "schema": 1,
            "code": code,
            "name": name,
            "short_name": code,
            "parent": parent,
            "group": "us_federal",
            "country": "US",
            "origin": origin,
        }
        for code, name, parent, origin in [
            ("NIH", "National Institutes of Health", None, "config"),
            ("NIGMS", "National Institute of General Medical Sciences", "NIH", "reporter"),
        ]
    ]
    lookup: Any = {
        "schema": 1,
        "source": "reporter",
        "query": "near_miss:P01:HL:000996",
        "found": [],
        "checked": TODAY,
        "recheck_after": "2026-12-20",
    }
    return {
        "citations.jsonl": io.sort_funding_citations(citations),
        "grants.jsonl": io.sort_grants([grant]),
        "lookups.jsonl": io.sort_funding_lookups([lookup]),
        "agencies.jsonl": io.sort_agencies(agencies),
    }


def test_a_run_leaves_store_funding_as_it_was(client: HttpClient, tmp_path: Path) -> None:
    """Until the funding stage exists, a run carries `funding/` through untouched (docs/09 §8.1).

    Stage 0 and the gate validate it (invariants F1-F7) and stage 13 copies it; neither may change a
    byte — the same day, or a week later, when the store's own dates move.
    """
    store = tmp_path / "store"
    do_run(client, store)
    works = sorted(path.stem for path in (store / "works").glob("W-*.json"))
    for name, lines in funding_for(works).items():
        io.write_jsonl(store / "funding" / name, lines)
    before = {path.name: path.read_bytes() for path in sorted((store / "funding").iterdir())}
    assert validate_store(store).counts["grants"] == 1

    for day in (TODAY, "2026-09-28"):
        result = do_run(client, store, day=day)
        assert result.status == "ok", result.errors
        assert {path.name: path.read_bytes() for path in sorted((store / "funding").iterdir())} == before
    manifest = io.read_json(store / "runs" / f"{result.run_id}.json")
    assert manifest["status"] == "ok"
