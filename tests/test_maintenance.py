"""Attached-keyboard admission uses monotonic source timestamps, never text."""

import pytest
from test_install_preflight import FixtureHost, pf

from postcardscene.maintenance_input import F10, SECOND, Gesture

EDGES = [(42, 1), (54, 1), (F10, 1), (F10, 0), (F10, 1), (F10, 0), (54, 0), (42, 0)]


@pytest.mark.parametrize("installation", ["clean", "installed_managed"])
def test_input_helper_requires_separate_dynamic_identity(installation):
    host = FixtureHost()
    host.files["/etc/group"] = "root:x:0:\n"
    with pytest.raises(pf.Rejected, match="maintenance_identity"):
        pf.service_check(host, None, installation)
    host.files["/etc/group"] += "input:x:101:\n"
    host.files["/etc/passwd"] += "psc-maintenance:x:105:105::/:/bin/bash\n"
    with pytest.raises(pf.Rejected, match="maintenance_identity"):
        pf.service_check(host, None, installation)


def test_upgrade_rejects_masked_input_service():
    host = FixtureHost()
    unit = pf.services.MAINTENANCE_UNITS[1]
    host.overrides[
        (
            "/usr/bin/systemctl",
            "show",
            unit,
            "--no-pager",
            "--all",
            "--property=LoadState,ActiveState,UnitFileState",
        )
    ] = (0, "LoadState=masked\nActiveState=inactive\nUnitFileState=masked\n")
    with pytest.raises(pf.Rejected, match="maintenance_service"):
        pf.service_check(host, None, "installed_managed")


def test_two_complete_taps_and_releases_at_source_deadlines():
    gesture = Gesture()
    for i, ((key, value), seconds) in enumerate(
        zip(EDGES, [0, 2, 2, 3, 4, 5, 6, 7], strict=True)
    ):
        stamp = seconds * SECOND
        assert gesture.edge(key, value, stamp, stamp) == (i == 7)
        if value:
            assert not gesture.edge(key, 2, stamp, stamp)


def test_wrong_sequence_held_keys_delayed_input_and_timeout_require_reset():
    for gesture, edges, delay, timeout in [
        (Gesture([42]), EDGES, 0, 0),
        (Gesture(), EDGES[:4] + EDGES[-2:], 0, 0),
        (Gesture(), EDGES, 3 * SECOND, 0),
        (Gesture(), EDGES, 0, 4 * SECOND),
        (Gesture(), EDGES[:3] + EDGES[-2:], 0, 0),
    ]:
        for i, (key, value) in enumerate(edges):
            when = timeout if i >= 4 else 0
            assert not gesture.edge(key, value, when, when + delay)
