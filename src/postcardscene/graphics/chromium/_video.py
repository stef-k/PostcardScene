"""Closed transport vocabulary for the fixed trusted video document."""

import json
import re
from enum import StrEnum

from ._errors import ChromiumError, Failure


class VideoCommand(StrEnum):
    PREPARE = "prepare"
    STATUS = "status"
    PLAY = "play"
    PAUSE = "pause"
    SEEK = "seek"
    MUTE = "mute"
    VOLUME = "volume"


def valid_volume(value):
    return type(value) is int and 0 <= value <= 100


def valid_delta(value):
    return type(value) in (int, float) and abs(value) <= 3600


def valid_sink(value):
    # Chromium's non-default, origin-scoped opaque device identifier. Empty,
    # default, and communications routes do not pin intended output.
    return value is None or (
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None
    )


def _valid_command(command, value):
    if command == VideoCommand.PREPARE:
        return (
            type(value) is tuple
            and len(value) == 2
            and valid_volume(value[0])
            and valid_sink(value[1])
        )
    if command == VideoCommand.SEEK:
        return valid_delta(value)
    if command == VideoCommand.MUTE:
        return type(value) is bool
    if command == VideoCommand.VOLUME:
        return valid_volume(value)
    return value is None


def video_expression(url, command, value):
    if not isinstance(command, VideoCommand) or not _valid_command(command, value):
        raise ChromiumError(Failure.INVALID_SPEC)
    return (
        f"location.href === {json.dumps(url)} && "
        f"window.postcardVideo?.({json.dumps(command)}, {json.dumps(value)})"
    )
