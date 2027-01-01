"""Real process/pipe failure and minimal native-window probe contracts."""

import os
import select
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from postcardscene.graphics._capability import CapabilityError, Deadline, HelperProcess
from postcardscene.graphics.control_protocol import ControlState
from postcardscene.graphics.mpv_probe import PROBE_FLAGS, MpvSurfaceProbe
from postcardscene.graphics.overlay import Overlay


@pytest.fixture
def session():
    return SimpleNamespace(
        inspect=lambda: SimpleNamespace(available=True),
        client_environment=lambda: {
            "WAYLAND_DISPLAY": "wayland-0",
            "GDK_BACKEND": "wayland",
        },
    )


@pytest.fixture
def helper(tmp_path):
    script = tmp_path / "helper.py"
    script.write_text(r"""import sys
print("ready", flush=True)
old = None
for line in sys.stdin:
    tag, _, command = line.strip().partition(" ")
    if command == "show":
        print(f"{tag} shown\n{tag} activity 4294966296\n{tag} activity 4294967196", flush=True)
    elif command == "hide":
        print(f"{tag} hidden", flush=True)
    elif '"seekable":true' in command:
        print(f"{old} seek_forward_10\nnext\n{tag} updated\n{tag} seek_back_10", flush=True)
    elif command.startswith("{"):
        print(f"{tag} updated\n{tag} toggle_pause", flush=True)
    old = tag
""")
    return script


@pytest.fixture
def overlay(session, helper, monkeypatch):
    import postcardscene.graphics.overlay as module

    actual = module.HelperProcess

    def launch(argv, environment):
        assert argv[0] == sys.executable
        assert argv[1].endswith("overlay_helper.py")
        assert environment == {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            **session.client_environment(),
        }
        return actual([sys.executable, str(helper)], environment)

    monkeypatch.setattr(module, "HelperProcess", launch)
    instance = Overlay(session, sys.executable)
    yield instance
    instance.stop()


def test_overlay_protocol_repeated_show_hide_action_and_cleanup(overlay, monkeypatch):
    # Receive 100 ms after Wayland's millisecond counter wraps.
    now = 2**32 + 100
    monkeypatch.setattr(
        "postcardscene.graphics.overlay.monotonic_ns", lambda: now * 1_000_000
    )
    overlay.start()
    pid = overlay._process.child.pid
    overlay.start()
    assert overlay._process.child.pid == pid
    for _ in range(2):
        overlay.show()
        assert overlay.visible
        assert overlay.receive() is None  # stale
        assert overlay.receive() == ("activity", (now - 200) / 1000)
        overlay.hide()
        assert not overlay.visible
    overlay.update(ControlState(enabled=True, visible=True, paused=True))
    assert overlay.visible
    assert overlay.receive() == ("toggle_pause", None)
    overlay.update(
        ControlState(enabled=True, visible=True, seekable=True),
        discard_video_actions=True,
    )
    assert overlay.receive() == ("seek_back_10", None)
    overlay.update(ControlState())
    assert not overlay.visible
    assert overlay.receive() == ("toggle_pause", None)
    assert overlay.receive(timeout_seconds=0.02) is None
    overlay.stop()
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not overlay.status.available


@pytest.mark.parametrize("retirement_blocked", [False, True])
def test_overlay_owns_child_during_pipe_setup(overlay, monkeypatch, retirement_blocked):
    child = None
    spawn, set_blocking, killpg = subprocess.Popen, os.set_blocking, os.killpg

    def observe_spawn(*args, **kwargs):
        nonlocal child
        child = spawn(*args, **kwargs)
        return child

    def fail_stdin_setup(fd, blocking):
        if child is not None and fd == child.stdin.fileno():
            # A well-formed readiness frame may beat the failed pipe setup.
            assert select.select([child.stdout], [], [], 1)[0]
            raise OSError("private startup failure")
        set_blocking(fd, blocking)

    def signal_group(group, sig):
        if retirement_blocked and group == child.pid:
            raise PermissionError
        killpg(group, sig)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", observe_spawn)
            patch.setattr(os, "set_blocking", fail_stdin_setup)
            patch.setattr(os, "killpg", signal_group)
            with pytest.raises(CapabilityError, match="^startup_failed$") as caught:
                overlay.start()
            assert caught.value.cleanup_failed == retirement_blocked
            if retirement_blocked:
                assert overlay._process.child is child
                with pytest.raises(CapabilityError, match="^startup_failed$") as retry:
                    overlay.start()
                assert retry.value.cleanup_failed
        overlay.stop()
        assert overlay._process is None and child.returncode is not None
        assert child.stdin.closed and child.stdout.closed
    finally:
        if child is not None and child.returncode is None and overlay._process is None:
            killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=2)
            child.stdin.close()
            child.stdout.close()


@pytest.mark.parametrize(
    "response, reason",
    [
        ("secret URL", "protocol_failed"),
        ("x" * 1024, "protocol_failed"),
        (None, "timeout"),
    ],
)
def test_overlay_bad_start_is_bounded_redacted_and_reaped(
    overlay, helper, response, reason
):
    helper.write_text(
        "import time\n"
        + (f"print({response!r}, flush=True)\n" if response else "")
        + "time.sleep(60)\n"
    )
    started = time.monotonic()
    with pytest.raises(CapabilityError, match=reason) as caught:
        overlay.start(timeout_seconds=0.1)
    assert str(caught.value) == reason
    assert time.monotonic() - started < 1.5
    assert overlay._process is None


def test_overlay_crash_cancel_and_unresponsive_command(overlay, helper):
    overlay.start()
    os.kill(overlay._process.child.pid, signal.SIGKILL)
    with pytest.raises(CapabilityError):
        overlay.show()
    assert overlay._process is None
    helper.write_text("import time\nprint('ready', flush=True)\ntime.sleep(60)\n")
    overlay.start()
    with pytest.raises(CapabilityError, match="timeout"):
        overlay.hide(timeout_seconds=0.05)
    with pytest.raises(CapabilityError, match="cancelled"):
        overlay.start(cancelled=lambda: True)
    assert overlay._process is None


@pytest.mark.parametrize(
    "operation, frame, reason",
    [
        pytest.param("receive", b"invalid\n", "protocol_failed", id="invalid"),
        pytest.param("receive", b"", "helper_exited", id="eof"),
        pytest.param("receive", b"invalid", "helper_exited", id="fragment"),
        pytest.param("receive", b"next\n", "helper_exited", id="dead-action"),
        pytest.param(
            "receive", b"next\ninvalid\n", "protocol_failed", id="action-before-invalid"
        ),
        pytest.param("receive", b"x" * 1024 + b"\n", "protocol_failed", id="oversize"),
        pytest.param("show", b"activity\ninvalid\n", "protocol_failed", id="send"),
        pytest.param("start", b"invalid\n", "protocol_failed", id="already-started"),
        pytest.param("show_epipe", b"invalid\n", "protocol_failed", id="epipe"),
        pytest.param("stop", b"invalid\n", "protocol_failed", id="retirement"),
    ],
)
def test_overlay_classifies_queued_frames_before_peer_loss(
    overlay, helper, monkeypatch, operation, frame, reason
):
    helper.write_text(
        "import sys\nprint('ready', flush=True)\n"
        f"sys.stdin.buffer.readline()\nsys.stdout.buffer.write({frame!r})\n"
    )
    overlay.start()
    process = overlay._process
    fd = process.child.stdin.fileno()
    write = os.write

    def exit_after_frame():
        write(fd, b"exit\n")
        # Wait for exit without reading the frame or reaping the pinned leader.
        with os.fdopen(os.pidfd_open(process.child.pid), "rb") as peer:
            assert select.select([peer], [], [], 1)[0]

    def exit_before_write(target, data):
        if target == fd:
            exit_after_frame()
        return write(target, data)

    with monkeypatch.context() as patch:
        if operation == "show_epipe":
            patch.setattr(os, "write", exit_before_write)
            call = overlay.show
        else:
            exit_after_frame()
            assert not overlay.status.available
            call = getattr(overlay, operation)
        with pytest.raises(CapabilityError, match=f"^{reason}$") as failure:
            call()
    assert not failure.value.cleanup_failed
    assert process.child.returncode == 0
    assert process.child.stdin.closed and process.reader.closed
    assert overlay._process is None


def test_overlay_never_releases_cached_action_from_a_dead_helper(overlay, helper):
    helper.write_text(
        "import sys\nprint('ready', flush=True)\n"
        "tag, _ = sys.stdin.readline().split()\n"
        "print(f'next\\n{tag} shown', flush=True)\nsys.stdin.readline()\n"
    )
    overlay.start()
    overlay.show()
    process = overlay._process
    with os.fdopen(os.pidfd_open(process.child.pid), "rb") as peer:
        os.write(process.child.stdin.fileno(), b"exit\n")
        assert select.select([peer], [], [], 1)[0]
    with pytest.raises(CapabilityError, match="^helper_exited$"):
        overlay.receive()
    assert overlay._process is None


def test_overlay_recognizes_pipe_eof_before_the_helper_exits(overlay, helper):
    helper.write_text(
        "import os, sys, time\nprint('ready', flush=True)\n"
        "sys.stdin.readline()\nos.write(1, b'next\\ninvalid\\n')\n"
        "os.close(1)\ntime.sleep(60)\n"
    )
    overlay.start()
    process = overlay._process
    process.child.stdin.write(b"close\n")
    poll = select.poll()
    poll.register(process.reader, select.POLLHUP)
    assert poll.poll(1000) and not process.exited()
    with pytest.raises(CapabilityError, match="^protocol_failed$"):
        overlay.receive()
    assert process.child.returncode is not None and overlay._process is None


def test_overlay_does_not_accept_an_unsolicited_reply_for_the_next_command(
    overlay, helper
):
    helper.write_text(
        "import sys\nprint('ready', flush=True)\n"
        "sys.stdin.readline()\nprint('0000000000000001 shown', flush=True)\n"
        "sys.stdin.readline()\n"
    )
    overlay.start()
    peer = overlay._process
    peer.child.stdin.write(b"unsolicited\n")
    assert select.select([peer.reader], [], [], 1)[0]
    with pytest.raises(CapabilityError, match="^protocol_failed$"):
        overlay.show()
    assert overlay._process is None


def test_overlay_rejects_predicted_reply_written_before_request(
    overlay, helper, monkeypatch
):
    helper.write_text(
        "import sys\nprint('ready', flush=True)\n"
        "tag, command = sys.stdin.readline().split()\n"
        "assert command == 'show'\n"
        "print(f'{tag} shown', flush=True)\n"
        "assert sys.stdin.readline() == 'emit-early\\n'\n"
        "prediction = (int(tag, 16) + 1) % (16 ** len(tag))\n"
        "print(f'{prediction:0{len(tag)}x} hidden', flush=True)\nsys.stdin.read()\n"
    )
    overlay.start()
    overlay.show()
    peer = overlay._process
    fd = peer.child.stdin.fileno()
    write = os.write

    def predict_after_drain(target, data):
        if target == fd:
            write(fd, b"emit-early\n")
            assert select.select([peer.reader], [], [], 1)[0]
        return write(target, data)

    monkeypatch.setattr(os, "write", predict_after_drain)
    with pytest.raises(CapabilityError, match="^protocol_failed$"):
        overlay.hide()
    assert not overlay.visible and overlay._process is None


def test_overlay_rejects_duplicate_reply_arriving_during_the_next_write(
    overlay, helper, monkeypatch
):
    helper.write_text(
        "import sys\nprint('ready', flush=True)\n"
        "line = sys.stdin.readline().strip()\n"
        "tag, sep, _ = line.partition(' ')\n"
        "reply = tag + sep + 'updated' if sep else 'updated'\n"
        "print(reply, flush=True)\n"
        "assert sys.stdin.readline() == 'duplicate\\n'\n"
        "print(reply, flush=True)\n"
        "sys.stdin.read()\n"
    )
    overlay.start()
    overlay.update(ControlState(enabled=True))
    peer = overlay._process
    fd = peer.child.stdin.fileno()
    write = os.write

    def duplicate_before_write(target, data):
        if target == fd:
            write(fd, b"duplicate\n")
            assert select.select([peer.reader], [], [], 1)[0]
        return write(target, data)

    monkeypatch.setattr(os, "write", duplicate_before_write)
    with pytest.raises(CapabilityError, match="^protocol_failed$"):
        overlay.update(ControlState(enabled=True, visible=True))
    assert not overlay.visible and overlay._process is None


@pytest.mark.parametrize(
    "reply_count, reason",
    [(1, "timeout"), (2, "protocol_failed")],
    ids=("late-expected-reply", "duplicate-reply"),
)
def test_retirement_validates_a_late_reply_in_its_original_phase(
    overlay, helper, reply_count, reason
):
    helper.write_text(
        "import signal, sys\n"
        "def term(*_):\n tag, _ = sys.stdin.readline().split()\n"
        f" for _ in range({reply_count}): print(f'{{tag}} shown', flush=True)\n"
        " sys.exit(0)\nsignal.signal(signal.SIGTERM, term)\n"
        "print('ready', flush=True)\nsignal.pause()\n"
    )
    overlay.start()
    with pytest.raises(CapabilityError, match=f"^{reason}$") as failure:
        overlay.show(timeout_seconds=0.05)
    assert not failure.value.cleanup_failed and overlay._process is None
    assert failure.value.primary_reason == ("timeout" if reply_count == 2 else None)


def test_overlay_retires_peer_lost_between_liveness_check_and_state_write(
    overlay, monkeypatch
):
    overlay.start()
    process = overlay._process
    fd = process.child.stdin.fileno()
    write = os.write

    def exit_before_write(target, data):
        if target == fd:
            # send() has already checked liveness. Wait for the peer to close
            # its pipes without reaping it, then let the real write hit EPIPE.
            os.kill(process.child.pid, signal.SIGKILL)
            assert select.select([process.reader], [], [], 1)[0]
            assert os.read(process.reader.fileno(), 1) == b""
        return write(target, data)

    with monkeypatch.context() as patch:
        patch.setattr(os, "write", exit_before_write)
        with pytest.raises(CapabilityError, match="^helper_exited$") as failure:
            overlay.update(ControlState(enabled=True))
    assert not failure.value.cleanup_failed
    assert process.child.returncode == -signal.SIGKILL
    assert process.child.stdin.closed and process.reader.closed
    assert overlay._process is None

    overlay.start()
    overlay.update(ControlState(enabled=True))
    assert overlay.status.available and not overlay.visible


TRACE = (
    " -> xdg_wm_base@4.get_xdg_surface(new id xdg_surface@9, wl_surface@8)\n"
    " -> xdg_surface@9.ack_configure(3)\n"
    " -> wl_surface@8.attach(wl_buffer@12, 0, 0)\n"
    " -> wl_surface@8.commit()\n"
)


def test_mpv_native_surface_readiness_and_group_cleanup(tmp_path, session, monkeypatch):
    import postcardscene.graphics.mpv_probe as module

    launcher = tmp_path / "mpv.py"
    launcher.write_text(
        f"import sys,time\nsys.stderr.write({TRACE!r})\nsys.stderr.flush()\ntime.sleep(60)\n"
    )
    actual = module.HelperProcess

    def launch(argv, environment, **kwargs):
        assert argv == [sys.executable, str(launcher), *PROBE_FLAGS]
        assert environment == {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "WAYLAND_DEBUG": "1",
            **session.client_environment(),
        }
        assert not any("ipc" in flag or "hwdec" in flag for flag in argv)
        return actual(argv, environment, **kwargs)

    monkeypatch.setattr(module, "HelperProcess", launch)
    probe = MpvSurfaceProbe(session, (sys.executable, str(launcher)))
    try:
        probe.ensure_started(timeout_seconds=1)
        assert probe.status.available
        pid = probe._process.child.pid
        probe.ensure_started()
        assert probe._process.child.pid == pid
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.02)
        with pytest.raises(CapabilityError, match="helper_exited"):
            probe.ensure_started()
        assert probe._process is None
    finally:
        probe.stop()


@pytest.mark.parametrize(
    "trace",
    [
        "",
        TRACE.replace("ack_configure", "configure"),
        TRACE.replace("wl_buffer@12", "nil"),
        TRACE.replace("wl_surface@8.commit", "wl_surface@99.commit"),
    ],
)
def test_mpv_process_alive_is_not_surface_ready(tmp_path, session, trace):
    script = tmp_path / "inert.py"
    script.write_text(
        f"import sys,time\nsys.stderr.write({trace!r})\nsys.stderr.flush()\ntime.sleep(60)\n"
    )
    probe = MpvSurfaceProbe(session, (sys.executable, str(script)))
    with pytest.raises(CapabilityError, match="timeout"):
        probe.ensure_started(timeout_seconds=0.1)
    assert probe._process is None


def test_pinned_group_kills_descendant_after_launcher_exits(tmp_path):
    script = tmp_path / "fork.py"
    script.write_text(
        "import os, signal, sys, time\n"
        "if os.fork():\n sys.stdin.readline()\n os._exit(0)\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print(os.getpid(), flush=True)\n"
        "time.sleep(60)\n"
    )
    process = HelperProcess([sys.executable, str(script)], {})
    try:
        process.prepare_pipes()
        child = int(process.line(Deadline(1)))
        # Pin both identities while live so a reaped descendant is still observable.
        with (
            os.fdopen(os.pidfd_open(process.child.pid), "rb") as launcher,
            os.fdopen(os.pidfd_open(child), "rb") as descendant,
        ):
            process.send("exit", Deadline(1))
            assert select.select([launcher], [], [], 1)[0]
            assert process.exited()
            assert not select.select([descendant], [], [], 0)[0]
            process.stop()
            assert select.select([descendant], [], [], 1)[0]
    finally:
        process.stop()


@pytest.mark.parametrize(
    "command", ["/usr/bin/mpv", (), ("relative",), ("/usr/bin/mpv", "--audio=yes")]
)
def test_invalid_probe_launcher(session, command):
    with pytest.raises(CapabilityError, match="invalid_spec"):
        MpvSurfaceProbe(session, command)


def test_failed_overlay_cleanup_preserves_primary_and_blocks_relaunch(
    overlay, helper, monkeypatch
):
    helper.write_text("import time\nprint('ready', flush=True)\ntime.sleep(60)\n")
    overlay.start()
    process = overlay._process

    def fail_stop():
        raise CapabilityError("cleanup_failed")

    with monkeypatch.context() as patch:
        patch.setattr(process, "retire", fail_stop)
        with pytest.raises(CapabilityError, match="timeout") as caught:
            overlay.show(timeout_seconds=0.05)
        assert caught.value.cleanup_failed
        assert overlay._process is process
        with pytest.raises(CapabilityError, match="^timeout$") as restart:
            overlay.start()
        assert restart.value.cleanup_failed
        with pytest.raises(CapabilityError, match="^timeout$") as repeated_stop:
            overlay.stop()
        assert repeated_stop.value.cleanup_failed
        assert overlay.status.reason == "timeout"
        assert overlay._process is process
    overlay.stop()
    assert overlay._process is None


def test_overlay_never_replaces_a_helper_whose_group_pin_was_lost(
    overlay, helper, monkeypatch
):
    helper.write_text("import sys\nprint('ready', flush=True)\nsys.stdin.readline()\n")
    overlay.start()
    process = overlay._process
    process.child.stdin.write(b"exit\n")
    process.child.wait(timeout=1)  # Deliberately reap outside the process owner.
    signals = []
    monkeypatch.setattr(os, "killpg", lambda *args: signals.append(args))
    try:
        with pytest.raises(CapabilityError, match="^cleanup_failed$") as lost:
            overlay.receive()
        assert lost.value.cleanup_failed
        with pytest.raises(CapabilityError, match="^cleanup_failed$"):
            overlay.start()
        assert overlay._process is process and not signals
    finally:
        # This controlled fixture has no descendant; do not signal its old PGID.
        process.close_pipes()
        overlay._process = None


def test_unavailable_session_and_missing_helper_are_typed(session):
    overlay = Overlay(session, "/missing-postcardscene-system-python")
    with pytest.raises(CapabilityError, match="startup_failed"):
        overlay.start()
    session.inspect = lambda: SimpleNamespace(available=False)
    with pytest.raises(CapabilityError, match="session_unavailable"):
        overlay.start()
    probe = MpvSurfaceProbe(session, ("/missing-mpv",))
    with pytest.raises(CapabilityError, match="session_unavailable"):
        probe.ensure_started()
    assert overlay._process is None and probe._process is None
