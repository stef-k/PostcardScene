"""Closed transport vocabulary for the fixed trusted video document."""

import json
from enum import StrEnum

from ._errors import ChromiumError, Failure


class VideoCommand(StrEnum):
    STATUS = "status"
    PLAY = "play"
    PAUSE = "pause"
    SEEK = "seek"


def valid_delta(value):
    return type(value) in (int, float) and abs(value) <= 3600


def video_expression(url, command, value):
    if not isinstance(command, VideoCommand) or not (
        valid_delta(value) if command == VideoCommand.SEEK else value is None
    ):
        raise ChromiumError(Failure.INVALID_SPEC)
    return (
        f"location.href === {json.dumps(url)} && "
        f"window.postcardVideo?.({json.dumps(command)}, {json.dumps(value)})"
    )
