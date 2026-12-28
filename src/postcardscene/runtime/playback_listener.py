"""Project only the playback owner's observations on the installed local socket."""

import logging
import re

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
            observed, code = _sample(self.player.status, self.schedule.status)
            if observed and not self.stop_event.is_set():
                client.sendall(REQUEST + f" {observed} {code}".encode("ascii"))
        except (OSError, ValueError):
            pass

    def join(self):
        self.stop()
