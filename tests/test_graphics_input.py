"""Owner-only compositor input carries only the closed playback vocabulary."""

import os
import select
import socket
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

from postcardscene.graphics import WaylandSession
from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.control_protocol import Action
from postcardscene.graphics.local_input import InputChannel, emit, probe_keybinding


@pytest.fixture
def channel(tmp_path):
    tmp_path.chmod(0o700)
    instance = InputChannel(WaylandSession(tmp_path))
    instance.start()
    yield instance
    instance.stop()


def test_private_input_delivery_and_cancellation(channel):
    assert channel.path.stat().st_mode & 0o777 == 0o600
    for action in Action:
        emit(channel.session, action.value)
        assert channel.receive() == action.value
    assert channel.receive(timeout_seconds=0.01) is None
    with pytest.raises(CapabilityError, match="cancelled"):
        channel.receive(cancelled=lambda: True)
    channel.stop()
    assert not channel.path.exists()
    with pytest.raises(CapabilityError, match="input_unavailable"):
        emit(channel.session, "activity")


def test_input_rejects_unknown_oversized_and_foreign_socket(channel):
    with pytest.raises(CapabilityError, match="invalid_event"):
        emit(channel.session, "raw_key")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
        sender.sendto(b"activity" + b"x" * 100, str(channel.path))
    with pytest.raises(CapabilityError, match="protocol_failed"):
        channel.receive()
    contender = InputChannel(channel.session)
    with pytest.raises(CapabilityError, match="input_unavailable"):
        contender.start()
    assert channel.path.exists()
    emit(channel.session, "activity")
    assert channel.receive() == "activity"


def test_invalid_authority_and_symlink_not_adopted(tmp_path):
    tmp_path.chmod(0o755)
    channel = InputChannel(WaylandSession(tmp_path))
    with pytest.raises(CapabilityError, match="input_unavailable"):
        channel.start()
    tmp_path.chmod(0o700)
    target = tmp_path / "foreign"
    target.write_text("keep")
    channel.path.symlink_to(target)
    with pytest.raises(CapabilityError, match="input_unavailable"):
        channel.start()
    channel.stop()
    assert target.read_text() == "keep" and channel.path.is_symlink()


def test_only_dead_input_socket_is_reclaimed_after_sigkill(tmp_path):
    tmp_path.chmod(0o700)
    session = WaylandSession(tmp_path)
    replacement = InputChannel(session)
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import signal, sys
from pathlib import Path
from postcardscene.graphics import WaylandSession
from postcardscene.graphics.local_input import InputChannel

channel = InputChannel(WaylandSession(Path(sys.argv[1])))
channel.start()
print('ready', flush=True)
signal.pause()
""",
            str(tmp_path),
        ],
        stdout=subprocess.PIPE,
    ) as previous:
        try:
            assert select.select([previous.stdout], [], [], 3)[0]
            assert previous.stdout.readline() == b"ready\n"
            with pytest.raises(CapabilityError, match="input_unavailable"):
                replacement.start()
            assert replacement.path.exists()
        finally:
            previous.kill()
            previous.wait(timeout=3)
    assert replacement.path.exists()
    try:
        replacement.start()
        emit(session, "next")
        assert replacement.receive() == "next"
    finally:
        replacement.stop()
    assert not replacement.path.exists()


def test_input_start_keeps_primary_failure_when_retirement_is_unverified(
    tmp_path, monkeypatch
):
    tmp_path.chmod(0o700)
    channel = InputChannel(WaylandSession(tmp_path))

    def fail(*args, **kwargs):
        raise OSError("private path")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "chmod", fail)
            patch.setattr(os, "unlink", fail)
            with pytest.raises(CapabilityError, match="^input_unavailable$") as primary:
                channel.start()
            assert primary.value.cleanup_failed and not channel.status.available
            with pytest.raises(CapabilityError, match="^cleanup_failed$"):
                channel.start()
    finally:
        channel.stop()
    assert not channel.path.exists()


def test_successful_bind_without_inode_proof_latches_input_ownership(
    tmp_path, monkeypatch
):
    tmp_path.chmod(0o700)
    channel = InputChannel(WaylandSession(tmp_path))
    actual_endpoint = channel._endpoint

    def unverified_after_bind():
        actual_endpoint()
        raise OSError("private path")

    monkeypatch.setattr(channel, "_endpoint", unverified_after_bind)
    try:
        with pytest.raises(CapabilityError, match="^input_unavailable$") as caught:
            channel.start()
        assert caught.value.cleanup_failed and not channel.status.available
        assert channel.path.is_socket()
        with pytest.raises(CapabilityError, match="^cleanup_failed$"):
            channel.stop()
        assert channel._socket is None
        with pytest.raises(CapabilityError, match="^cleanup_failed$"):
            channel.start()
        contender = InputChannel(channel.session)
        try:
            with pytest.raises(CapabilityError, match="^input_unavailable$"):
                contender.start()
        finally:
            contender.stop()
        assert channel.path.is_socket()
    finally:
        # Release only the test's lock. The owner cannot adopt the unknown inode.
        if channel._directory is not None:
            os.close(channel._directory)


def test_input_bind_never_adopts_a_substituted_live_socket(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    channel = InputChannel(WaylandSession(tmp_path))
    taken = channel.path.with_name("displaced")
    bind = socket.socket.bind
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as foreign:
        foreign.settimeout(0.5)

        def substitute_at_bind(receiver, address):
            bind(receiver, address)
            channel.path.rename(taken)
            bind(foreign, str(channel.path))

        failure = None
        try:
            with monkeypatch.context() as patch:
                patch.setattr(socket.socket, "bind", substitute_at_bind)
                try:
                    channel.start()
                except CapabilityError as error:
                    failure = error
                    with pytest.raises(CapabilityError, match="^cleanup_failed$"):
                        channel.start()
                finally:
                    try:
                        channel.stop()
                    except CapabilityError:
                        pass
        finally:
            if channel._directory is not None:
                os.close(channel._directory)
        assert channel.path.is_socket(), "retirement unlinked the foreign receiver"
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"foreign", str(channel.path))
        assert foreign.recv(32) == b"foreign"
        assert failure is not None and failure.reason == "input_unavailable"
        assert failure.cleanup_failed and not channel.status.available


def test_input_bind_cannot_chmod_or_unlink_swap_after_identity_proof(
    tmp_path, monkeypatch
):
    tmp_path.chmod(0o700)
    channel = InputChannel(WaylandSession(tmp_path))
    removed = channel.path.with_name("displaced")
    chmod = os.chmod
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as foreign:

        def substitute_at_chmod(path, mode, **kwargs):
            channel.path.rename(removed)
            foreign.bind(str(channel.path))
            chmod(channel.path, 0o660)
            chmod(path, mode, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(os, "chmod", substitute_at_chmod)
            try:
                with pytest.raises(
                    CapabilityError, match="^input_unavailable$"
                ) as caught:
                    channel.start()
                assert caught.value.cleanup_failed and not channel.status.available
                assert channel.path.stat().st_mode & 0o777 == 0o660
                assert removed.stat().st_mode & 0o777 == 0o600
            finally:
                removed.replace(channel.path)
                channel.stop()


def test_reclaim_checks_the_pinned_socket_even_if_the_name_is_restored(
    tmp_path, monkeypatch
):
    tmp_path.chmod(0o700)
    contender = InputChannel(WaylandSession(tmp_path))
    dead_path, saved = tmp_path / "dead", tmp_path / "live"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as dead:
        dead.bind(str(dead_path))
    connect = socket.socket.connect
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as live:
        live.settimeout(0.5)
        live.bind(str(contender.path))

        def substitute_during_connect(probe, address):
            contender.path.rename(saved)
            dead_path.rename(contender.path)
            try:
                connect(probe, address)
            finally:
                contender.path.rename(dead_path)
                saved.rename(contender.path)

        with monkeypatch.context() as patch:
            patch.setattr(socket.socket, "connect", substitute_during_connect)
            try:
                with pytest.raises(
                    CapabilityError, match="^input_unavailable$"
                ) as caught:
                    contender.start()
                assert not caught.value.cleanup_failed
            finally:
                contender.stop()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"live", str(contender.path))
        assert live.recv(32) == b"live"


def test_input_retirement_leaves_a_replaced_path_untouched(channel):
    original = channel.path.with_name("original.sock")
    channel.path.rename(original)
    channel.path.write_text("foreign")
    try:
        with pytest.raises(CapabilityError, match="^cleanup_failed$") as caught:
            channel.stop()
        assert caught.value.cleanup_failed and not channel.status.available
        assert channel.path.read_text() == "foreign"
        with pytest.raises(CapabilityError, match="^cleanup_failed$"):
            channel.start()
    finally:
        original.replace(channel.path)
    channel.stop()
    assert not channel.path.exists()


def test_probe_binding_direct_fixed_helper_and_not_installed_in_production():
    path = Path("/opt/postcardscene/venv/bin/postcardscene-input-emitter")
    binding = ElementTree.fromstring(probe_keybinding(path))
    assert binding.attrib == {"key": "W-F12"}
    assert binding.find("action").attrib == {"name": "Execute"}
    assert binding.findtext("action/command") == f"{path} activity"
    trusted = ElementTree.fromstring(probe_keybinding(path, trusted=True))
    assert trusted.attrib == {"key": "F12", "onRelease": "yes"}
    assert trusted.findtext("action/command") == f"{path} reveal"
    production = ElementTree.parse("src/postcardscene/graphics/labwc/rc.xml")
    assert production.find("./keyboard/keybind[@key='F12']") is None
    assert production.find("./keyboard/keybind[@key='W-F12']") is None
    for unsafe in (
        Path("relative"),
        Path("/tmp/a;sh"),
        Path("/tmp/$HOME"),
        Path("/tmp/../bin/a"),
    ):
        with pytest.raises(CapabilityError, match="invalid_spec"):
            probe_keybinding(unsafe)
