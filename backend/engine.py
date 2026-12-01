"""The conflict engine: pure decision rules, no database, no LLM.

Given ONE new fact and the facts currently held for the same
subject + attribute, decide what should happen and explain why.

Decisions
    NEW         nothing known yet for this subject + attribute
    COEXIST     different value, but a different context (prod vs staging)
    DUPLICATE   same value (or a less specific form of it) -> add evidence
    REFINE      a more specific form of the same value (3.12 -> 3.12.4)
    HISTORICAL  an older observation arriving late -> store as history only
    DISPUTED    contradicts a fact from a MORE trusted source -> review queue
    SUPERSEDE   newer, equally or more trusted, different value -> replace
    RETRACT     "X is no longer ..." -> close the old fact's validity
    IGNORED     a retraction with nothing to retract
"""
from __future__ import annotations

import re
from dataclasses import dataclass

NEW = "NEW"
COEXIST = "COEXIST"
DUPLICATE = "DUPLICATE"
REFINE = "REFINE"
HISTORICAL = "HISTORICAL"
DISPUTED = "DISPUTED"
SUPERSEDE = "SUPERSEDE"
RETRACT = "RETRACT"
IGNORED = "IGNORED"
NEEDS_REVIEW = "NEEDS_REVIEW"  # produced by the cascade, not by decide()

_REFINE_SEPARATORS = (".", " ", "-", "/")


# ---------- normalisation ----------

def norm_subject(s: str) -> str:
    return re.sub(r"\s+", "-", s.strip().lower())


def norm_attribute(s: str) -> str:
    return re.sub(r"[\s\-]+", "_", s.strip().lower())


def norm_value(v: str) -> str:
    return re.sub(r"\s+", " ", v.strip().lower())


def norm_context(c: str | None) -> str | None:
    if c is None or not c.strip():
        return None
    return c.strip().lower()


def is_refinement(old: str, new: str) -> bool:
    """True if `new` is a more specific form of `old` (3.12 -> 3.12.4).

    The separator check stops false matches such as 3.1 -> 3.12.
    """
    o, n = norm_value(old), norm_value(new)
    return n != o and any(n.startswith(o + sep) for sep in _REFINE_SEPARATORS)


# ---------- data shapes ----------

@dataclass(frozen=True)
class NewFact:
    subject: str
    attribute: str
    value: str
    valid_from: str                 # ISO date YYYY-MM-DD
    context: str | None = None
    valid_until: str | None = None  # declared expiry
    is_retraction: bool = False

    def normalised(self) -> "NewFact":
        return NewFact(
            subject=norm_subject(self.subject),
            attribute=norm_attribute(self.attribute),
            value=self.value.strip(),
            valid_from=self.valid_from,
            context=norm_context(self.context),
            valid_until=self.valid_until,
            is_retraction=self.is_retraction,
        )


@dataclass(frozen=True)
class ExistingFact:
    id: int
    value: str
    context: str | None
    valid_from: str
    source_name: str
    source_trust: float


@dataclass(frozen=True)
class Decision:
    action: str
    target_id: int | None
    reason: str


def _ctx(c: str | None) -> str:
    return c if c else "general"


def _desc(e: ExistingFact) -> str:
    return f"fact #{e.id} ('{e.value}', {_ctx(e.context)}, from {e.source_name})"


# ---------- the rules ----------

def decide(new: NewFact, new_source: str, new_trust: float,
           existing: list[ExistingFact]) -> Decision:
    """Decide what to do with `new`.

    `existing` = facts currently held (active / needs_review) for the same
    normalised subject + attribute. `new` must already be normalised.
    """
    same_ctx = [e for e in existing if e.context == new.context]
    other_ctx = [e for e in existing if e.context != new.context]

    # --- retractions: "web-01 is no longer behind lb-legacy" ---
    if new.is_retraction:
        targets = [e for e in same_ctx if norm_value(e.value) == norm_value(new.value)]
        if not targets:
            return Decision(IGNORED, None,
                            f"Nothing to retract: no current '{new.value}' "
                            f"in {_ctx(new.context)} context.")
        target = max(targets, key=lambda e: e.valid_from)
        if new_trust < target.source_trust:
            return Decision(DISPUTED, target.id,
                            f"{new_source} (trust {new_trust:.1f}) tried to retract "
                            f"{_desc(target)}, but that source is more trusted "
                            f"({target.source_trust:.1f}). Sent to review.")
        return Decision(RETRACT, target.id,
                        f"Retracted {_desc(target)} as of {new.valid_from}. "
                        f"History kept.")

    # --- nothing in this context ---
    if not same_ctx:
        if other_ctx:
            others = ", ".join(sorted({f"'{e.value}' ({_ctx(e.context)})" for e in other_ctx}))
            return Decision(COEXIST, None,
                            f"Different context ({_ctx(new.context)}) from existing "
                            f"{others}. Both stay valid.")
        return Decision(NEW, None, "First fact for this subject and attribute.")

    # Invariant: one current fact per subject+attribute+context. Use the latest.
    e = max(same_ctx, key=lambda x: x.valid_from)
    nv, ev = norm_value(new.value), norm_value(e.value)

    if nv == ev:
        return Decision(DUPLICATE, e.id,
                        f"Same as {_desc(e)}. Added {new_source} as extra evidence "
                        f"and raised confidence.")

    if is_refinement(e.value, new.value):
        return Decision(REFINE, e.id,
                        f"'{new.value}' is a more specific form of {_desc(e)}. "
                        f"Kept lineage; dependencies moved to the refined fact.")

    if is_refinement(new.value, e.value):
        return Decision(DUPLICATE, e.id,
                        f"'{new.value}' is consistent with, but less specific than, "
                        f"{_desc(e)}. Kept the more specific fact; added evidence.")

    if new.valid_from < e.valid_from:
        return Decision(HISTORICAL, e.id,
                        f"Observation dated {new.valid_from} is older than the current "
                        f"{_desc(e)}, valid from {e.valid_from}. Stored as history; "
                        f"current fact unchanged.")

    if new_trust < e.source_trust:
        return Decision(DISPUTED, e.id,
                        f"Contradicts {_desc(e)}. {new_source} (trust {new_trust:.1f}) "
                        f"is less trusted than {e.source_name} ({e.source_trust:.1f}), "
                        f"so the current fact stays. Sent to review.")

    return Decision(SUPERSEDE, e.id,
                    f"Replaces {_desc(e)}: same context ({_ctx(new.context)}), newer "
                    f"observation ({new.valid_from}), {new_source} trust "
                    f"{new_trust:.1f} >= {e.source_trust:.1f}. Old fact kept as history.")
