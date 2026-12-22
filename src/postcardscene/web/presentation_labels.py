"""Display-only presentation descriptions for a single control-plane snapshot."""

from collections import Counter
from dataclasses import dataclass, replace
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

    def guided(self, review):
        return replace(self, summary=photo_summary(review))

    def __str__(self):
        return f"{self.name} · {self.reference}"


def descriptions(session, sequences, active):
    """Describe stored sequences without loading any editable graphs or media."""
    refs = references(row.instance for row in sequences)
    member = d.SequenceMembership
    counts = dict(
        session.execute(
            select(member.sequence_id, func.count()).group_by(member.sequence_id)
        ).all()
    )
    result = {}
    for row in sequences:
        count = counts.get(row.id, 0)
        summary = f"{count} occurrence{'s' if count != 1 else ''} · {row.mode.title()}"
        state = "Selected" if row.id == active else "Inactive"
        if not row.enabled:
            state += " · Disabled"
        result[row.id] = Description(row.name, refs[row.instance], summary, state)
    return result


def original_context(target, sequences, labels, baselines, active):
    if target is None:
        return "New presentation · Resume to confirm."
    key, instance, _ = target
    if key not in sequences or sequences[key].instance != instance:
        return "Original may no longer be available. Resume to check."
    hint = f"Possible original · {labels[key]}"
    if key == active:
        return f"{hint} is selected. Preview to save a separate copy."
    if key not in baselines:
        return f"{hint} · Details unavailable."
    if baselines[key] != target:
        return f"{hint} · Original or frame selection changed. Review before saving."
    return f"{hint} · Resume to confirm."
