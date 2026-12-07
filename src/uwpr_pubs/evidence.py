"""Evidence identity and merging across runs (docs/03-retrieval-pipeline.md §6.3).

Pure: dictionaries in, dictionaries out. Evidence is keyed by **record**, because stage 6 can
merge two works after stage 5 has produced their evidence; only override evidence belongs to a
work. The three things this module gets right, which nothing else can:

- an entry reproduced this run keeps its `first_seen` and, under P11, usually its `last_seen` too;
- an entry that is simply not reproduced is kept, because a source going quiet is not evidence of
  absence — it is superseded only when a new rule version failed to re-derive it;
- an entry on a record whose text could not be read is left exactly as it was (§6.2), even across
  a rule-version change, so an outage cannot drop a work;
- an R1 entry follows its list entry. When the list entry is matched to another work, the stored
  R1 entry leaves the work it was on: that is the list speaking, not a source going quiet.
"""

import hashlib
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, cast

from uwpr_pubs.store.models import (
    Date,
    Evidence,
    EvidenceOverride,
    Override,
    RecordId,
    RuleVersion,
    StaffKey,
)

EXCERPT_LIMIT = 300  # docs/02 §5.3 says "at most about 300 characters"; the schema allows 400
ELLIPSIS = "…"

# R1 is the one rule whose dates are not the run's: they are the official-list entry's own. While
# the entry is listed its `last_seen` follows the 28-day rule like every other date in a work
# file, and once it has gone the evidence takes the entry's exact last day (docs/02 §7), so
# "listed from X to Y" is true to the day where it matters (changed 2026-09-26).
DATES_FROM_SOURCE = frozenset({"R1"})

# Dates inside `detail` that record when the run looked rather than what it found. They are not
# content, and they move only when `last_seen` does, or every weekly run would rewrite every file
# that carries them (docs/02 §15).
LOOKED_ON = {"R1": ("last_seen",), "R6": ("query_date",)}


def normalise_excerpt(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def truncate_excerpt(text: str, limit: int = EXCERPT_LIMIT) -> str:
    """Keep quotations within the spec's limit, marking where they were cut."""
    cleaned = normalise_excerpt(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + ELLIPSIS


def _digest(text: str) -> str:
    return hashlib.sha256(normalise_excerpt(text).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, order=True)
class EvidenceKey:
    """What makes two evidence entries the same reason (§6.3)."""

    rule: str
    record: str  # empty for R1 and override evidence, which are not record-specific
    discriminator: str


def evidence_key(entry: Mapping[str, Any]) -> EvidenceKey:
    rule = str(entry["rule"])
    record = str(entry.get("record") or "")
    detail = cast(Mapping[str, Any], entry.get("detail") or {})
    if rule == "R1":
        return EvidenceKey(rule, "", str(detail.get("list_key", "")))
    if rule == "override":
        return EvidenceKey(rule, "", _digest(str(entry.get("label", ""))))
    if rule == "R2" and entry.get("section") == "metadata":
        source = str((entry.get("source") or {}).get("name", ""))
        return EvidenceKey(rule, record, f"{source}:{detail.get('field', '')}")
    if rule == "R3d":
        return EvidenceKey(rule, record, str(detail.get("dataset", "")))
    if rule == "R6":
        return EvidenceKey(rule, record, str(detail.get("phrase", "")))
    # R2 in text, R3, R4, R5 (from JATS or from an OpenAlex affiliation string), R7
    return EvidenceKey(rule, record, f"{entry.get('section', '')}:{_digest(str(entry.get('excerpt') or ''))}")


def criterion_for(rule: str, *, phrase: str | None = None, names_staff: bool = False) -> int | None:
    """The inclusion criterion an entry supports (docs/02 §5.3).

    R3 is criterion 3 when the matched sentence names a staff member and 4 otherwise; R6 is 2 only
    when the phrase is the award code itself.
    """
    fixed: dict[str, int | None] = {"R1": 1, "R2": 2, "R3d": 4, "R4": 4, "R5": 3, "R7": 3, "override": None}
    if rule in fixed:
        return fixed[rule]
    if rule == "R3":
        return 3 if names_staff else 4
    if rule == "R6":
        return 2 if phrase and "UWPR95794" in phrase.replace(" ", "") else 4
    raise ValueError(f"unknown rule {rule!r}")


def override_evidence(override: Override, today: Date) -> EvidenceOverride:
    """An `include` override, as evidence (docs/02 §9).

    The reason becomes the label, so it is shown like any other reason; `by` and `date` become
    the detail, because docs/05 §6 has the app show the reason "attributed to the person who
    decided it and dated". An override is the one place a human judgement enters an otherwise
    automatic pipeline, so it is the last place that should be less traceable than a parsed
    sentence.
    """
    return cast(
        EvidenceOverride,
        {
            "rule": "override",
            "criterion": criterion_for("override"),
            "label": str(override["reason"]),
            "record": None,  # it belongs to the work, not to any one version (docs/02 §5.3)
            "source": {"name": "overrides.yaml", "url": None, "retrieved": today, "cache": None},
            "section": "override",
            "excerpt": None,
            "detail": {"by": str(override["by"]), "date": str(override["date"])},
            "rule_version": "",  # the merge stamps the run's version
            "first_seen": today,
            "last_seen": today,
        },
    )


def staff_named(detail: Mapping[str, Any]) -> StaffKey | None:
    staff = detail.get("staff")
    return cast(StaffKey, staff) if staff else None


def advance_last_seen(stored: Date, today: Date, refresh_days: int) -> Date:
    """P11: move `last_seen` only once it is stale, so weekly runs don't rewrite every work."""
    if stored >= today:
        return stored
    if (date.fromisoformat(today) - date.fromisoformat(stored)).days >= refresh_days:
        return today
    return stored


def _content(entry: Mapping[str, Any]) -> tuple[Any, ...]:
    """The parts that make one entry materially different from another."""
    looked_on = LOOKED_ON.get(entry["rule"], ())
    detail = {name: value for name, value in (entry.get("detail") or {}).items() if name not in looked_on}
    return (
        entry.get("label"),
        entry.get("excerpt"),
        entry.get("section"),
        entry.get("criterion"),
        tuple(sorted(detail.items())),
    )


def _reproduced_last_seen(stored: Evidence, fresh: Evidence, today: Date, refresh_days: int) -> Date:
    """P11 for every rule; R1 also takes the entry's own last day once it has left the list."""
    if stored["rule"] in DATES_FROM_SOURCE and fresh["last_seen"] < today:
        return fresh["last_seen"]
    return advance_last_seen(stored["last_seen"], today, refresh_days)


def _looked_on(merged: dict[str, Any], fresh: Evidence, *, refreshed: bool, last_seen: Date) -> None:
    """Move the dates that say when we looked, and only with `last_seen` (docs/02 §15).

    A refresh takes this run's detail dates, and its `retrieved` date when it looked at the same
    source; otherwise the stored ones stand. One reason can arrive from two sources — an R5
    affiliation is in the PMC text and in OpenAlex's strings — and the refresh must not trade the
    source it was found in for the one that happened to repeat it. R1's detail carries the same
    dates as the entry itself, so its `last_seen` is kept in step either way.
    """
    source, looked = merged["source"], fresh["source"]
    if refreshed and (source["name"], source["url"]) == (looked["name"], looked["url"]):
        merged["source"] = {**source, "retrieved": looked["retrieved"]}
    looked_on = LOOKED_ON.get(fresh["rule"], ())
    if not looked_on:
        return
    detail = dict(merged.get("detail") or {})
    for name in looked_on:
        if fresh["rule"] in DATES_FROM_SOURCE:
            detail[name] = last_seen
        elif refreshed:
            detail[name] = (fresh.get("detail") or {}).get(name)
    merged["detail"] = detail


@dataclass(frozen=True)
class MergeContext:
    """What this run knows: its rules, its date, and where it could not look (§6.2, §9)."""

    rule_version: RuleVersion
    today: Date
    refresh_days: int
    unevaluated_records: frozenset[RecordId] = frozenset()
    degraded_rules: frozenset[str] = frozenset()


@dataclass(frozen=True)
class MergeOutcome:
    evidence: list[Evidence]
    added: list[EvidenceKey] = field(default_factory=list)
    reproduced: list[EvidenceKey] = field(default_factory=list)
    unconfirmed: list[EvidenceKey] = field(default_factory=list)  # not seen this run, still kept
    superseded: list[EvidenceKey] = field(default_factory=list)
    untouched: list[EvidenceKey] = field(default_factory=list)  # source down; left exactly as it was


def without_moved_list_evidence(
    stored: Iterable[Evidence], work: str, list_owner: Mapping[str, str]
) -> tuple[list[Evidence], list[str]]:
    """Drop the stored R1 entries whose list entry now names another work; say which went.

    R1's identity is its list entry (§6.3), and an entry names one work. Stage 3b matches every
    entry again on each run, so a paper stored for the first time can take an entry from the work
    that had only resembled it. The entry's R1 evidence is derived on its new work with the
    entry's own dates, so nothing is lost by dropping it here; kept, it is evidence with no list
    entry behind it, which the validator refuses (docs/02 §14, invariant 4). It is not
    `superseded`: no rule changed. An entry `list_owner` does not know is left alone.
    """
    kept: list[Evidence] = []
    moved: list[str] = []
    for entry in stored:
        key = str((entry.get("detail") or {}).get("list_key", ""))
        if entry["rule"] == "R1" and list_owner.get(key, work) != work:
            moved.append(key)
        else:
            kept.append(entry)
    return kept, sorted(moved)


def merge_evidence(
    stored: Iterable[Evidence], derived: Iterable[Evidence], context: MergeContext
) -> MergeOutcome:
    """Fold this run's evidence into what the store already held.

    Entries on a record whose text could not be fetched, or produced by a rule whose source
    failed, are left untouched, and their `last_seen` does not advance (§6.2, §9).
    """
    rule_version = context.rule_version
    today = context.today
    refresh_days = context.refresh_days
    unevaluated_records = context.unevaluated_records
    degraded_rules = context.degraded_rules
    derived_by_key = {evidence_key(entry): entry for entry in derived}
    result: list[Evidence] = []
    outcome_added: list[EvidenceKey] = []
    outcome_reproduced: list[EvidenceKey] = []
    outcome_unconfirmed: list[EvidenceKey] = []
    outcome_superseded: list[EvidenceKey] = []
    outcome_untouched: list[EvidenceKey] = []
    seen: set[EvidenceKey] = set()

    for entry in stored:
        key = evidence_key(entry)
        seen.add(key)
        fresh = derived_by_key.get(key)
        blocked = (entry.get("record") in unevaluated_records) or (entry["rule"] in degraded_rules)

        # A degraded rule's entries are left alone even when something re-derived them: R1 is
        # rebuilt from the stored list when the list cannot be fetched, and its entries' frozen
        # dates would otherwise read as every paper leaving the list (§9).
        if fresh is not None and entry["rule"] not in degraded_rules:
            changed = _content(fresh) != _content(entry)
            merged = dict(fresh) if changed else dict(entry)
            last_seen = _reproduced_last_seen(entry, fresh, today, refresh_days)
            refreshed = not changed and last_seen == today and entry["last_seen"] != today
            _looked_on(merged, fresh, refreshed=refreshed, last_seen=last_seen)
            merged["first_seen"] = (
                fresh["first_seen"] if entry["rule"] in DATES_FROM_SOURCE else entry["first_seen"]
            )
            merged["last_seen"] = last_seen
            merged["rule_version"] = rule_version
            merged.pop("superseded", None)
            result.append(cast(Evidence, merged))
            outcome_reproduced.append(key)
        elif blocked:
            result.append(entry)
            outcome_untouched.append(key)
        elif entry["rule_version"] == rule_version or "superseded" in entry:
            # The same rules still apply, so silence from a source does not remove anything.
            result.append(entry)
            outcome_unconfirmed.append(key)
        else:
            # Re-derived under a new rule version and no longer produced (docs/02 §13).
            superseded = dict(entry)
            superseded["superseded"] = {"by_rule_version": rule_version, "date": today}
            result.append(cast(Evidence, superseded))
            outcome_superseded.append(key)

    for key, entry in derived_by_key.items():
        if key in seen:
            continue
        new_entry = dict(entry)
        if entry["rule"] not in DATES_FROM_SOURCE:
            new_entry["first_seen"] = today
            new_entry["last_seen"] = today
        new_entry["rule_version"] = rule_version
        result.append(cast(Evidence, new_entry))
        outcome_added.append(key)

    return MergeOutcome(
        evidence=result,
        added=sorted(outcome_added),
        reproduced=sorted(outcome_reproduced),
        unconfirmed=sorted(outcome_unconfirmed),
        superseded=sorted(outcome_superseded),
        untouched=sorted(outcome_untouched),
    )


def active(evidence: Iterable[Evidence]) -> list[Evidence]:
    """Active means not superseded (docs/02 §13, as changed 2026-09-19)."""
    return [entry for entry in evidence if "superseded" not in entry]
