"""Controls own only transient chrome; commands remain serialized by playback."""

import os
import select
import signal
import socket
import sys
from concurrent.futures import Future
from dataclasses import replace
from threading import Event
from types import ModuleType, SimpleNamespace
from xml.etree import ElementTree

import pytest
from test_graphics_helpers import helper as helper
from test_graphics_helpers import overlay as overlay
from test_graphics_helpers import session as session

from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.control_protocol import (
    REQUEST_ID_WIDTH,
    Action,
    ControlState,
    buttons,
    decode_state,
)
from postcardscene.graphics.local_input import InputChannel
from postcardscene.graphics.overlay_helper import Commands, run
from postcardscene.runtime import Lifecycle, RuntimeHost, cli
from postcardscene.runtime import controls as controls_module
from postcardscene.runtime.controls import Controls, ControlsCleanupError
from postcardscene.runtime.presentation import ContentSnapshot, Outcome, PlaybackStatus


class Endpoint:
    def __init__(self):
        self.status = SimpleNamespace(available=True)
        self.states = []
        self.stopped = False
        self.started = Event()
        self.session = SimpleNamespace(inspect=lambda: SimpleNamespace(available=True))

    def start(self, **kwargs):
        self.started.set()

    def update(self, state, **kwargs):
        self.states.append(state)

    def receive(self, **kwargs):
        # Exercise cooperative waits without toolkit or compositor dependencies.
        if kwargs["cancelled"]():
            raise CapabilityError("cancelled")
        Event().wait(0.001)
        return None

    def stop(self):
        self.stopped = True


@pytest.fixture
def controls():
    submitted = []

    def submit(*command, video_ticket, scope):
        submitted.append(command)
        result = Future()
        result.set_result(Outcome.OK)
        return result

    playback = SimpleNamespace(
        status=PlaybackStatus(),
        submit_local=submit,
        scope=object(),
        ticket=None,
        saver=False,
    )
    playback.local_snapshot = lambda: (
        playback.status,
        playback.ticket,
        playback.scope,
        playback.saver,
    )
    clock = SimpleNamespace(now=0.0)
    instance = Controls(
        playback, Endpoint(), Endpoint(), Event(), clock=lambda: clock.now
    )
    return instance, clock, submitted


def test_visibility_activity_and_suppression_never_change_pause(controls):
    owner, clock, submitted = controls
    owner.playback.status = PlaybackStatus(paused=True, state="paused")
    owner.refresh()
    assert owner.overlay.states[-1] == ControlState(enabled=True)
    owner.activity("activity", scope=owner.playback.scope)
    owner.refresh()
    assert owner.overlay.states[-1].visible and owner.overlay.states[-1].paused
    clock.now = 4.9
    owner.refresh()
    assert len(owner.overlay.states) == 2
    clock.now = 5.0
    owner.refresh()
    assert not owner.overlay.states[-1].visible
    owner.activity("next", scope=owner.playback.scope)
    owner.refresh()
    assert submitted == [("next", None)]
    owner.playback.status = replace(
        owner.playback.status, reason="unavailable", output_suppressed=True
    )
    owner.refresh()
    assert owner.overlay.states[-1] == ControlState()
    owner.activity("next", scope=owner.playback.scope)
    assert submitted == [("next", None)]
    owner.playback.status = replace(
        owner.playback.status, reason="ready", output_suppressed=False
    )
    owner.refresh()
    assert owner.overlay.states[-1] == ControlState(enabled=True)


def test_actions_capabilities_and_bounded_feedback(controls):
    owner, _, submitted = controls
    owner.refresh()
    for action in Action:
        owner.activity(action, scope=owner.playback.scope)
    assert submitted == [("previous", None), ("toggle_pause", None), ("next", None)]
    video = ContentSnapshot(seekable=True, audio_available=True, muted=True, volume=95)
    owner.playback.status = PlaybackStatus(kind="video", video=video)
    owner.playback.ticket = object()
    owner.refresh()
    for action in (
        Action.SEEK_BACK,
        Action.SEEK_FORWARD,
        Action.TOGGLE_MUTE,
        Action.VOLUME_DOWN,
        Action.VOLUME_UP,
    ):
        owner.activity(action, scope=owner.playback.scope)
    assert submitted[3:] == [
        ("seek_relative", -10),
        ("seek_relative", 10),
        ("unmute", None),
        ("set_volume", 85),
        ("set_volume", 100),
    ]
    owner.playback.status = PlaybackStatus(
        kind="video", video=ContentSnapshot(volume=0)
    )
    owner.refresh()
    owner.activity(Action.VOLUME_DOWN, scope=owner.playback.scope)
    owner.activity(Action.TOGGLE_MUTE, scope=owner.playback.scope)
    owner.activity(Action.VOLUME_UP, scope=owner.playback.scope)
    assert submitted[8:] == [("set_volume", 10)]
    pending = Future()
    owner.playback.submit_local = lambda *_, **_kwargs: pending
    owner.activity("next", scope=owner.playback.scope)
    owner.activity("previous", scope=owner.playback.scope)
    assert owner.feedback == Outcome.BUSY
    pending.set_result(Outcome.UNAVAILABLE)
    owner.refresh()
    assert owner.feedback == Outcome.UNAVAILABLE
    owner.playback.status = PlaybackStatus(
        kind="video", video=replace(video, ended=True)
    )
    owner.activity("seek_forward_10", scope=owner.playback.scope)
    assert owner.feedback == Outcome.UNAVAILABLE
    with pytest.raises(ValueError):
        owner.activity("https://secret", scope=owner.playback.scope)


def test_queued_overlay_seek_cannot_target_the_next_video(controls):
    owner, _, submitted = controls
    owner.playback.status = PlaybackStatus(
        kind="video", video=ContentSnapshot(seekable=True)
    )
    ticket = object()
    owner.playback.local_snapshot = lambda: (
        owner.playback.status,
        ticket,
        owner.playback.scope,
        False,
    )
    owner.refresh()
    owner.activity("activity", scope=owner.playback.scope)
    owner.refresh()
    old_paint = owner.overlay.states[-1]
    compositor_turns = iter((False, True))

    def receive_compositor(**_):
        nonlocal ticket
        if next(compositor_turns):
            raise CapabilityError("cancelled")
        ticket = object()

    owner.channel.receive = receive_compositor
    owner.overlay.receive = lambda **_: ("seek_forward_10", None)
    with pytest.raises(CapabilityError, match="cancelled"):
        owner._serve()
    assert not submitted
    assert owner.overlay.states[-2:] == [old_paint, old_paint]
    owner.activity("seek_forward_10", scope=owner.playback.scope)
    assert submitted == [("seek_relative", 10)]


def test_progress_refresh_does_not_extend_visibility(controls):
    owner, clock, _ = controls
    owner.playback.status = PlaybackStatus(
        kind="video", video=ContentSnapshot(seekable=True)
    )
    owner.refresh()
    owner.activity("activity", scope=owner.playback.scope)
    owner.refresh()
    for now in (1, 3, 5):
        clock.now = now
        owner.playback.status = replace(
            owner.playback.status,
            video=ContentSnapshot(seekable=True, position_seconds=now),
        )
        owner.refresh()
    assert not owner.overlay.states[-1].visible
    assert len(owner.overlay.states) == 3


def test_coordinator_shutdown_and_degraded_vs_uncertain_cleanup(controls):
    owner, _, _ = controls
    owner.start()
    assert owner.channel.started.wait(1)
    owner.join()
    assert owner.overlay.stopped and owner.channel.stopped
    assert owner.status.reason == "stopped" and not owner.stop_event.is_set()

    for uncertain in (False, True):
        overlay, channel = Endpoint(), Endpoint()

        def fail(**kwargs):
            error = CapabilityError("protocol_failed")
            error.cleanup_failed = uncertain
            raise error

        overlay.start = fail
        instance = Controls(owner.playback, overlay, channel, Event())
        instance.start()
        instance.thread.join(1)
        assert not instance.thread.is_alive()
        assert overlay.stopped and channel.stopped
        assert instance.stop_event.is_set() == uncertain
        assert instance.failure == ("cleanup_failed" if uncertain else None)
        assert instance.status.reason == "protocol_failed"


def test_verification_failure_blocks_retry_and_preserves_peer_loss(controls):
    owner, _, _ = controls
    starts = []

    def fail_start(**kwargs):
        starts.append(True)
        raise CapabilityError("helper_exited")

    def unverified():
        raise CapabilityError("cleanup_failed")

    owner.overlay.start = fail_start
    owner.overlay.stop = unverified
    owner.start()
    owner.thread.join(1)
    assert not owner.thread.is_alive()
    with pytest.raises(
        RuntimeError, match=r"^Controls cleanup_failed \(primary: helper_exited\)$"
    ):
        owner.join()
    assert len(starts) == 1 and owner.channel.stopped
    assert owner.stop_event.is_set() and owner.status.reason == "helper_exited"


def test_cleanup_exception_is_fatal_even_after_normal_cancellation(controls):
    owner, _, _ = controls

    def fail():
        raise OSError("private path")

    owner.overlay.stop = fail
    owner.start()
    assert owner.channel.started.wait(1)
    with pytest.raises(RuntimeError, match="^Controls cleanup_failed$"):
        owner.join()
    assert owner.channel.stopped and owner.stop_event.is_set()


@pytest.mark.parametrize("source", ["overlay", "local_input"])
@pytest.mark.parametrize("malformed", [False, True])
def test_wayland_loss_classifies_pending_input_before_controls_recovery(
    overlay, helper, session, tmp_path, monkeypatch, source, malformed
):
    frame = b"next\ninvalid\n" if malformed else b"next\n"
    helper.write_text(
        "import os, sys\nprint('ready', flush=True)\n"
        "for line in sys.stdin.buffer:\n"
        f" if line == b'lose\\n': os.write(1, {frame!r})\n"
        " else: print(line.split()[0].decode('ascii') + ' updated', flush=True)\n"
    )
    wayland = Event()
    wayland.set()
    session.inspect = lambda: SimpleNamespace(available=wayland.is_set())
    session.control_directory = tmp_path
    session.validate_control_directory = lambda: None
    channel = InputChannel(session)
    starts = []
    retired, restarted = Event(), Event()
    start, stop = channel.start, channel.stop

    def start_input():
        start()
        starts.append(overlay._process)
        if len(starts) == 2:
            restarted.set()

    def stop_input():
        try:
            stop()
        finally:
            retired.set()

    monkeypatch.setattr(channel, "start", start_input)
    monkeypatch.setattr(channel, "stop", stop_input)
    ticks = iter((0, 2))

    def advance_to_health_check():
        tick = next(ticks, 2)
        if tick == 2 and len(starts) == 1 and wayland.is_set():
            if source == "overlay":
                peer = starts[0]
                os.write(peer.child.stdin.fileno(), b"lose\n")
                assert select.select([peer.reader], [], [], 1)[0]
            else:
                with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                    sender.sendto(b"next", str(channel.path))
                    if malformed:
                        sender.sendto(b"invalid", str(channel.path))
            wayland.clear()
        return tick

    monkeypatch.setattr(controls_module, "monotonic", advance_to_health_check)
    submitted = []
    playback = SimpleNamespace(
        status=PlaybackStatus(), submit=lambda *command: submitted.append(command)
    )
    owner = Controls(playback, overlay, channel, Event())
    owner.start()
    try:
        assert retired.wait(2)
        assert not channel.path.exists()
        assert starts[0].child.returncode is not None
        assert starts[0].reader.closed and starts[0].child.stdin.closed
        wayland.set()
        if malformed:
            owner.thread.join(1)
            assert not owner.thread.is_alive()
            assert len(starts) == 1
            assert owner.status.reason == "protocol_failed"
        else:
            assert restarted.wait(2)
            assert starts[1] is not starts[0]
            assert owner.thread.is_alive() and not overlay.visible
        assert not submitted and not owner.stop_event.is_set()
    finally:
        owner.join()


def test_controls_fatal_reason_survives_later_host_cleanup(
    controls, monkeypatch, capsys
):
    owner, _, _ = controls
    host = RuntimeHost()
    owner.stop_event = host.stop_event
    host.controls = owner

    def fail_start(**kwargs):
        raise CapabilityError("helper_exited")

    def fail_overlay_cleanup():
        raise CapabilityError("cleanup_failed")

    def fail_playback_cleanup():
        raise RuntimeError("private playback path")

    owner.overlay.start = fail_start
    owner.overlay.stop = fail_overlay_cleanup
    host.playback_worker = SimpleNamespace(
        start=lambda: None, join=fail_playback_cleanup
    )
    failures = []

    def serve():
        try:
            host.run()
        except Exception as error:
            failures.append(error)
            raise

    monkeypatch.setattr(cli, "_serve", serve)
    assert cli.main() == 1
    assert host.status.state == Lifecycle.ERROR and owner.channel.stopped
    assert owner.status.reason == "helper_exited"
    log = capsys.readouterr().err
    assert "helper_exited" in log and "cleanup_failed" in log
    assert "private playback path" not in log
    (failure,) = failures
    assert isinstance(failure, ControlsCleanupError)
    assert failure.reason == "helper_exited"


@pytest.mark.parametrize("malformed", [False, True])
def test_compositor_input_cannot_dispatch_after_overlay_exit(
    overlay, session, tmp_path, monkeypatch, malformed
):
    session.control_directory = tmp_path
    session.validate_control_directory = lambda: None
    tmp_path.chmod(0o700)
    channel = InputChannel(session)
    receive = channel.receive

    def receive_across_exit(**kwargs):
        process = overlay._process
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"next", str(channel.path))
            if malformed:
                sender.sendto(b"invalid", str(channel.path))
        action = receive(**kwargs)
        assert action == "next"
        with os.fdopen(os.pidfd_open(process.child.pid), "rb") as peer:
            os.kill(process.child.pid, signal.SIGKILL)
            assert select.select([peer], [], [], 1)[0]
        return action

    monkeypatch.setattr(channel, "receive", receive_across_exit)
    submitted = []
    playback = SimpleNamespace(
        status=PlaybackStatus(),
        submit_local=lambda *cmd, **kwargs: submitted.append(cmd),
    )
    scope = object()
    playback.local_snapshot = lambda: (playback.status, None, scope, False)
    owner = Controls(playback, overlay, channel, Event())
    assert owner._attempt() is not malformed
    assert not submitted
    assert owner.status.reason == ("protocol_failed" if malformed else "helper_exited")
    assert not owner.stop_event.is_set() and not channel.path.exists()


def test_closed_state_and_stream_framing():
    state = ControlState(
        enabled=True,
        visible=True,
        paused=True,
        seekable=True,
        audio=True,
        muted=False,
        volume=100,
    )
    encoded = state.encode().encode("ascii")
    assert len(encoded) < 1024 and decode_state(encoded) == state
    for invalid in (
        b"x" * 1024,
        b'{"url":"https://secret"}',
        b"[]",
        encoded.replace(b"100", b"true"),
        encoded.replace(b"100", b"101"),
        encoded.replace(b"false", b'"secret"'),
        b'{"enabled":true,' + encoded[1:],
    ):
        with pytest.raises(ValueError, match="^invalid_state$"):
            decode_state(invalid)
    panel = SimpleNamespace(
        state=ControlState(), update=lambda value, _tag: setattr(panel, "state", value)
    )
    frames = []
    tag1, tag2 = "a" * REQUEST_ID_WIDTH, "b" * REQUEST_ID_WIDTH
    parser = Commands(panel, lambda: frames.append(panel.state), frames.append)
    command = tag1.encode() + b" " + encoded
    assert parser.feed(command[:20])
    assert not frames
    assert parser.feed(command[20:] + f"\n{tag2} hide\n".encode())
    assert frames == [
        state,
        f"{tag1} updated",
        replace(state, visible=False),
        f"{tag2} hidden",
    ]
    assert not panel.state.visible
    assert not parser.feed(b"x" * 1024)
    for invalid in (
        b"hide",
        b"raw-key",
        b"X" + b"0" * (REQUEST_ID_WIDTH - 1) + b" show",
    ):
        assert not Commands(panel, lambda: None, frames.append).feed(invalid + b"\n")
        assert not panel.state.visible and len(frames) == 4


def test_overlay_pins_both_gtk3_namespaces_before_import(monkeypatch):
    versions = {}
    gi = ModuleType("gi")
    gi.require_version = lambda namespace, version: versions.update(
        {namespace: version}
    )
    repository = ModuleType("gi.repository")

    def load(namespace):
        if namespace in {"Gtk", "Gdk", "GLib", "GtkLayerShell"}:
            assert versions == {"Gtk": "3.0", "Gdk": "3.0", "GtkLayerShell": "0.1"}
            return SimpleNamespace(is_supported=lambda: False)
        raise AttributeError(namespace)

    repository.__getattr__ = load
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setenv("GDK_BACKEND", "wayland")
    assert run() == 1  # Stops only at the intentionally unsupported fake display.


def test_button_vocabulary_and_fixed_production_mapping():
    assert buttons(ControlState()) == [
        (Action.PREVIOUS, "Previous"),
        (Action.TOGGLE_PAUSE, "Pause"),
        (Action.NEXT, "Next"),
    ]
    assert buttons(ControlState(paused=True))[1][1] == "Play"
    assert {a for a, _ in buttons(ControlState(seekable=True, audio=True))} == set(
        Action
    ) - {Action.ACTIVITY}
    assert buttons(ControlState(volume=0)) == buttons(ControlState()) + [
        (Action.VOLUME_UP, "Volume +10")
    ]
    tree = ElementTree.parse("src/postcardscene/graphics/labwc/rc.xml")
    bindings = {
        binding.get("key"): binding.find("action")
        for binding in tree.findall("./keyboard/keybind")
    }
    assert set(bindings) == {
        "W-Return",
        "Left",
        "Right",
        "space",
        "C-Left",
        "C-Right",
        "m",
        "Up",
        "Down",
    }
    assert all(
        action.attrib == {"name": "None"} and len(action) == 0
        for action in bindings.values()
    )


def test_trusted_controls_require_current_visible_offer_and_consume_once(controls):
    owner, clock, submitted = controls
    scope = owner.playback.scope
    owner.refresh()
    owner.reveal()
    owner.refresh()
    assert not owner.overlay.states[-1].visible
    actions = []
    offer = controls_module.ControlOffer()
    owner.offer = lambda: offer
    owner.confirm = lambda *args: actions.append(args)
    owner.refresh()
    owner.reveal()
    owner.activity("setup", scope=scope)
    owner.execute_confirmation()
    owner.refresh()
    panel = owner.overlay.states[-1]
    for state in ("playing", "presenting", "playing"):
        clock.now += 15
        owner.playback.status = PlaybackStatus(state=state, kind="image")
        owner.refresh()
        assert owner.overlay.states[-1] is panel and panel.keyboard and not actions
    owner.activity("return", scope=scope)
    owner.execute_confirmation()
    assert not actions
    owner.activity("setup", scope=scope)
    owner.activity("setup", scope=scope)
    owner.execute_confirmation()
    owner.execute_confirmation()
    assert actions == [("setup", offer, scope, None)]
    assert not submitted


@pytest.mark.parametrize("confirm_first", [False, True])
def test_late_reveal_requires_a_new_acknowledged_mapping(controls, confirm_first):
    owner, clock, _ = controls
    scope = owner.playback.scope
    offer = controls_module.ControlOffer()
    actions = []
    owner.offer = lambda: offer
    owner.confirm = lambda *args: actions.append(args)
    owner.refresh()
    owner.reveal()
    owner.refresh()
    original = owner.overlay.states[-1]
    clock.now += 30
    owner.playback.status = PlaybackStatus(state="presenting")
    owner.refresh()
    if confirm_first:
        owner.activity("setup", scope=scope)
    clock.now = controls_module.TRUSTED_HIDE_SECONDS
    owner.reveal()
    if not confirm_first:
        owner.activity("setup", scope=scope)
    owner.execute_confirmation()
    assert not actions
    owner.refresh()
    assert owner.overlay.states[-2:] == [original, original]
    owner.activity("setup", scope=scope)
    owner.execute_confirmation()
    assert actions == [("setup", offer, scope, None)]


@pytest.mark.parametrize(
    "invalidate", ["visit", "scope", "sleep", "dismiss", "saver", "stop"]
)
def test_return_cannot_cross_retirement(controls, invalidate):
    owner, _, submitted = controls
    actions = []
    offer = controls_module.ControlOffer(setup=True, warning=True)
    owner.offer = lambda: offer
    owner.confirm = lambda *args: actions.append(args)
    owner.refresh()
    assert owner.overlay.states[-1].warning
    owner.activity("return", scope=owner.playback.scope)
    if invalidate == "visit":
        offer = replace(offer)
    elif invalidate == "scope":
        owner.playback.scope = object()
    elif invalidate == "sleep":
        owner.playback.status = PlaybackStatus(output_suppressed=True)
    elif invalidate == "dismiss":
        owner.activity("dismiss", scope=owner.playback.scope)
    elif invalidate == "saver":
        owner.playback.saver = True
    else:
        owner.stop_event.set()
    owner.execute_confirmation()
    assert not actions and not submitted


def test_trusted_frames_require_acknowledged_mapping(overlay, helper):
    helper.write_text(
        """import sys
print("ready", flush=True)
old = None
for line in sys.stdin:
    tag = line.split()[0]
    if old:
        print(f"{tag} return")
    print(f"{tag} updated", flush=True)
    if old:
        print(f"{old} return", flush=True)
        print(f"{tag} continue", flush=True)
    old = tag
"""
    )
    overlay.start()
    state = ControlState(enabled=True, visible=True, trusted="return")
    overlay.update(state)
    overlay.update(replace(state, warning=True))
    assert overlay.receive() is None
    assert overlay.receive() == ("continue", None)
    assert overlay.receive(timeout_seconds=0.02) is None
