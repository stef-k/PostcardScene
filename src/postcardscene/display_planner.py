"""Serialized, transient display-step planning, without execution or clocks."""

import random
from collections import deque
from dataclasses import dataclass, field, replace
from enum import StrEnum

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.domain import Source, Widget
from postcardscene.image_selection import IMAGE_WIDGET_KINDS, build_image_frame
from postcardscene.media_stream import resolve_candidate, select_candidate
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility, resolve_active_sequence
from postcardscene.web_selection import resolve_web_target


class PlanStatus(StrEnum):
    READY = "ready"
    INELIGIBLE = "ineligible"
    HISTORY_BOUNDARY = "history_boundary"
    CONFIGURATION_CHANGED = "configuration_changed"
    FAILURE = "failure"


@dataclass(frozen=True)
class DisplayStep:
    """Revalidation hint only: no absolute paths, URLs or renderer authority."""

    sequence_id: int
    membership_id: int
    scene_id: int
    widget_id: int
    kind: str
    media: tuple[tuple[int, str], ...] = field(default=(), repr=False)
    layers: tuple["DisplayStep", ...] = field(default=(), repr=False)
    fingerprint: str = field(default="", repr=False)

    def surviving(self, layers):
        video = next((layer for layer in layers if layer.kind == "video"), None)
        return replace(
            self,
            layers=tuple(layers),
            kind="video" if video else "rich",
            media=video.media if video else (),
            widget_id=video.widget_id if video else layers[0].widget_id,
        )


@dataclass(frozen=True)
class PlanResult:
    status: PlanStatus
    step: DisplayStep | None = None
    replay_index: int | None = field(default=None, repr=False)


@dataclass
class _Stream:
    kind: str
    after: tuple[int, str] | None = None
    pending: tuple[int, str] | None = None
    recent: deque = field(default_factory=lambda: deque(maxlen=32))

    def consume(self, candidate):
        self.after = candidate.identity
        self.recent.append(candidate.identity)


class DisplayPlanner:
    """One owner calls next/previous serially. Construction starts a fresh epoch.

    Each successful new plan is recorded as a display step; the future execution
    owner decides when to request progression. One call attempts one occurrence,
    leaving retry/backoff and actual display success policy to that owner.
    History replay never advances candidate streams. Returned identities must be
    revalidated again at execution; planning does not pin configuration or files.
    """

    def __init__(self, database, *, rng=None):
        self.connections = None
        self.database = database
        self.rng = rng if rng is not None else random.Random()
        self._epoch = None
        self._reset()

    def _reset(self):
        self._epoch_token = object()
        self._streams = {}
        self._history = []
        self._cursor = -1
        self._cycle = deque()
        self._last_member = None

    @property
    def history(self):
        return tuple(self._history)

    @property
    def epoch(self):
        """Opaque identity of the current transient streams and history."""
        return self._epoch_token

    @staticmethod
    def _epoch_key(configuration):
        sequence = configuration.sequence
        if sequence is None or not sequence.enabled:
            return None
        return (
            sequence.id,
            sequence.mode,
            sequence.instance,
            tuple((m.id, m.scene_id) for m in sequence.memberships),
        )

    def configuration(self):
        """Observe active selection and reset stale history before it is reused."""
        configuration = resolve_active_sequence(self.database)
        self.observe_configuration(configuration)
        return configuration

    def observe_configuration(self, configuration):
        """Incorporate an existing read, returning whether it changed the epoch."""
        key = self._epoch_key(configuration)
        if key == self._epoch:
            return False
        self._reset()
        self._epoch = key
        return True

    def next(self):
        """Next and automatic progression share forward-history semantics."""
        return self._request(1)

    def previous(self):
        return self._request(-1)

    def inspect(self, direction, position=None):
        """Inspect one attempt without changing committed history or its cursor."""
        try:
            configuration = self.configuration()
            if configuration.eligibility != Eligibility.READY:
                return PlanResult(PlanStatus.INELIGIBLE)
            epoch = self.epoch
            index = self._cursor + direction if position is None else position
            if 0 <= index < len(self._history):
                return self._inspect_replay(index, epoch)
            if direction < 0:
                return PlanResult(PlanStatus.HISTORY_BOUNDARY)
            step = self._plan(self._next_member(configuration.sequence))
            if self.epoch is not epoch:
                return PlanResult(PlanStatus.CONFIGURATION_CHANGED)
            return PlanResult(PlanStatus.READY if step else PlanStatus.INELIGIBLE, step)
        except (DatabaseError, SQLAlchemyError, ValueError):
            return PlanResult(PlanStatus.FAILURE)

    def _inspect_replay(self, index, epoch):
        step = self._history[index]
        try:
            status = (
                PlanStatus.READY if self._valid_history(step) else PlanStatus.INELIGIBLE
            )
        except ValueError:
            status = PlanStatus.INELIGIBLE
        except (DatabaseError, SQLAlchemyError):
            status = PlanStatus.FAILURE
        if self.epoch is not epoch:
            return PlanResult(PlanStatus.CONFIGURATION_CHANGED)
        # A failed authority read still inspected this entry in the live epoch.
        return PlanResult(status, step if status == PlanStatus.READY else None, index)

    def commit(self, result, epoch):
        """Commit a ready inspection only in the epoch that authorized it."""
        if self.epoch is not epoch or result.status != PlanStatus.READY:
            return False
        if result.replay_index is None:
            self._append(result.step)
        else:
            self._cursor = result.replay_index
            self._history[self._cursor] = result.step
        return True

    def drop_video(self, original, remaining):
        """Keep a retired video out of this visit's future replays."""
        if self._history and self._history[self._cursor] == original:
            self._history[self._cursor] = remaining

    def _append(self, step):
        self._history.append(step)
        self._history = self._history[-32:]
        self._cursor = len(self._history) - 1

    def revalidate(self, step):
        """Resolve a held current identity without advancing order or history."""
        try:
            self.configuration()
            if self._valid_history(step):
                return PlanResult(PlanStatus.READY, step)
            return PlanResult(PlanStatus.INELIGIBLE)
        except (DatabaseError, SQLAlchemyError, ValueError):
            return PlanResult(PlanStatus.FAILURE)

    def _request(self, direction):
        try:
            configuration = self.configuration()
            if configuration.eligibility != Eligibility.READY:
                return PlanResult(PlanStatus.INELIGIBLE)
            epoch = self.epoch
            replay = self._replay(direction)
            if replay is not None:
                return replay
            if self.epoch is not epoch:
                return PlanResult(PlanStatus.CONFIGURATION_CHANGED)
            if direction < 0:
                return PlanResult(PlanStatus.HISTORY_BOUNDARY)
            member = self._next_member(configuration.sequence)
            step = self._plan(member)
            if self.epoch is not epoch:
                return PlanResult(PlanStatus.CONFIGURATION_CHANGED)
            if step is None:
                return PlanResult(PlanStatus.INELIGIBLE)
            self._append(step)
            return PlanResult(PlanStatus.READY, step)
        except (DatabaseError, SQLAlchemyError, ValueError):
            # Never expose DB values, URLs or raw exception details in status.
            return PlanResult(PlanStatus.FAILURE)

    def _next_member(self, sequence):
        if not self._cycle:
            members = [m.id for m in sequence.memberships]
            if sequence.mode == "shuffle":
                self.rng.shuffle(members)
                if len(members) > 1 and members[0] == self._last_member:
                    members[0], members[1] = members[1], members[0]
            self._cycle.extend(members)
        member = self._cycle.popleft()
        self._last_member = member
        return member

    def _composition(self, member):
        config = resolve_active_sequence(self.database, membership_id=member)
        if (
            self.observe_configuration(config)
            or config.eligibility != Eligibility.READY
        ):
            return None
        with self.database.transaction() as session:
            if config.scene.execution == "rich":
                layers = []
                for key in config.scene.widgets:
                    widget = session.get(Widget, key)
                    if widget is None:
                        return None
                    layers.append(
                        DisplayStep(
                            config.sequence.id,
                            member,
                            config.scene.id,
                            key,
                            widget.kind,
                        )
                    )
                if layers[0].kind != "web_view":
                    return DisplayStep(
                        config.sequence.id,
                        member,
                        config.scene.id,
                        layers[0].widget_id,
                        "rich",
                        layers=tuple(layers),
                        fingerprint=config.scene.fingerprint,
                    )
            widget = session.get(Widget, config.scene.widget_id)
            if widget is None or not widget.enabled:
                return None
            source = session.get(Source, widget.source_id) if widget.source_id else None
            if source is None or not source.enabled:
                return None
            kind = widget.kind
        if kind not in IMAGE_WIDGET_KINDS | {"video", "web_view"}:
            return None
        return DisplayStep(
            config.sequence.id, member, config.scene.id, config.scene.widget_id, kind
        )

    def _plan(self, member):
        step = self._composition(member)
        if step is None:
            return None
        if step.kind == "web_view":
            resolve_web_target(self.database, step.widget_id)
            return step
        if step.layers:
            selected = []
            for layer in step.layers:
                try:
                    choice = (
                        layer
                        if layer.kind
                        in ("text_panel", "weather", "mapped_value", "headlines")
                        else self._plan_media(layer)
                    )
                except ValueError:
                    continue
                if choice:
                    selected.append(choice)
            return step.surviving(selected) if selected else None
        return self._plan_media(step)

    def _plan_media(self, step):
        stream = self._streams.get(step.widget_id)
        if stream is None or stream.kind != step.kind:
            stream = _Stream(step.kind)
            self._streams[step.widget_id] = stream
        first = None
        if stream.pending is not None:
            first = self._remote(step, exact=stream.pending)
            if first is NotImplemented:
                first = resolve_candidate(
                    self.database, step.widget_id, step.kind, stream.pending
                )
            stream.pending = None
        if first is None:
            first = self._candidate(step, stream)
        if first is None:
            return None
        selected = (first,)
        if step.kind == "portrait_image_pair":
            # Draw as though first were consumed; commit consumption only after
            # grouping. A rejected lookahead remains owned by this Widget.
            lookahead = self._candidate(step, stream, (first,))
            if lookahead is not None and lookahead.identity == first.identity:
                lookahead = None
            if isinstance(first.identity[0], str):
                if (
                    lookahead
                    and first.orientation == lookahead.orientation == "portrait"
                ):
                    selected = (first, lookahead)
                consumed = len(selected)
            else:
                frame, consumed = build_image_frame(
                    step.kind, "contain", first, lookahead
                )
                selected = frame.images
            if consumed == 1 and lookahead is not None:
                stream.pending = lookahead.identity
        if step.kind == "photo_strip":
            for _ in range(2):
                candidate = self._candidate(step, stream, selected)
                if candidate is None or candidate.identity in {
                    item.identity for item in selected
                }:
                    break
                selected = (*selected, candidate)
        for candidate in selected:
            stream.consume(candidate)
        return DisplayStep(
            step.sequence_id,
            step.membership_id,
            step.scene_id,
            step.widget_id,
            step.kind,
            tuple(c.identity for c in selected),
        )

    def _remote(self, step, **kwargs):
        if self.connections is None:
            return NotImplemented
        from postcardscene.immich.schedule import candidate

        return candidate(self.connections, step.widget_id, **kwargs)

    def _candidate(self, step, stream, preceding=()):
        recent = tuple(stream.recent)
        after = stream.after
        for item in preceding:
            after = item.identity
            recent = (*recent, after)[-32:]
        shuffled = self._epoch[1] == "shuffle"
        fraction = self.rng.random() if shuffled else None
        remote = self._remote(
            step, after=after, recent=recent, fraction=fraction, wrap=not preceding
        )
        if remote is not NotImplemented:
            return remote
        return select_candidate(
            self.database,
            step.widget_id,
            step.kind,
            after=after,
            recent=recent,
            random_fraction=fraction,
            wrap_ordered=not preceding,
        )

    def _valid_history(self, step):
        current = self._composition(step.membership_id)
        if step.layers:
            return (
                current is not None
                and current.scene_id == step.scene_id
                and current.fingerprint == step.fingerprint
                and all(
                    any(
                        layer.widget_id == old.widget_id and layer.kind == old.kind
                        for layer in current.layers
                    )
                    for old in step.layers
                )
            )
        if current is None or (
            current.sequence_id,
            current.scene_id,
            current.widget_id,
            current.kind,
        ) != (step.sequence_id, step.scene_id, step.widget_id, step.kind):
            return False
        if step.kind == "web_view":
            resolve_web_target(self.database, step.widget_id)
            return True
        candidates = [
            resolve_candidate(self.database, step.widget_id, step.kind, identity)
            for identity in step.media
        ]
        if not all(candidates):
            return False
        if step.kind == "portrait_image_pair" and len(candidates) == 2:
            _, consumed = build_image_frame(step.kind, "contain", *candidates)
            return consumed == 2
        return True

    def _replay(self, direction):
        index = self._cursor + direction
        while 0 <= index < len(self._history):
            step = self._history[index]
            try:
                valid = self._valid_history(step)
            except ValueError:
                valid = False
            if valid:
                self._cursor = index
                return PlanResult(PlanStatus.READY, step)
            index += direction
        return None
