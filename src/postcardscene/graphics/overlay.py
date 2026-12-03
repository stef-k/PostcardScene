"""Application-side overlay protocol; imports no GI or toolkit modules."""

from collections import deque
from pathlib import Path

from ._capability import (
    CapabilityError,
    CapabilityStatus,
    Deadline,
    HelperProcess,
    client_environment,
    command_words,
)
from .control_protocol import Action, ControlState


def _decode_action(line):
    if line not in {action.value.encode("ascii") for action in Action}:
        raise CapabilityError("protocol_failed")
    return line.decode("ascii")


class Overlay:
    def __init__(self, session, system_python):
        self.session = session
        self.command = command_words((system_python,))
        self._process = None
        self._reason = "stopped"
        self.visible = False
        self._events = deque(maxlen=16)

    @property
    def status(self):
        if self._reason == "ready" and self._process.exited():
            self.visible = False
            return CapabilityStatus(False, "helper_exited")
        return CapabilityStatus(self._reason == "ready", self._reason)

    def start(self, *, timeout_seconds=5, cancelled=None):
        deadline = Deadline(timeout_seconds, cancelled)
        try:
            deadline.check()
            environment = client_environment(self.session)
            if self._process is not None:
                if self._reason != "ready":
                    raise CapabilityError(self._reason)
                if self._process.exited():
                    self._raise_peer_loss(deadline)
                return
            self._process = HelperProcess(
                [*self.command, str(Path(__file__).with_name("overlay_helper.py"))],
                environment,
            )
            self._process.max_line_bytes = 1023
            self._expect(b"ready", deadline)
            self._reason = "ready"
        except CapabilityError as error:
            self._fail(error)

    def _expect(self, expected, deadline):
        while True:
            line = self._process.line(deadline)
            if line == expected:
                return
            self._events.append(_decode_action(line))

    def _raise_peer_loss(self, deadline):
        # No reply is outstanding. Check any queued actions without delivering
        # them or waiting for the peer. Exhausting the queue raises helper_exited.
        while True:
            _decode_action(self._process.line(deadline, queued_only=True))

    def _send(self, command, deadline):
        try:
            self._process.send(command, deadline)
        except CapabilityError as error:
            if error.reason == "helper_exited":
                self._raise_peer_loss(deadline)
            raise

    def _command(self, command, reply, *, timeout_seconds=2, cancelled=None):
        deadline = Deadline(timeout_seconds, cancelled)
        try:
            if self._reason != "ready":
                raise CapabilityError("unavailable")
            self._send(command, deadline)
            self._expect(reply, deadline)
        except CapabilityError as error:
            self._fail(error)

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
        if self._events:
            return self._events.popleft()
        try:
            if self._reason != "ready":
                raise CapabilityError("unavailable")
            line = self._process.line(Deadline(timeout_seconds, cancelled))
            return _decode_action(line)
        except CapabilityError as error:
            if error.reason == "timeout":
                return None
            self._fail(error)

    def stop(self):
        if self._process is not None:
            # Ask the helper to unmap/exit; TERM/KILL bounds a hung peer.
            try:
                self._process.send("stop", Deadline(0.1))
            except CapabilityError:
                pass
            self._process.stop()
            self._process = None
        self.visible = False
        self._events.clear()
        self._reason = "stopped"

    def _fail(self, error):
        try:
            self.stop()
        except CapabilityError:
            error.cleanup_failed = True
        self._reason = error.reason
        raise error from None
