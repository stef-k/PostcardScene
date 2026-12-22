"""Display-only presentation descriptions for a single control-plane snapshot."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select

from postcardscene import domain as d


def references(tokens):
    """Extend colliding hexadecimal prefixes together in readable groups."""
    refs = {}
    pending = set(tokens)
    for length in range(8, 65, 4):
        counts = Counter(token[:length] for token in pending)
        for token in pending.copy():
            if counts[token[:length]] == 1:
                refs[token] = "-".join(
                    token[i : i + 4].upper() for i in range(0, length, 4)
                )
                pending.remove(token)
        if not pending:
            break
    return refs


def photo_summary(review):
    choices = review.groups[0].saved.choices
    if choices.picks:
        total = len(choices.picks)
        subject = choices.picks[0] + (f" + {total - 1} more" if total > 1 else "")
    else:
        subject = (Path(choices.path).name or "/") + " · Whole folder"
    extra = len(review.groups) - 1
    if extra:
        subject += f" + {extra} group" + ("s" if extra > 1 else "")
    return f"{subject} · {choices.dwell} sec/photo" + (
        " · Shuffle" if choices.mode == "shuffle" else ""
    )


@dataclass(frozen=True)
class Description:
    name: str
    reference: str
    summary: str
    state: str

    def __str__(self):
        return f"{self.name} · {self.reference}"


def descriptions(session, sequences, active, reviews=None):
    """Use guided data only where the caller already reviewed it."""
    refs = references(row.instance for row in sequences)
    member = d.SequenceMembership
    counts = dict(
        session.execute(
            select(member.sequence_id, func.count()).group_by(member.sequence_id)
        ).all()
    )
    result = {}
    for row in sequences:
        review = (reviews or {}).get(row.id)
        count = counts.get(row.id, 0)
        summary = (
            photo_summary(review)
            if review
            else (f"{count} occurrence{'s' if count != 1 else ''} · {row.mode.title()}")
        )
        state = "Selected" if row.id == active else "Inactive"
        if not row.enabled:
            state += " · Disabled"
        result[row.id] = Description(row.name, refs[row.instance], summary, state)
    return result


def original_context(target, sequences, labels, reviews):
    if target is None:
        return "New presentation"
    key, instance, _ = target
    if key not in sequences or sequences[key].instance != instance:
        return "Original no longer available."
    label = labels[key]
    if label.state.startswith("Selected"):
        return f"Original {label} is selected. Preview to save a separate copy."
    if key not in reviews:
        return f"Original {label} · Details unavailable."
    if reviews[key].baseline != target:
        return f"Original {label} · Original or frame selection changed. Review before saving."
    return f"Editing {label}"
