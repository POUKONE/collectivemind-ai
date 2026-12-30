"""Vocabulary shared by every domain: states, claims, contradictions."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum


class Status(StrEnum):
    NEW = "NEW"
    CLARIFY = "CLARIFY"
    PLANNING = "PLANNING"
    COLLECTING = "COLLECTING"
    WAIT_APPROVAL = "WAIT_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


S = Status
# Returning to CLARIFY covers a caller who changes the request; impossible once execution started.
TRANSITIONS: dict[Status, set[Status]] = {
    S.NEW: {S.CLARIFY},
    S.CLARIFY: {S.PLANNING, S.BLOCKED},
    S.PLANNING: {S.COLLECTING, S.WAIT_APPROVAL, S.CLARIFY, S.BLOCKED},
    S.COLLECTING: {S.PLANNING, S.CLARIFY, S.BLOCKED},
    S.WAIT_APPROVAL: {S.EXECUTING, S.PLANNING, S.CLARIFY, S.BLOCKED},
    S.EXECUTING: {S.VERIFYING, S.FAILED},
    S.VERIFYING: {S.COMPLETED, S.PLANNING, S.PARTIAL, S.FAILED},
    S.BLOCKED: {S.PLANNING, S.CLARIFY},
    S.COMPLETED: set(),
    S.PARTIAL: set(),
    S.FAILED: set(),
}


class MissionError(Exception):
    """The request is refused; nothing was changed."""


@dataclass(frozen=True)
class Claim:
    subject: str
    value: int
    unit: str
    source: str
    human: bool = False


@dataclass(frozen=True)
class Conflict:
    subject: str
    claims: tuple[Claim, ...]


@dataclass
class Knowledge:
    """Settled facts and open contradictions. A contradicted value is never a fact."""

    facts: dict[str, int] = field(default_factory=dict)
    conflicts: list[Conflict] = field(default_factory=list)
    human_subjects: set[str] = field(default_factory=set)


def reconcile(claims: Iterable[Claim], resolutions: dict[str, int]) -> Knowledge:
    """`claims` are in chronological order; each source is heard on its latest claim only."""
    latest: dict[str, dict[str, Claim]] = {}
    for claim in claims:
        latest.setdefault(claim.subject, {})[claim.source] = claim
    known = Knowledge()
    for subject, by_source in latest.items():
        values = {c.value for c in by_source.values()}
        if len(values) == 1:
            known.facts[subject] = values.pop()
        elif subject in resolutions:
            known.facts[subject] = resolutions[subject]
        else:
            known.conflicts.append(Conflict(subject, tuple(by_source.values())))
        if any(c.human for c in by_source.values()):
            known.human_subjects.add(subject)
    return known
