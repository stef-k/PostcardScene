"""Scheduled CEC convergence at the real coordinator and fake host-tool boundary."""

import errno
import subprocess
import sys
from select import select
from threading import Event
from types import SimpleNamespace

import pytest
from test_power_backends import (
    CEC_ACK,
    CEC_INFO,
    CEC_WAKE,
    DDC_ONE,
    cec_reply,
    scripted,
)

from postcardscene.persistence import Database
from postcardscene.power import (
    CecBackend,
    DdcBackend,
    Kind,
    Reason,
    SignalBackend,
    State,
)
from postcardscene.power import _command as commands
from postcardscene.power._types import PowerError
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_display_power_settings

CEC_UNCLAIMED = CEC_INFO.replace(b"4 (Playback Device 1)", b"Not Allocated")


@pytest.fixture
def cec_panel(monkeypatch, tmp_path):
    cec = CecBackend("/dev/cec0")
    tv = SimpleNamespace(
        adapter=CEC_INFO,
        report=b"",
        tx=CEC_ACK,
        calls=[],
        interrupt=None,
        now=0,
        subprocess_output=None,
    )
    run_command = cec._command.run

    def run(args, environment, cancelled):
        if cancelled():
            raise PowerError(Reason.CANCELLED, not_launched=True)
        operation = args[-1]
        tv.calls.append(operation)
        if tv.interrupt is not None:
            tv.interrupt(operation, cancelled)
        output = {
            "/dev/cec0": tv.adapter,
            "--image-view-on": tv.tx,
            "--standby": b"",
            "--give-device-power-status": tv.report,
        }[operation]
        if tv.subprocess_output is not None:
            tv.subprocess_output.write_bytes(output)
            return run_command(args, environment, cancelled)
        return output

    monkeypatch.setattr(cec._command, "run", run)
    ddc, signal = DdcBackend(), SignalBackend(lambda: None)
    scripted(monkeypatch, ddc, [DDC_ONE, b"VCP D6 SNC x01\n", b"VCP D6 SNC x01\n"])
    scripted(monkeypatch, signal, [])
    db = Database(tmp_path / "panel.sqlite3")
    upgrade_database(db.path)
    set_display_power_settings(db, "auto", 5, 1800)
    worker = PanelCoordinator(
        db,
        Event(),
        cec=cec,
        ddc=ddc,
        signal=signal,
        wait_for_operating=True,
        clock=lambda: tv.now,
    )
    yield worker, tv, db
    db.engine.dispose()


@pytest.fixture
def cec_executable(cec_panel, monkeypatch, tmp_path):
    _, tv, _ = cec_panel
    tool = tmp_path / "cec-ctl"
    executed = tmp_path / "executed"
    hold_wake = tmp_path / "hold-wake"
    tv.subprocess_output = tmp_path / "stdout"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        f"with open({str(executed)!r}, 'a') as log:\n"
        "    print(sys.argv[-1], file=log)\n"
        f"os.write(1, open({str(tv.subprocess_output)!r}, 'rb').read())\n"
        f"if sys.argv[-1] == '--image-view-on' and os.path.exists({str(hold_wake)!r}):\n"
        "    time.sleep(10)\n"
    )
    tool.chmod(0o700)
    monkeypatch.setitem(commands.TOOLS, Kind.CEC, str(tool))
    return tool, executed, hold_wake


def test_scheduled_cec_wake_recovers_lost_route_before_using_on_report(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.calls.clear()
    tv.adapter, tv.report = CEC_UNCLAIMED, cec_reply(0)
    unsent = worker.apply_operating(True)
    worker._tick()
    assert unsent.result(0) == Outcome.DEGRADED
    assert tv.calls == ["/dev/cec0"]
    assert worker.status.physical == State.UNKNOWN
    assert not worker.release_if_ready(unsent, lambda: pytest.fail("unsent wake"))

    tv.adapter = CEC_INFO
    retry = worker.apply_operating(True)
    worker._tick()
    assert tv.calls[1:] == [
        "/dev/cec0",
        "--image-view-on",
        "--give-device-power-status",
    ]
    assert worker.status.reason == "wake_delay" and not retry.done()
    tv.now = 5
    worker._tick()
    assert retry.result(0) == Outcome.READY
    assert tv.calls.count("--image-view-on") == 1


@pytest.mark.parametrize("readback", ["verified", "missing", "superseded"])
def test_scheduled_wake_requires_current_on_to_enable_later_blind_standby(
    cec_panel, cec_executable, monkeypatch, readback
):
    worker, tv, _ = cec_panel
    _, executed, _ = cec_executable
    initial_sleep = worker.apply_operating(False)
    worker._tick()
    assert initial_sleep.result(0) == Outcome.DEGRADED
    assert worker.status.active_backend == Kind.CEC
    assert worker.status.physical == State.UNKNOWN

    active = worker.apply_operating(True)
    if readback != "missing":
        tv.report = cec_reply(0)
    if readback == "superseded":
        capture = commands._capture

        def capture_then_sleep(child, cancelled):
            raw = capture(child, cancelled)
            if child.args[-1] == "--give-device-power-status" and not active.done():
                worker.apply_operating(False)
                assert cancelled()
            return raw

        monkeypatch.setattr(commands, "_capture", capture_then_sleep)
    worker._tick()
    assert not worker.release_if_ready(active, lambda: pytest.fail("premature release"))
    if readback == "verified":
        assert worker.status.reason == "wake_delay"
        tv.now = 5
        worker._tick()
        assert active.result(0) == Outcome.READY
        assert worker.release_if_ready(active, lambda: None)
    else:
        assert active.result(0) == (
            Outcome.SUPERSEDED if readback == "superseded" else Outcome.DEGRADED
        )

    def report_off_after_standby(operation, _cancelled):
        if operation == "--standby":
            tv.report = cec_reply(1)

    tv.report = b""
    tv.interrupt = report_off_after_standby
    sleep = worker.apply_operating(False)
    worker._tick()
    expected = Outcome.READY if readback == "verified" else Outcome.DEGRADED
    assert sleep.result(0) == expected
    worker._tick()
    completed = executed.read_text().splitlines()
    assert completed.count("--image-view-on") == 1
    assert completed.count("--standby") == int(readback == "verified")


@pytest.mark.parametrize("keep_active", [True, False])
def test_scheduled_cec_wake_superseded_during_route_check(cec_panel, keep_active):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.calls.clear()
    first = worker.apply_operating(True)

    def supersede(operation, cancelled):
        assert operation == "/dev/cec0"
        tv.interrupt = None
        worker.apply_operating(keep_active)
        assert cancelled()

    tv.interrupt = supersede
    worker._tick()
    assert first.result(0) == Outcome.SUPERSEDED
    assert tv.calls == ["/dev/cec0"]

    tv.report = cec_reply(0 if keep_active else 1)
    worker._tick()
    assert tv.calls.count("--image-view-on") == int(keep_active)
    assert worker.status.reason == ("wake_delay" if keep_active else Reason.CONFIRMED)


def test_unsent_cec_wake_does_not_acquire_cross_backend_ownership(cec_panel):
    worker, tv, db = cec_panel
    tv.report = cec_reply(1)  # Already asleep. There has been no power command.
    worker.apply_operating(False)
    worker._tick()
    tv.adapter = CEC_UNCLAIMED
    worker.apply_operating(True)
    worker._tick()
    set_display_power_settings(db, "ddc", 5, 1800)
    active = worker.apply_operating(True)
    worker._tick()
    assert active.result(0) == Outcome.READY
    assert worker.status.active_backend == Kind.DDC
    assert "--image-view-on" not in tv.calls


MALFORMED_WAKE_RECORDS = {
    "missing-status": CEC_WAKE,
    "missing-lf": CEC_WAKE + b"\tTx, OK",
    "count-on-ok": CEC_WAKE + b"\tTx, OK (1)\n",
    "unknown-flag": CEC_WAKE + b"\tTx, OK, New Flag\n",
    "broken-count": CEC_WAKE + b"\tTx, OK, Not Acknowledged (garbled\n",
    "zero-count": CEC_WAKE + b"\tTx, OK, Not Acknowledged (0)\n",
    "noncanonical-count": CEC_WAKE + b"\tTx, OK, Not Acknowledged (01)\n",
    "overflow-count": CEC_WAKE + b"\tTx, OK, Not Acknowledged (256)\n",
    "out-of-order": CEC_WAKE + b"\tTx, OK, Error, Arbitration Lost\n",
    "duplicate-flag": CEC_WAKE + b"\tTx, OK, Not Acknowledged, Not Acknowledged\n",
    "contradiction": CEC_WAKE + b"\tTx, OK, Max Retries\n",
    "second-malformed-record": CEC_ACK + b"\tTx,\n",
    "isolated-ack": b"\tTx, OK\n",
    "standby-record": CEC_ACK.replace(
        b"IMAGE_VIEW_ON (0x04)", b"STANDBY (0x36)"
    ).replace(b"0x40 0x04 (@ )", b"0x40 0x36 (@6)"),
    "wrong-destination": CEC_ACK.replace(
        b"TV (4 to 0)", b"Audio System (4 to 5)"
    ).replace(b"0x40 0x04 (@ )", b"0x45 0x04 (E )"),
    "wrong-initiator": CEC_ACK.replace(
        b"Playback Device 1 to TV (4", b"Playback Device 2 to TV (8"
    ).replace(b"0x40 0x04 (@ )", b"0x80 0x04 (  )"),
    "mismatched-raw-opcode": CEC_ACK.replace(b"0x40 0x04 (@ )", b"0x40 0x36 (@6)"),
    "missing-sequence": CEC_ACK.replace(
        b"\tSequence: 1 Tx Timestamp: 1.000000s\n", b""
    ),
    "invalid-sequence": CEC_ACK.replace(b"Sequence: 1", b"Sequence: 0"),
    "zero-timestamp": CEC_ACK.replace(b"1.000000s", b"0.000000s"),
    "premature-ack": b"\tTx, OK\n" + CEC_WAKE,
    "extra-incomplete-record": CEC_ACK + CEC_WAKE,
}


@pytest.mark.parametrize(
    "record,reason",
    [
        pytest.param(
            CEC_WAKE + b"\tTx, Not Acknowledged (1)\n", Reason.TOOL_FAILED, id="nack"
        ),
        pytest.param(
            CEC_WAKE + b"\tTx, Timeout, Max Retries\n",
            Reason.TOOL_FAILED,
            id="timed-out-retries",
        ),
        *(
            pytest.param(record, Reason.MALFORMED, id=name)
            for name, record in MALFORMED_WAKE_RECORDS.items()
        ),
    ],
)
def test_cec_unsuccessful_transmission_cannot_converge_from_on_report(
    cec_panel, cec_executable, record, reason
):
    worker, tv, db = cec_panel
    _, executed, _ = cec_executable
    tv.report = cec_reply(1)  # No earlier Standby command acquired ownership.
    worker.apply_operating(False)
    worker._tick()
    tv.tx = record
    active = worker.apply_operating(True)
    worker._tick()
    attempted = worker.status

    tv.report = cec_reply(0)  # A later report cannot validate the previous send.
    worker._tick()
    tv.now = 5
    worker._tick()
    assert not worker.release_if_ready(active, lambda: pytest.fail("unconfirmed wake"))
    assert active.result(0) == Outcome.DEGRADED
    assert attempted.state == "degraded" and attempted.reason == reason

    set_display_power_settings(db, "ddc", 5, 1800)
    retry = worker.apply_operating(True)
    worker._tick()
    assert retry.result(0) == Outcome.DEGRADED
    assert worker.status.active_backend == Kind.CEC
    assert worker.status.physical == State.ON and worker.status.reason == reason
    assert not worker.release_if_ready(retry, lambda: pytest.fail("unconfirmed wake"))
    assert executed.read_text().splitlines().count("--image-view-on") == 1


@pytest.mark.parametrize("missing", [True, False], ids=["enoent", "eacces"])
def test_pre_exec_wake_rejection_is_retryable_on_the_same_route(
    cec_panel, cec_executable, missing
):
    worker, tv, _ = cec_panel
    tool, executed, _ = cec_executable
    tv.report = cec_reply(1)
    worker.apply_operating(False)
    worker._tick()

    def reject_wake(operation, _cancelled):
        if operation != "--image-view-on":
            return
        tv.interrupt = None
        if missing:
            tool.rename(tool.with_suffix(".offline"))
        else:
            tool.chmod(0o600)

    tv.interrupt = reject_wake
    tv.report = cec_reply(0)
    active = worker.apply_operating(True)
    worker._tick()
    assert active.result(0) == Outcome.DEGRADED
    assert worker.status.reason == (
        Reason.TOOL_MISSING if missing else Reason.TOOL_FAILED
    )
    assert "--image-view-on" not in executed.read_text().splitlines()
    assert not worker.release_if_ready(active, lambda: pytest.fail("unsent wake"))

    if missing:
        tool.with_suffix(".offline").rename(tool)
    else:
        tool.chmod(0o700)
    tv.tx = (
        CEC_WAKE.replace(b"1.000000s", b"0.000001s")
        + b"\tTx, OK, Arbitration Lost (1), Not Acknowledged (255), Error\n"
    )
    retry = worker.apply_operating(True)
    worker._tick()
    assert worker.status.reason == "wake_delay" and not retry.done()
    tv.now = 5
    worker._tick()
    assert retry.result(0) == Outcome.READY
    assert worker.release_if_ready(retry, lambda: None)
    assert executed.read_text().splitlines().count("--image-view-on") == 1


@pytest.mark.parametrize(
    "constructor_fault", [True, False], ids=["constructor", "capture"]
)
def test_real_cec_wake_fault_keeps_single_command_owner(
    cec_panel, cec_executable, monkeypatch, constructor_fault
):
    worker, tv, db = cec_panel
    _, executed, hold_wake = cec_executable
    tv.report = cec_reply(1)
    worker.apply_operating(False)
    worker._tick()
    tv.report = cec_reply(0)
    hold_wake.touch()
    children = []

    def fail_after_wake_execution(child):
        children.append(child)  # Retain the handle only for test cleanup.
        assert select([child.stdout], [], [], 2)[0]  # The child logged then wrote.
        assert executed.read_text().splitlines().count("--image-view-on") == 1
        assert child.poll() is None
        raise FileNotFoundError(errno.ENOENT, "parent-side failure", "/dev/null")

    class FaultingPopen(subprocess.Popen):
        def _execute_child(self, args, *rest, **kwargs):
            super()._execute_child(args, *rest, **kwargs)
            if args[-1] == "--image-view-on":
                fail_after_wake_execution(self)

    capture = commands._capture

    def faulting_capture(child, cancelled):
        if child.args[-1] == "--image-view-on":
            fail_after_wake_execution(child)
        return capture(child, cancelled)

    if constructor_fault:
        monkeypatch.setattr(commands.subprocess, "Popen", FaultingPopen)
    else:
        monkeypatch.setattr(commands, "_capture", faulting_capture)
    try:
        active = worker.apply_operating(True)
        worker._tick()
        assert not worker.release_if_ready(
            active, lambda: pytest.fail("unconfirmed wake")
        )
        calls_after_fault = executed.read_text()
        worker._tick()  # An unchanged Active pass may observe but must not replay.
        set_display_power_settings(db, "ddc", 0, 1800)
        retry = worker.apply_operating(True)
        worker._tick()
        assert worker.status.active_backend == Kind.CEC
        assert executed.read_text().splitlines().count("--image-view-on") == 1
        assert not worker.release_if_ready(
            retry, lambda: pytest.fail("unconfirmed wake")
        )
        if constructor_fault:
            assert worker.stop_event.is_set() and worker.failure == "cleanup_failed"
            assert retry.result(0) == Outcome.STOPPED
            assert executed.read_text() == calls_after_fault
        else:
            assert worker.failure is None and children[0].poll() is not None
            assert retry.result(0) == Outcome.DEGRADED
            assert worker.status.physical == State.ON
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)


@pytest.mark.parametrize(
    "interrupt_at", ["--image-view-on", "--give-device-power-status"]
)
def test_scheduled_cec_wake_deduplicates_interrupted_dispatched_command(
    cec_panel, interrupt_at
):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    first = worker.apply_operating(True)

    def supersede(operation, cancelled):
        if operation == interrupt_at:
            tv.interrupt = None
            worker.apply_operating(True)
            assert cancelled()
            raise PowerError(Reason.CANCELLED)

    tv.interrupt = supersede
    worker._tick()
    assert first.result(0) == Outcome.SUPERSEDED

    tv.report = cec_reply(0)
    worker._tick()
    acknowledged = interrupt_at == "--give-device-power-status"
    assert worker.status.reason == ("wake_delay" if acknowledged else Reason.CANCELLED)
    tv.now = 5
    worker._tick()
    assert worker.status.state == ("ready" if acknowledged else "degraded")
    assert tv.calls.count("--image-view-on") == 1


def test_cec_old_dispatch_cannot_consume_a_new_sleep_active_edge(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.report = cec_reply(0)
    old = worker.apply_operating(True)

    def supersede(operation, cancelled):
        if operation == "--image-view-on":
            tv.interrupt = None
            worker.apply_operating(False)
            worker.apply_operating(True)
            assert cancelled()
            raise PowerError(Reason.CANCELLED)

    tv.interrupt = supersede
    worker._tick()
    assert old.result(0) == Outcome.SUPERSEDED
    assert tv.calls.count("--image-view-on") == 1
    worker._tick()
    assert tv.calls.count("--image-view-on") == 2
    assert worker.status.reason == "wake_delay"


def test_completed_cec_wake_allows_status_driven_recovery_from_new_off(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.report = cec_reply(0)
    worker.apply_operating(True)
    worker._tick()
    tv.now = 5
    worker._tick()
    assert worker.status.state == "ready"
    worker._tick()
    assert tv.calls.count("--image-view-on") == 1

    tv.adapter = CEC_UNCLAIMED
    worker._tick()
    assert worker.status.state == "degraded"
    tv.adapter = CEC_INFO
    worker._tick()
    assert worker.status.state == "ready" and tv.calls.count("--image-view-on") == 1
    tv.report = cec_reply(1)
    worker._tick()
    assert tv.calls.count("--image-view-on") == 2
    assert worker.status.state == "degraded"
    tv.report = cec_reply(0)
    worker._tick()
    assert worker.status.reason == "wake_delay"
    tv.now = 10
    worker._tick()
    assert worker.status.state == "ready"
    assert tv.calls.count("--image-view-on") == 2
