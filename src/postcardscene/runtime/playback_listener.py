"""Project only the playback owner's observations on the installed local socket."""

import logging
import re
from math import ceil
from time import monotonic

from postcardscene.playback_client import REQUEST, SOCKET_PATH, TIMEOUT, encode_layers
from postcardscene.runtime.private_listener import PrivateListener


def _sample(status, schedule):
    if status.output_suppressed:
        asleep = (
            schedule.state == "ready"
            and schedule.desired_active is False
            and schedule.applied_active is False
        )
        return schedule.observed_ns, "sleep" if asleep else "waiting"
    if status.state in ("playing", "paused"):
        if status.kind is None:
            code = "paused_saver" if status.paused else "saver"
        elif status.kind == "video" and (
            status.video is None or not status.video.active or status.video.ended
        ):
            # A Pause or Resume can observe EOF before the next video poll.
            code = "unavailable"
        elif re.fullmatch("[0-9a-f]{64}", status.sequence_instance or ""):
            code = f"{status.state} {status.sequence_instance}" + encode_layers(status)
        else:
            code = "unavailable"
    elif status.reason == "setup":
        code = "setup"
    elif status.state == "presenting":
        code = "loading"
    elif status.state == "idle" and status.reason == "idle":
        code = "idle"
    else:
        code = "unavailable"
    return status.observed_ns, code


class PlaybackListener(PrivateListener):
    def __init__(self, player, schedule, panel):
        super().__init__(
            panel.stop_event,
            panel.path.with_name(SOCKET_PATH.name),
            name="playback-status",
            directory_owner=panel,
        )
        self.player = player
        self.schedule = schedule

    def start(self):
        try:
            super().start()
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Playback status socket unavailable.")

    def _serve(self, client):
        client.settimeout(TIMEOUT)
        try:
            if not self._authorized(client) or client.recv(len(REQUEST) + 1) != REQUEST:
                return
            schedule = self.schedule.status
            status = self.player.status
            observed, code = _sample(status, schedule)
            setup = getattr(self.player, "setup", None)
            desired = schedule.desired_mode or "-"
            applied = schedule.applied_mode or "-"
            phase = schedule.state
            if (
                status is not self.player.status
                or schedule is not self.schedule.status
                or (
                    schedule.generation
                    and (
                        phase != "ready"
                        or not self.schedule.target.admitted(
                            schedule.generation, status.admission
                        )
                        or desired != applied
                        or (desired == "screensaver") != status.scheduled_saver
                        or (desired == "sleep") != status.output_suppressed
                    )
                )
            ):
                code = "waiting"
                phase = "degraded" if phase == "degraded" else "starting"
            seconds = max(0, ceil(schedule.maintenance_until - monotonic()))
            if seconds and (
                schedule is not self.schedule.status
                or not status.output_suppressed
                or not setup
                or setup.maintenance.until != schedule.maintenance_until
                or not setup.maintenance.valid()
                or not setup.maintenance.token
            ):
                phase, code, seconds = "starting", "waiting", 0
            if seconds:
                phase, code = "waking", "waiting"
                observed = schedule.observed_ns
                if (
                    setup
                    and setup.live
                    and self.schedule.target.admitted(
                        schedule.generation, status.admission
                    )
                    and status.reason == "setup"
                    and schedule is self.schedule.status
                ):
                    phase = (
                        "maintenance"
                        if getattr(setup.browser, "authenticated", False)
                        else "login"
                    )
                    observed, code = status.observed_ns, "setup"
                applied = "-"
            if code == "setup" and (
                not setup
                or not setup.visit_current(status)
                or schedule is not self.schedule.status
            ):
                phase, code, seconds = "starting", "waiting", 0
            worker = schedule.observed_ns or observed
            if phase == "ready" and (desired == "-" or code == "waiting"):
                phase = "starting"
            if phase not in {"ready", "login", "maintenance"}:
                code = "waiting"
            if phase == "ready" and desired == "screensaver" and code == "idle":
                code = "loading"
            reason = schedule.reason
            if phase == "ready" and status.state == "degraded":
                reason = "renderer"
            if observed and not self.stop_event.is_set():
                packet = (
                    REQUEST
                    + f" {observed} {worker} {desired} {applied} {phase} {reason} {int(status.paused)} {seconds} {schedule.recovery} {schedule.maintenance_failure} {code}".encode(
                        "ascii"
                    )
                )
                if len(packet) <= 256:
                    client.sendall(packet)
        except (OSError, ValueError):
            pass

    def join(self):
        self.stop()
