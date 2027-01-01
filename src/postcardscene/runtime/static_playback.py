"""Expiry and recovery decisions on the existing serialized playback owner."""

from dataclasses import replace
from functools import partial
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.display_planner import PlanStatus
from postcardscene.graphics.chromium import LaunchPending
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility
from postcardscene.runtime.presentation import Outcome, PresentationError, StaticAttempt
from postcardscene.runtime.static_protection import StaticExposure


class StaticPlayback:
    def __init__(self, read, clock, admission, mailbox):
        self.exposure = StaticExposure(read, clock)
        self.admission, self.mailbox = admission, mailbox
        self.timezone = None
        self.resume = None
        self.reset()

    def reset(self):
        self.exposure.reset()
        self.saver = False
        self.forward = None
        self.waking = False
        self.setup_step = None
        self.interrupted_web = None

    def handover(self, owner):
        if self.saver:
            self.saver = False
            self.admission(None)
        owner.content = None
        if self.resume:
            self.resume(lambda: owner.report("presenting", "loading"))
        else:
            owner.report("presenting", "loading")

    def selection(self, owner, *, reveal_cancelled=None):
        config = owner.configuration()
        owner.discard_stale_epoch()
        if config.eligibility != Eligibility.READY:
            # After an authorized reveal, blanking in place cannot settle Idle.
            primary = None
            if reveal_cancelled is not None:
                primary = (
                    Outcome.CANCELLED if reveal_cancelled() else Outcome.UNAVAILABLE
                )
            owner.idle(
                intentional=config.eligibility
                in (Eligibility.IDLE, Eligibility.SEQUENCE_DISABLED),
                retire_owner=reveal_cancelled is not None,
                primary_reason=primary,
            )
            self.admission("ordinary")
            return False
        return True

    def scheduled_tick(self, owner, cancelled):
        self.exposure.refresh()
        self.exposure.check()
        self.show_saver(owner, cancelled)
        owner.report()
        if not self.saver:
            self.admission("scheduled")
            return 5.0
        delay = (
            owner.presenter.saver_delay()
            if hasattr(owner.presenter, "saver_delay")
            else 5
        )
        return max(0.05, min(5, delay, self.exposure.policy_at - owner.clock()))

    def show_saver(self, owner, cancelled):
        policy = self.exposure.policy
        if self.saver:
            if hasattr(owner.presenter, "poll_saver"):
                owner.presenter.poll_saver(cancelled=cancelled)
            if policy is not None and policy[1] != self.timezone:
                owner.presenter.update_saver(policy[1], cancelled=cancelled)
                self.timezone = policy[1]
            return
        if not owner.scheduled_saver:
            self.admission(None)
        if policy is None:
            owner.clear()
            owner.report("degraded", "unavailable")
            return
        try:
            self.handover(owner)
            owner.presenter.show_saver(
                policy[1], cancelled=cancelled, authorize=self.resume
            )
        except LaunchPending as pending:
            pending.retry = partial(self._retry_saver, owner)
            raise

        def ready():
            self.saver = True
            self.timezone = policy[1]
            owner.report("paused" if owner.paused else "playing", "ready")
            self.admission("scheduled" if owner.scheduled_saver else "saver")

        self._commit(ready)

    def _commit(self, ready):
        if self.resume:
            self.resume(ready, final=True)
        else:
            with self.mailbox:
                ready()

    def _retry_saver(self, owner, cancelled):
        if not cancelled() and (owner.scheduled_saver or self.selection(owner)):
            self.show_saver(owner, cancelled)
        # Resume normal fallback timing, including the next policy check.
        return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE

    def present(
        self, owner, step, cancelled, *, result=None, match="either", renew=False
    ):
        exposure = self.exposure
        if step is None or (
            exposure.policy is None
            and (step.kind != "video" or owner.paused or step.layers)
        ):
            return Outcome.UNAVAILABLE
        validated = owner.planner.revalidate(step)
        changed = owner.discard_stale_epoch()
        if cancelled():
            return Outcome.CANCELLED
        if changed or validated.status != PlanStatus.READY:
            return Outcome.UNAVAILABLE
        epoch = owner.epoch
        held = owner.current
        exposure.refresh()
        exposure_end = exposure.deadline
        reveal_end = None

        def cutoff(key):
            nonlocal exposure_end
            exposure_end = exposure.cutoff(key)
            return exposure_end

        def unexpired(end):
            return (
                end is not None
                and exposure_end is not None
                and owner.clock() < exposure_end
                and monotonic() < end
            )

        def require_current():
            if cancelled():
                raise PresentationError(Outcome.CANCELLED)
            if (
                owner.planner.epoch is not epoch
                or owner.current is not held
                or owner.content is not None
            ):
                raise PresentationError(Outcome.UNAVAILABLE)

        def authorize(end):
            nonlocal reveal_end
            with self.mailbox:
                require_current()
                if reveal_end is not None or not unexpired(end):
                    raise PresentationError(Outcome.UNAVAILABLE)
                reveal_end = end

        attempt = StaticAttempt(
            None if renew else exposure.key,
            exposure_end,
            owner.clock,
            authorize,
            lambda: self.handover(owner),
            match,
            authorize_resume=self.resume,
            cutoff=None if renew else cutoff,
            recover_web=(
                match == "held"
                and step.kind == "web_view"
                and (
                    step is self.setup_step
                    or (not owner.paused and step is self.interrupted_web)
                )
            ),
        )

        def presentation_cancelled():
            # The foreground kiosk can paint before readiness. Stop a late
            # recovery load and charge expiry as failure, not user cancellation.
            return cancelled() or (attempt.recover_web and exposure.check())

        try:
            shown = owner.presenter.show(
                step,
                start_paused=owner.paused,
                cancelled=presentation_cancelled,
                observe_configuration=owner.planner.observe_configuration,
                attempt=attempt,
            )
            # Held web already observed the epoch and matched the navigation
            # in shown.configuration's post-readiness snapshot. A sequence-only
            # read here would miss intervening Source edits.
            try:
                selected = attempt.recover_web or self.selection(
                    owner,
                    reveal_cancelled=cancelled if reveal_end is not None else None,
                )
            except (DatabaseError, SQLAlchemyError):
                # An acknowledged reveal still needs guarded retirement.
                raise PresentationError(
                    Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE
                ) from None
            if not selected:
                return (
                    Outcome.CANCELLED
                    if reveal_end is not None and cancelled()
                    else Outcome.UNAVAILABLE
                )

            def ready():
                require_current()
                if attempt.recover_web:
                    if not attempt.permits(shown.static_key):
                        raise PresentationError(Outcome.UNAVAILABLE)
                elif attempt.limit(shown.static_key) is not None and not unexpired(
                    reveal_end
                ):
                    raise PresentationError(Outcome.UNAVAILABLE)
                restore = step is self.setup_step and result is None
                actual = shown.survivors or step
                owner.ready(actual, shown, renew=renew, restore=restore)
                self.setup_step = None
                if result is not None:
                    owner.planner.commit(replace(result, step=actual), epoch)
                if not restore:
                    self.forward = None
                self.admission("ordinary")

            self._commit(ready)
        except LaunchPending as pending:
            # Keep the inspected candidate and uncommitted history position.
            pending.retry = partial(
                self.present, owner, step, result=result, match=match, renew=renew
            )
            raise
        except PresentationError as error:
            if error.outcome == Outcome.CLEANUP_FAILED:
                raise
            if not error.retained:
                owner.clear(
                    primary_reason=error.primary_reason or error.outcome,
                    retire_owner=reveal_end is not None,
                )
            owner.discard_stale_epoch()
            if cancelled():
                return Outcome.CANCELLED
            if attempt.recover_web and exposure.check():
                return Outcome.UNAVAILABLE
            return error.outcome
        return Outcome.OK

    def fallback(self, owner, cancelled):
        if cancelled():
            return
        owner.backoff()
        if owner.content is None or self.exposure.check():
            if self.selection(owner):
                self.show_saver(owner, cancelled)

    def advance(self, owner, direction, cancelled, *, automatic=False, recovery=False):
        if cancelled():
            return Outcome.CANCELLED
        self.exposure.refresh(boundary=True)
        if self.exposure.expired and owner.content is not None:
            self.handover(owner)
            owner.clear()
        if not self.selection(owner):
            return Outcome.UNAVAILABLE
        delta = 1 if direction == "next" else -1
        forward = delta > 0
        if not automatic:
            self.forward = None
        position = self.forward if automatic and forward else None
        epoch = owner.epoch
        budget = owner.attempts_left

        def attempt(used, cancelled):
            nonlocal position
            held_slot = (
                recovery
                and forward
                and used > 0
                and used == budget - 1
                and owner.current is not None
                and self.exposure.deadline is not None
                and not self.exposure.check()
            )
            if held_slot:
                return self.present(owner, owner.current, cancelled, match="held")
            result = owner.planner.inspect(delta, position)
            changed = owner.discard_stale_epoch()
            if cancelled():
                return Outcome.CANCELLED
            if changed:
                return Outcome.UNAVAILABLE
            if result.status == PlanStatus.HISTORY_BOUNDARY:
                return None
            if result.replay_index is not None:
                position = result.replay_index + delta
            return self.present(
                owner,
                result.step,
                cancelled,
                result=result,
                match="different" if recovery else "either",
            )

        def search(cancelled, *, start=0, candidate=None):
            for used in range(start, budget):
                if cancelled():
                    return Outcome.CANCELLED
                if owner.epoch is not epoch:
                    return Outcome.UNAVAILABLE
                self.exposure.refresh(boundary=True)
                try:
                    if candidate is None:
                        outcome = attempt(used, cancelled)
                    else:
                        outcome = candidate(cancelled)
                        candidate = None
                except LaunchPending as pending:
                    # Resume this slot before inspecting another candidate.
                    pending.retry = partial(search, start=used, candidate=pending.retry)
                    raise
                if outcome is None:
                    break
                if outcome == Outcome.OK:
                    return outcome
                if outcome == Outcome.CANCELLED or cancelled():
                    return Outcome.CANCELLED
                if owner.epoch is not epoch:
                    return Outcome.UNAVAILABLE
                if automatic and forward:
                    self.forward = position
                owner.failures += 1
            self.fallback(owner, cancelled)
            return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE

        return search(cancelled)

    def reveal(self, owner, cancelled):
        if not self.saver or not self.selection(owner):
            return Outcome.UNAVAILABLE
        outcome = self.present(owner, owner.current, cancelled, renew=True)
        if outcome == Outcome.UNAVAILABLE:
            self.fallback(owner, cancelled)
        return outcome

    def tick(self, owner, cancelled):
        exposure = self.exposure
        now = owner.clock()
        if owner.content is None or exposure.key is not None:
            exposure.refresh()
        if exposure.check() and owner.content is not None:
            if owner.paused:
                self.fallback(owner, cancelled)
            else:
                self.advance(owner, "next", cancelled, automatic=True)
            return 0.0
        if owner.retry_at > now:
            # Policy and selection can still change while a saver is visible.
            if self.saver and self.selection(owner):
                self.show_saver(owner, cancelled)
            wait_until = owner.retry_at
        elif owner.content is None:
            self.retry(owner, cancelled)
            return 0.0
        else:
            wait = owner.tick_media(cancelled)
            if exposure.key is None:
                return wait
            wait_until = now + wait if wait is not None else float("inf")
        if self.saver or exposure.key is not None:
            deadlines = [exposure.policy_at, wait_until]
            if self.saver and hasattr(owner.presenter, "saver_delay"):
                deadlines.append(owner.clock() + owner.presenter.saver_delay())
            if exposure.deadline is not None:
                deadlines.append(exposure.deadline)
            wait_until = min(deadlines)
        return max(0.0, wait_until - owner.clock())

    def retry(self, owner, cancelled):
        self.exposure.refresh(boundary=True)
        waking, self.waking = self.waking, False
        if not self.selection(owner):
            return
        if owner.retry_previous and owner.current is None:
            self.advance(owner, "previous", cancelled, automatic=True)
            return
        if self.setup_step is not None and self.setup_step is owner.current:
            if owner.remaining == 0 and not owner.paused:
                self.setup_step = None
                self.advance(owner, "next", cancelled, automatic=True)
                return
            match = "held" if self.exposure.key is not None else "either"
            outcome = self.present(owner, owner.current, cancelled, match=match)
            if outcome != Outcome.UNAVAILABLE or cancelled():
                return
            self.setup_step = None
            if owner.paused:
                self.fallback(owner, cancelled)
                return
            owner.failures += 1
        if waking and owner.current is not None:
            outcome = self.present(owner, owner.current, cancelled)
            if outcome != Outcome.UNAVAILABLE or cancelled():
                return
            owner.failures += 1
        # Ordinary retries bypass StaticAttempt. Until setup handback finishes,
        # keep fallback candidates on the guarded inspection/publication path.
        if (
            not self.resume
            and not waking
            and self.exposure.key is None
            and not self.saver
        ):
            if owner.retry_previous:
                owner.previous(cancelled)
                return
            if owner.current is not None:
                owner.present(cancelled)
                return
        if owner.paused and not waking:
            if self.exposure.deadline is not None:
                outcome = self.present(owner, owner.current, cancelled, match="held")
                if outcome != Outcome.UNAVAILABLE:
                    return
            self.fallback(owner, cancelled)
        else:
            self.advance(
                owner,
                "next",
                cancelled,
                automatic=True,
                recovery=self.exposure.key is not None and owner.current is not None,
            )
