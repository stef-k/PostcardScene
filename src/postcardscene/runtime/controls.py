"""Transient chrome/input owner. PlaybackWorker remains the only transport owner."""

from dataclasses import dataclass, replace
from threading import Event, Lock, Thread
from time import monotonic

from postcardscene.graphics._capability import CapabilityError, CapabilityStatus
from postcardscene.graphics.control_protocol import (
    POINTER_ENTER,
    POINTER_MOVE,
    VIDEO_ACTIONS,
    Action,
    ControlState,
    TrustedAction,
)
from postcardscene.graphics.local_input import REVEAL
from postcardscene.runtime.presentation import Outcome

AUTO_HIDE_SECONDS = 5.0
TRUSTED_HIDE_SECONDS = 60.0
TRUSTED_ACTIONS = frozenset(TrustedAction)
RECOVERY_SECONDS = 0.5
_RECOVERABLE = {
    "helper_exited",
    "input_unavailable",
    "session_unavailable",
    "startup_failed",
    "timeout",
}
_PROTOCOL_FAILURES = {"protocol_failed", "protocol_unverified"}


class ControlsCleanupError(RuntimeError):
    """Fatal retirement with the fixed capability reason, not raw I/O errors."""

    def __init__(self, reason):
        self.reason = reason
        detail = f" (primary: {reason})" if reason != "cleanup_failed" else ""
        super().__init__(f"Controls cleanup_failed{detail}")


def control_state(status):
    enabled = (
        not status.output_suppressed or status.reason == "setup"
    ) and status.state not in {
        "stopping",
        "stopped",
        "error",
    }
    video = status.video if status.kind == "video" else None
    active = video is not None and video.active and not video.ended
    return ControlState(
        enabled=enabled,
        paused=status.paused,
        seekable=bool(active and video.seekable),
        audio=bool(active and video.audio_available),
        muted=video.muted if active else None,
        volume=video.volume if active else None,
    )


def playback_command(action, state):
    if action in (Action.PREVIOUS, Action.TOGGLE_PAUSE, Action.NEXT):
        return action.value, None
    if action in (Action.SEEK_BACK, Action.SEEK_FORWARD) and state.seekable:
        return "seek_relative", -10 if action == Action.SEEK_BACK else 10
    if action == Action.VOLUME_UP and state.can_raise_silent_volume:
        return "set_volume", 10
    if state.audio:
        if action == Action.TOGGLE_MUTE and state.muted is not None:
            return ("unmute" if state.muted else "mute"), None
        if (
            action in (Action.VOLUME_DOWN, Action.VOLUME_UP)
            and state.volume is not None
        ):
            delta = -10 if action == Action.VOLUME_DOWN else 10
            return "set_volume", max(0, min(100, state.volume + delta))
    return None


@dataclass(frozen=True, eq=False)
class ControlOffer:
    """Runtime identity for one uninterrupted generation of local actions.

    Replace on visit, mode, warning or eligibility changes. None revokes access.
    """

    setup: bool = False
    warning: bool = False

    def __post_init__(self):
        if type(self.setup) is not bool or type(self.warning) is not bool:
            raise ValueError("invalid control offer")
        if self.warning and not self.setup:
            raise ValueError("warning outside setup")


class Controls:
    """Start once and join on host cancellation.

    One thread alternates bounded input sources. Only it touches overlay/channel.
    Refresh sends changed visible state, enablement or video paint authority.
    At most one pending command Future is retained for local outcome feedback.
    """

    def __init__(
        self,
        playback,
        overlay,
        channel,
        stop_event,
        *,
        clock=monotonic,
        offer=None,
        confirm=None,
    ):
        self.playback, self.overlay, self.channel = playback, overlay, channel
        self.stop_event = stop_event
        self.clock = clock
        self.offer, self.confirm = offer, confirm
        self.retire_offer = None
        self._painted_offer = None
        self._keyboard = False
        self._confirmation = None
        self._consumed = False
        self.cover = Event()
        self.covered = Event()
        self.hidden = Event()
        self.hidden.set()
        self._stop = Event()
        self._lock = Lock()
        self._status = CapabilityStatus(False, "stopped")
        self._failure = None
        self._retiring_reason = None
        self._feedback = Outcome.OK
        self._pending = None
        self._hide_at = None
        self._sent = None
        self._painted_video = None
        self._painted_scope = None
        self.thread = Thread(target=self._run, name="playback-controls", daemon=True)

    @property
    def status(self):
        with self._lock:
            return self._status

    @property
    def failure(self):
        with self._lock:
            return self._failure

    @property
    def feedback(self):
        with self._lock:
            return self._feedback

    def _report(self, reason, *, fatal=False, retiring_reason=None):
        with self._lock:
            if self._failure is not None:
                return
            self._status = CapabilityStatus(reason == "ready", reason)
            self._retiring_reason = retiring_reason
            if fatal:
                self._failure = "cleanup_failed"
        if fatal:
            self.stop_event.set()

    def cancelled(self):
        return self._stop.is_set() or self.stop_event.is_set()

    def start(self):
        self.thread.start()

    def join(self):
        self._stop.set()
        self.thread.join(5.0)
        if self.thread.is_alive():
            with self._lock:
                reason = self._retiring_reason
            self._report(reason or "cleanup_failed", fatal=True)
        if self.failure:
            raise ControlsCleanupError(self.status.reason)

    def _eligible(self, snapshot, scope, saver):
        if (
            self.offer is None
            or self.confirm is None
            or scope is None
            or saver
            or not control_state(snapshot).enabled
        ):
            return None
        offer = self.offer()
        if offer and (offer.setup or snapshot.allows_setup):
            return offer
        return None

    def reveal(self):
        """Unscoped labwc input can only request temporary focus."""
        if self._painted_offer is not None:
            self._show(keyboard=True)

    def _show(self, *, keyboard=False):
        now = self.clock()
        if self._painted_offer and self._hide_at is not None and now >= self._hide_at:
            # A poll can cross expiry. Reject queued input until refresh
            # acknowledges a replacement, even for an identical panel.
            self._dismiss()
            self._sent = None
        elif keyboard and self._consumed:
            return
        self._keyboard |= keyboard
        self._hide_at = now + (
            TRUSTED_HIDE_SECONDS if self._painted_offer else AUTO_HIDE_SECONDS
        )

    def _dismiss(self):
        self._confirmation = self._hide_at = None
        self._keyboard = False
        self._consumed = True

    def _admit(self, action, offer, when):
        state = self._sent
        if (
            not state
            or not state.trusted
            or offer is None
            or offer is not self._painted_offer
        ):
            return
        if action == TrustedAction.DISMISS:
            self._dismiss()
        elif not self._consumed and (
            action == state.trusted
            or (state.warning and action == TrustedAction.CONTINUE)
        ):
            self._consumed = True
            self._confirmation = action, self._painted_offer, self._painted_scope, when

    def execute_confirmation(self):
        """Deliver once on the controls thread to a bounded runtime receiver."""
        if self._confirmation is None:
            return
        action, offer, scope, when = self._confirmation
        expired = not offer.warning and self.clock() >= self._hide_at
        self._dismiss()
        snapshot, _, current, saver = self.playback.local_snapshot()
        if (
            not expired
            and not self.cancelled()
            and self.overlay.status.available
            and scope is current
            and offer is self._eligible(snapshot, current, saver)
        ):
            self.confirm(action, offer, scope, when)

    def activity(self, value, *, scope=None, when=None):
        if self.cancelled():
            return
        snapshot, video_ticket, current, saver = self.playback.local_snapshot()
        if scope is None or scope is not current or scope is not self._painted_scope:
            return
        state = control_state(snapshot)
        if not state.enabled or (saver and value == POINTER_ENTER):
            return
        setup = getattr(self.playback, "setup", None)
        if (
            setup
            and when is not None
            and value
            not in (
                POINTER_ENTER,
                POINTER_MOVE,
                TrustedAction.CONTINUE,
                TrustedAction.RETURN,
            )
        ):
            setup.interact(scope, when)
        if value in TRUSTED_ACTIONS:
            self._admit(value, self._eligible(snapshot, current, saver), when)
            return
        if snapshot.scheduled_saver and snapshot.reason != "setup":
            if value in (POINTER_ENTER, Action.ACTIVITY) and self._eligible(
                snapshot, current, saver
            ):
                self._show()
            return
        if (
            self._painted_offer
            and self._painted_offer.setup
            and value not in (POINTER_ENTER, POINTER_MOVE, Action.ACTIVITY)
        ):
            return
        action = (
            Action.ACTIVITY if value in (POINTER_ENTER, POINTER_MOVE) else Action(value)
        )
        command = (
            ("activity", None)
            if saver and value == Action.ACTIVITY
            else playback_command(action, state)
        )
        if action in VIDEO_ACTIONS and (
            video_ticket is None or video_ticket is not self._painted_video
        ):
            command = None
        # Both sockets/pipes belong to the same live controls generation.
        # The overlay may have closed while we waited on compositor input.
        health = self.overlay.status
        if not health.available:
            raise CapabilityError(health.reason)
        self._show()
        outcome = Outcome.OK if action == Action.ACTIVITY else Outcome.UNAVAILABLE
        if command is not None:
            if self._pending is not None and not self._pending.done():
                outcome = Outcome.BUSY
            else:
                self._pending = self.playback.submit_local(
                    *command, scope=scope, video_ticket=video_ticket
                )
                outcome = Outcome.OK
        with self._lock:
            self._feedback = outcome

    def refresh(self):
        # Clear before sampling so an in-flight paint cannot overtake the
        # panel's wait after playback revokes local admission.
        self.hidden.clear()
        snapshot, video_ticket, scope, saver = self.playback.local_snapshot()
        offer = self._eligible(snapshot, scope, saver)
        state = control_state(snapshot)
        change_scope = (
            scope is not self._painted_scope or offer is not self._painted_offer
        )
        if scope is None:
            state = ControlState()
        if change_scope:
            self._dismiss()
        if not state.enabled:
            self._hide_at = None
        visible = self._hide_at is not None and self.clock() < self._hide_at
        if snapshot.scheduled_saver and not offer:
            visible = False
        if offer and (offer.setup or snapshot.scheduled_saver):
            state = ControlState(enabled=True)
            visible |= offer.warning
        if visible and offer:
            state = replace(
                state,
                visible=True,
                keyboard=self._keyboard,
                trusted="return" if offer.setup else "setup",
                setup_only=snapshot.scheduled_saver and not offer.setup,
                warning=offer.warning,
            )
        else:
            self._keyboard = False
            state = replace(state, visible=visible)
        # Hidden capability changes need no pipe traffic and never reset activity.
        sent = state if visible else ControlState(enabled=state.enabled)
        sent = replace(sent, covered=self.cover.is_set())
        has_video_controls = sent.seekable or sent.audio or sent.can_raise_silent_volume
        painted_video = video_ticket if visible and has_video_controls else None
        change_video = painted_video is not self._painted_video
        if sent != self._sent or change_scope or change_video:
            self._confirmation = None
            self.overlay.update(
                sent,
                timeout_seconds=0.5,
                cancelled=self.cancelled,
                discard_video_actions=change_video,
            )
            if sent.covered:
                self.covered.set()
            else:
                self.covered.clear()
            self._painted_offer = offer
            self._consumed = False
            self._sent = sent
            self._painted_video = painted_video
            self._painted_scope = scope
        if not sent.enabled:
            self.hidden.set()
        if self._pending is not None and self._pending.done():
            with self._lock:
                self._feedback = self._pending.result()
            self._pending = None

    def _run(self):
        while not self.cancelled():
            if self.channel.session.inspect().available and not self._attempt():
                return
            self._stop.wait(RECOVERY_SECONDS)
        self._report("stopped")

    def _attempt(self):
        primary = None
        try:
            self.overlay.start(timeout_seconds=2, cancelled=self.cancelled)
            if not self.cancelled():
                self.channel.start()
                self._report("ready")
                self._serve()
        except CapabilityError as error:
            primary = error
        except Exception:
            primary = CapabilityError("unavailable")
        finally:
            self._report(
                "retiring",
                retiring_reason=(primary.primary_reason or primary.reason)
                if primary
                else None,
            )
            reason, fatal = self._retire(primary)
            if not fatal:
                self.hidden.set()
            if not fatal and reason == "cancelled":
                reason = "stopped"
            self._report(reason, fatal=fatal)
        return not fatal and reason in _RECOVERABLE

    def _serve(self):
        check_at = monotonic() + 1.0
        while not self.cancelled():
            if monotonic() >= check_at:
                if not self.channel.session.inspect().available:
                    raise CapabilityError("session_unavailable")
                check_at = monotonic() + 1.0
            self.refresh()
            # The packaged compositor emitter has no original-dispatch scope.
            if (
                self.channel.receive(timeout_seconds=0.1, cancelled=self.cancelled)
                == REVEAL
            ):
                self.reveal()
            action = self.overlay.receive(timeout_seconds=0.1, cancelled=self.cancelled)
            if action is not None:
                value, when = action
                self.activity(value, scope=self._painted_scope, when=when)
            self.execute_confirmation()

    def _retire(self, primary):
        if self.retire_offer is not None:
            self.retire_offer()
        self.covered.clear()
        reason = primary.reason if primary else "stopped"
        fatal = bool(primary and primary.cleanup_failed) or reason == "cleanup_failed"
        if not fatal and reason == "cancelled" and self.cancelled():
            reason = "stopped"
        protocol_failure = None
        for source in (self.overlay, self.channel):
            try:
                source.stop()
            except CapabilityError as error:
                if reason == "stopped":
                    reason = error.reason
                if protocol_failure is None and error.reason in _PROTOCOL_FAILURES:
                    protocol_failure = error.reason
                fatal |= error.cleanup_failed or error.reason == "cleanup_failed"
            except Exception:
                if reason == "stopped":
                    reason = "cleanup_failed"
                fatal = True
        self._dismiss()
        self._painted_offer = None
        self._hide_at = self._sent = self._pending = None
        self._painted_video = None
        self._painted_scope = None
        # A bad residual frame blocks an otherwise safe retry. It must not
        # replace the primary diagnosis when retirement itself is uncertain.
        if (
            not fatal
            and protocol_failure is not None
            and reason not in _PROTOCOL_FAILURES
        ):
            reason = protocol_failure
        if (
            fatal
            and primary is not None
            and primary.primary_reason not in (None, "cancelled")
        ):
            reason = primary.primary_reason
        return reason, fatal
