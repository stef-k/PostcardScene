"""Application-side overlay protocol; imports no GI or toolkit modules."""

from collections import deque
from pathlib import Path
from secrets import token_hex
from time import monotonic_ns

from ._capability import (
    CapabilityError,
    CapabilityStatus,
    Deadline,
    HelperProcess,
    client_environment,
    command_words,
)
from .control_protocol import (
    MAX_MESSAGE_BYTES,
    POINTER_ENTER,
    POINTER_MOVE,
    REQUEST_NONCE_BYTES,
    REQUEST_SEQUENCE_WIDTH,
    VIDEO_ACTIONS,
    Action,
    ControlState,
    TrustedAction,
    valid_request_id,
)

_ACTIONS = frozenset(
    action.value.encode("ascii") for action in (*Action, *TrustedAction)
)
_EVENTS = _ACTIONS | {POINTER_ENTER.encode(), POINTER_MOVE.encode()}


def _decode_action(line):
    if line in _EVENTS:
        return None  # An action without its producing paint has no authority.
    tag, _, action = line.partition(b" ")
    action, timed, stamp = action.partition(b" ")
    if timed and (not stamp.isdigit() or len(stamp) > 10 or int(stamp) >= 2**32):
        raise CapabilityError("protocol_failed")
    if not valid_request_id(tag) or action not in _EVENTS:
        raise CapabilityError("protocol_failed")
    return tag, action.decode("ascii"), int(stamp) if timed else None


class Overlay:
    def __init__(self, session, system_python):
        self.session = session
        self.command = command_words((system_python,))
        self._process = None
        self._reason = "stopped"
        self.visible = False
        self._events = deque(maxlen=16)
        self._reply = None
        self._paint = None
        self._request_sequence = 0
        self._retirement_failure = None

    @property
    def status(self):
        if self._reason == "ready" and self._process.peer_lost():
            self.visible = False
            return CapabilityStatus(False, "helper_exited")
        return CapabilityStatus(self._reason == "ready", self._reason)

    def start(self, *, timeout_seconds=5, cancelled=None):
        deadline = Deadline(timeout_seconds, cancelled)
        if self._retirement_failure is not None:
            error = CapabilityError(self._retirement_failure)
            error.cleanup_failed = True
            raise error
        try:
            deadline.check()
            environment = client_environment(self.session)
            if self._process is not None:
                self._require_peer()
                return
            self._process = HelperProcess(
                [*self.command, str(Path(__file__).with_name("overlay_helper.py"))],
                environment,
            )
            # A ready frame may already be queued if pipe setup fails.
            self._reply = b"ready"
            self._request_sequence = 0
            self._process.max_line_bytes = MAX_MESSAGE_BYTES - 1
            self._process.prepare_pipes()
            self._expect_reply(deadline)
            self._reason = "ready"
        except CapabilityError as error:
            self._finish(error)

    def _parse_frame(self, line):
        if line == self._reply:
            self._reply = None
            return None
        return _decode_action(line)

    def _drain(self, deadline, *, keep_actions=False):
        while (line := self._process.line(deadline, queued_only=True)) is not None:
            action = self._parse_frame(line)
            if keep_actions and action is not None:
                self._events.append(action)

    def _expect_reply(self, deadline, *, discard_video_actions=False):
        while self._reply is not None:
            action = self._parse_frame(self._process.line(deadline))
            # A trusted confirmation must follow acknowledgement of its paint.
            if action is not None and action[1] not in tuple(TrustedAction):
                self._events.append(action)
        if discard_video_actions:
            # The helper applies state before its reply. Earlier validated
            # video actions belong to the old paint, not the new controls.
            self._events = deque(
                (event for event in self._events if event[1] not in VIDEO_ACTIONS),
                maxlen=self._events.maxlen,
            )
        self._drain(deadline, keep_actions=True)
        self._require_peer()

    def _require_peer(self):
        if self._process.peer_lost():
            raise CapabilityError("helper_exited")

    def _command(
        self,
        command,
        reply,
        *,
        timeout_seconds=2,
        cancelled=None,
        discard_video_actions=False,
    ):
        deadline = Deadline(timeout_seconds, cancelled)
        try:
            if self._reason != "ready":
                raise CapabilityError("unavailable")
            # Only a successful write arms this one-time challenge. A frame
            # queued after the drain cannot predict the challenge before delivery.
            self._drain(deadline, keep_actions=True)
            self._request_sequence += 1
            sequence = f"{self._request_sequence:0{REQUEST_SEQUENCE_WIDTH}x}"
            if len(sequence) != REQUEST_SEQUENCE_WIDTH:
                raise CapabilityError("protocol_failed")
            tag = sequence + token_hex(REQUEST_NONCE_BYTES)
            self._process.send(f"{tag} {command}", deadline)
            self._reply = tag.encode("ascii") + b" " + reply
            self._expect_reply(deadline, discard_video_actions=discard_video_actions)
            self._paint = tag.encode("ascii")
        except CapabilityError as error:
            self._finish(error)

    def update(self, state: ControlState, **kwargs):
        if not isinstance(state, ControlState):
            raise ValueError("invalid_state")
        self._command(state.encode(), b"updated", **kwargs)
        self.visible = state.visible

    def show(self, **kwargs):
        self._command("show", b"shown", **kwargs)
        self.visible = True

    def hide(self, **kwargs):
        self._command("hide", b"hidden", **kwargs)
        self.visible = False

    def receive(self, *, timeout_seconds=0.1, cancelled=None):
        try:
            if self._reason != "ready":
                raise CapabilityError("unavailable")
            deadline = Deadline(timeout_seconds, cancelled)
            deadline.check()
            action = (
                self._events.popleft()
                if self._events
                else self._parse_frame(self._process.line(deadline))
            )
            # A complete frame can survive its producer in either queue. Decode
            # it, but never release an action from a peer already known lost.
            self._require_peer()
            if action is None or action[0] != self._paint:
                return None
            _, value, stamp = action
            if stamp is None:
                return value, None
            # labwc sends wrapping monotonic milliseconds. Include pipe backlog
            # in the same one-second freshness bound as browser activity.
            now = monotonic_ns() // 1_000_000
            age = (now - stamp) % 2**32
            return (value, (now - age) / 1000) if age < 1000 else None
        except CapabilityError as error:
            if error.reason == "timeout":
                return None
            self._finish(error)

    def _queued_failure(self):
        # Spend the old graceful-stop budget validating without waiting for
        # input. Normally the retired group can no longer add bytes to the pipe.
        deadline = Deadline(0.1)
        try:
            self._drain(deadline)
        except CapabilityError as error:
            if error.reason == "helper_exited":
                return None
            if error.reason == "protocol_failed":
                return error
            return CapabilityError("protocol_unverified")

    def _retire(self, primary):
        process = self._process
        queued = None
        try:
            # TERM gives GTK its graceful unmap path. Verify even if the
            # leader exited before this call, and keep the pipe for validation.
            process.retire()
        except CapabilityError:
            uncertain = True
        else:
            uncertain = False
        if self._retirement_failure is None and (
            primary is None
            or primary.reason not in {"protocol_failed", "cleanup_failed"}
        ):
            queued = self._queued_failure()
        if not uncertain:
            try:
                process.close_pipes()
            except OSError:
                uncertain = True
            else:
                self._process = None
                self._reply = None
                self._paint = None
                self._retirement_failure = None
        if uncertain:
            if self._retirement_failure is None:
                first = primary or queued
                self._retirement_failure = first.reason if first else "cleanup_failed"
            primary = CapabilityError(self._retirement_failure)
            primary.cleanup_failed = True
            return primary
        if queued is not None and primary is not None:
            queued.primary_reason = primary.reason
        return queued or primary

    def _finish(self, error=None):
        self.visible = False
        self._events.clear()
        if self._process is not None:
            error = self._retire(error)
        self._reason = error.reason if error else "stopped"
        if error is not None:
            raise error from None

    def stop(self):
        self._finish()
