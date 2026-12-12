"""Managed provisioning at the Linux ioctl and live panel ownership seams."""

import errno
import struct
import sys
from threading import Event
from types import SimpleNamespace

import pytest
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply

from postcardscene.power import CecBackend, DdcBackend, Kind, Reason, SignalBackend
from postcardscene.power import _cec_host as host
from postcardscene.power import _cec_managed as managed
from postcardscene.power._types import PowerError
from postcardscene.runtime import panel


@pytest.fixture
def kernel(tmp_path, monkeypatch):
    drm, cec = tmp_path / "drm", tmp_path / "cec"
    drm.mkdir()
    cec.mkdir()
    (drm / "card5-HDMI-A-2").mkdir()
    (drm / "card5-HDMI-A-2" / "connector_id").write_text("56\n")
    adapters, writes, reservations = {}, [], []

    def add(number, **changes):
        sysfs = cec / f"cec{number}"
        sysfs.mkdir()
        (sysfs / "dev").write_text(f"241:{number}\n")
        values = {
            "identity": (1, 5, 56),
            "caps": 0x106,
            "physical": 0x3000,
            "count": 0,
            "mask": 0,
            "address": 0xFF,
            "role": 0,
            "mode": 0,
            "competing_mode": 0,
            "after_last_read": None,
            "on_exclusive": {},
            "after": {},
        }
        values.update(changes)
        adapter = SimpleNamespace(**values)
        adapters[number] = adapter
        return adapter

    def open_node(stack, name, dev):
        return int(name[3:])

    def ioctl(fd, request, payload):
        adapter = adapters[fd]
        if request == 0xC04C6100:
            return struct.pack("=64xIII", 1, adapter.caps, 0)
        if request == 0x8044610A:
            return struct.pack("=III56x", *adapter.identity)
        if request == 0x80026101:
            return struct.pack("=H", adapter.physical)
        if request == 0x805C6103:
            state = bytearray(92)
            struct.pack_into(
                "=B3xHBB", state, 0, adapter.address, adapter.mask, 5, adapter.count
            )
            state[35] = adapter.role
            if adapter.mode and adapter.after_last_read:
                adapter.after_last_read()
                adapter.after_last_read = None
            return state
        if request == 0x40046109:
            (mode,) = struct.unpack("=I", payload)
            reservations.append(mode)
            assert mode and not mode & ~0x22  # No passthrough modes.
            if mode & adapter.competing_mode:
                if adapter.after_last_read:
                    adapter.after_last_read()
                raise OSError(errno.EBUSY, "Another handle owns this mode.")
            adapter.mode = mode
            vars(adapter).update(adapter.on_exclusive)
            return payload
        assert request == 0xC05C6104
        assert payload[:16] == struct.pack(
            "=4sHBBII", b"\xff" * 4, 0, 5, 1, 0xFFFFFFFF, 0
        )
        assert payload[31:36] == b"\x04\x00\x00\x00\x03"
        writes.append(fd)
        if adapter.after is None:
            raise OSError(errno.EBUSY, "Another owner configured it.")
        if adapter.physical == 0xFFFF:
            # With HPD lost, S_LOG_ADDRS stores the role without configuring
            # an address. The kernel busy check does not reject a pending role.
            adapter.count, adapter.role = payload[7], payload[35]
        else:
            vars(adapter).update(adapter.after)
        return payload

    monkeypatch.setattr(host, "DRM", drm)
    monkeypatch.setattr(host, "CEC", (cec,))
    monkeypatch.setattr(host, "_open_node", open_node)
    monkeypatch.setattr(host, "ioctl", ioctl)
    return SimpleNamespace(add=add, writes=writes, reservations=reservations, drm=drm)


def dispatch(action="claim", *, selector="-", stamp="-"):
    return host._dispatch("HDMI-A-2", selector, action, stamp)


def test_uses_card_and_connector_identity_and_verifies_actual_playback(kernel):
    kernel.add(0, identity=(1, 0, 56))
    chosen = kernel.add(7, after={"address": 8, "role": 3, "mask": 1 << 8, "count": 1})
    assert dispatch() == "ready"
    assert dispatch() == "ready"
    assert kernel.writes == [7]
    chosen.count, chosen.mask = 0, 0
    chosen.after["physical"] = 0x4000
    assert dispatch() == "unavailable"
    assert kernel.writes == [7, 7]


def test_ambiguous_route_and_selector_mismatch_never_write(kernel):
    kernel.add(7)
    with pytest.raises(host.Unavailable, match="unavailable"):
        dispatch(selector="/dev/cec0")
    kernel.add(0, caps=0x102)
    with pytest.raises(host.Unavailable, match="ambiguous"):
        dispatch(selector="/dev/cec7")
    duplicate = kernel.drm / "card0-HDMI-A-2"
    duplicate.mkdir()
    (duplicate / "connector_id").write_text("56")
    with pytest.raises(host.Unavailable, match="ambiguous"):
        dispatch()
    assert not kernel.writes


@pytest.mark.parametrize("changes", [{"physical": 0xFFFF}, {"caps": 0x102}])
def test_ineligible_route_never_writes(kernel, changes):
    kernel.add(7, **changes)
    with pytest.raises(host.Unavailable, match="unavailable"):
        dispatch()
    assert not kernel.writes


def test_does_not_replace_a_defined_role_or_retry_busy_ioctl(
    kernel, monkeypatch, capsys
):
    adapter = kernel.add(7, count=1, role=3, after=None)
    assert dispatch() == "unavailable"  # No mask yet, but kernel retains the role.
    adapter.mask, adapter.address = 1 << 4, 4
    assert dispatch() == "ready"
    assert not kernel.writes
    adapter.count = adapter.mask = 0
    monkeypatch.setattr(sys, "argv", ["helper", "HDMI-A-2", "-", "claim", "-"])
    monkeypatch.setattr(host.pwd, "getpwnam", lambda user: SimpleNamespace(pw_uid=1001))
    monkeypatch.setattr(host.os, "geteuid", lambda: 1002)
    assert host.main() == 2
    assert not kernel.writes
    monkeypatch.setattr(host.os, "geteuid", lambda: 1001)
    assert host.main() == 0
    assert capsys.readouterr().out == "managed-cec unavailable\n"
    assert kernel.writes == [7]


def test_rechecks_unclaimed_state_under_exclusive_guard(kernel):
    kernel.add(7, on_exclusive={"count": 1, "role": 3})
    assert dispatch() == "unavailable"
    assert not kernel.writes


@pytest.mark.parametrize("new_match", ["connector", "adapter"])
def test_rechecks_unique_route_under_exclusive_guard(kernel, monkeypatch, new_match):
    kernel.add(7)
    ioctl = host.ioctl

    def topology_changes_on_reservation(fd, request, payload):
        result = ioctl(fd, request, payload)
        if request == host.S_MODE:
            if new_match == "connector":
                duplicate = kernel.drm / "card6-HDMI-A-2"
                duplicate.mkdir()
                (duplicate / "connector_id").write_text("57\n")
            else:
                kernel.add(8)
        return result

    monkeypatch.setattr(host, "ioctl", topology_changes_on_reservation)
    assert dispatch() == "unavailable"
    assert kernel.reservations == [0x22]
    assert not kernel.writes


@pytest.mark.parametrize("competing_mode", [0x20, 0x02], ids=["follower", "initiator"])
def test_competing_owner_can_define_pending_audio_role_after_route_read(
    kernel, monkeypatch, capsys, competing_mode
):
    adapter = kernel.add(7, competing_mode=competing_mode)

    def foreign_role_after_hpd_loss():
        # The competing handle owns its exclusive mode independently. During
        # HPD loss its role write succeeds without allocating an address.
        adapter.physical = 0xFFFF
        adapter.count, adapter.role = 1, 4  # CEC_LOG_ADDR_TYPE_AUDIOSYSTEM

    adapter.after_last_read = foreign_role_after_hpd_loss
    monkeypatch.setattr(sys, "argv", ["helper", "HDMI-A-2", "-", "claim", "-"])
    monkeypatch.setattr(host.pwd, "getpwnam", lambda user: SimpleNamespace(pw_uid=1001))
    monkeypatch.setattr(host.os, "geteuid", lambda: 1001)
    assert host.main() == 0
    assert capsys.readouterr().out == "managed-cec unavailable\n"
    assert (adapter.physical, adapter.mask, adapter.count, adapter.role) == (
        0xFFFF,
        0,
        1,
        4,
    )
    assert not kernel.writes

    # When HDMI comes back, the foreign role may already be legitimately
    # claimed. The helper should accept this route without a reservation.
    adapter.physical, adapter.address, adapter.mask = 0x3000, 5, 1 << 5
    assert dispatch() == "ready"
    assert adapter.role == 4
    assert not kernel.writes
    assert kernel.reservations == [0x22]


def test_message_reopens_the_pinned_route_only_with_fresh_matching_evidence(
    kernel, monkeypatch
):
    adapter = kernel.add(7, address=8, mask=1 << 8, count=1, role=3)
    dispatched = []
    monkeypatch.setattr(
        host.os, "set_inheritable", lambda fd, value: dispatched.append(fd)
    )
    monkeypatch.setattr(host.os, "execv", lambda exe, args: dispatched.append(args))
    stamp = "cec7:5:56:12288:8"
    dispatch("wake", stamp=stamp)
    assert dispatched == [
        7,
        [
            "/usr/bin/cec-ctl",
            "--device",
            "/proc/self/fd/7",
            "--skip-info",
            "--show-raw",
            "--from",
            "8",
            "--to",
            "0",
            "--timeout",
            "1000",
            "--verbose",
            "--image-view-on",
        ],
    ]
    dispatched.clear()
    adapter.physical = 0x4000
    assert dispatch("status", stamp=stamp) == "unavailable"
    assert not dispatched


def coordinator(monkeypatch, cec, clock, *, choice="cec"):
    settings = SimpleNamespace(
        display_power_backend=choice,
        display_wake_delay_seconds=0,
        compatibility_handoff=0,
    )
    monkeypatch.setattr(panel, "get_display_power_settings", lambda db: settings)
    cec._managed._clock = clock
    return panel.PanelCoordinator(
        None,
        Event(),
        cec=cec,
        ddc=DdcBackend(),
        signal=SignalBackend(lambda: None),
        wait_for_operating=True,
        clock=clock,
    )


def test_existing_coordinator_recovers_after_kernel_grace_without_a_claim_storm(
    monkeypatch,
):
    now, status, calls = 0, b"unavailable", []
    cec = CecBackend(managed_connector="HDMI-A-2")
    worker = coordinator(monkeypatch, cec, lambda: now)

    def run(args, env, cancelled, *, program):
        action = args[2]
        calls.append(action)
        return b"managed-cec " + status + b"\n"

    monkeypatch.setattr(cec._command, "run", run)
    worker._tick()  # No HDMI and no operating intent must not stall startup.
    for now in range(1, 15):
        worker._tick()
    assert calls == ["claim"]
    now, status = 15, b"ready"
    worker._tick()  # Connected.
    now, status = 30, b"unavailable"
    worker._tick()  # Lost the address; grant the kernel time without a claim.
    now, status = 31, b"ready"
    worker._tick()  # Rapid reconnect must not trigger another attempt.
    now = 45
    worker._tick()  # Kernel reclaimed it.
    now, status = 60, b"unavailable"
    worker._tick()
    now, status = 75, b"pending"
    worker._tick()  # This time the lost role needed a new allocation.
    now, status = 90, b"ready"
    worker._tick()
    assert calls == ["claim", "claim", "check", "claim", "check", "claim", "claim"]
    assert worker.status.physical == "unknown"
    assert worker.status.active_backend is None


def test_pending_boot_claim_does_not_fall_through_auto_or_admit_playback(monkeypatch):
    cec = CecBackend(managed_connector="HDMI-A-2")
    now, report, calls = 0, b"", []
    worker = coordinator(monkeypatch, cec, lambda: now, choice="auto")
    stamp = b"cec7:5:56:12288:4"

    def run(args, env, cancelled, *, program):
        action = args[2]
        calls.append(action)
        if action in {"claim", "info"} and now == 0:
            return b"managed-cec pending\n"
        if action == "claim":
            return b"managed-cec ready\n"
        if action == "info":
            return b"route " + stamp + b"\n" + CEC_INFO
        assert args[3].encode() == stamp
        return {"status": report, "wake": CEC_ACK}[action]

    monkeypatch.setattr(cec._command, "run", run)
    request = worker.apply_operating(True)
    worker._tick()
    assert request.result() == panel.Outcome.DEGRADED
    assert worker.status.active_backend == Kind.CEC
    assert calls == ["claim", "info"]
    now, report = 15, cec_reply(0)
    worker._tick()
    assert calls == ["claim", "info", "claim", "info", "status"]
    assert worker.status.state == "ready"


def test_cancelled_helper_is_reaped_without_another_command(tmp_path, monkeypatch):
    started = tmp_path / "started"
    monkeypatch.setattr(
        managed,
        "PROGRAM",
        (
            sys.executable,
            "-c",
            f"open({str(started)!r},'w').close(); __import__('time').sleep(10)",
        ),
    )
    cec = CecBackend(managed_connector="HDMI-A-2")
    result = cec.reconcile_claim(started.exists)
    assert started.exists()
    assert result.reason == Reason.CANCELLED
    assert cec._command.process is None
    assert not cec._command.cleanup_failed


def test_uncertain_cleanup_stops_coordinator_before_power_or_fallback(monkeypatch):
    cec = CecBackend(managed_connector="HDMI-A-2")
    worker = coordinator(monkeypatch, cec, lambda: 0, choice="auto")
    calls = []

    def fail(args, env, cancelled, *, program):
        calls.append(args[2])
        raise PowerError(Reason.TIMEOUT, cleanup_failed=True)

    monkeypatch.setattr(cec._command, "run", fail)
    worker.apply_operating(True)
    worker._tick()
    worker._tick()
    assert worker.failure == "cleanup_failed"
    assert worker.stop_event.is_set()
    assert calls == ["claim"]
