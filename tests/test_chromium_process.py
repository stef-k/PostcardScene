"""Chromium process-group retirement independent of CDP."""

import sys
import time
from pathlib import Path

import pytest

from postcardscene.graphics.chromium import ChromiumError
from postcardscene.graphics.chromium._launch import OwnedProcess


def test_crashed_group_leader_does_not_abandon_child(tmp_path):
    child_pid = tmp_path / "child"
    script = (
        "import os, signal, time\n"
        "pid = os.fork()\n"
        "if pid:\n"
        f" open({str(child_pid)!r}, 'w').write(str(pid))\n"
        " os._exit(1)\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "time.sleep(30)\n"
    )
    process = OwnedProcess([sys.executable, "-c", script], {})
    try:
        deadline = time.monotonic() + 3
        while not child_pid.exists() or not process.exited():
            assert time.monotonic() < deadline
            time.sleep(0.01)
        pid = int(child_pid.read_text())
        process.stop()
        deadline = time.monotonic() + 1
        while Path(f"/proc/{pid}/stat").exists():
            state = Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0]
            if state == "Z":
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        process.stop()
    finally:
        process.stop()


def test_externally_reaped_launcher_never_confirms_group_cleanup():
    process = OwnedProcess([sys.executable, "-c", "pass"], {})
    # Simulate another reaper taking the leader while descendants may still run.
    process._child.wait(timeout=2)
    for _ in range(2):
        with pytest.raises(ChromiumError, match="^cleanup_failed$"):
            process.stop()
