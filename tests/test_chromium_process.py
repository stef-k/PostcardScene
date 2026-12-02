"""Chromium process-group retirement independent of CDP."""

import sys
import time
from pathlib import Path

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
