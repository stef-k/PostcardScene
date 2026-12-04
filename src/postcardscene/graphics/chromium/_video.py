"""Closed transport vocabulary for the fixed trusted video document."""

import json
from enum import StrEnum

from ._errors import ChromiumError, Failure


class VideoCommand(StrEnum):
    STATUS = "status"
    PLAY = "play"
    PAUSE = "pause"
    SEEK = "seek"
    ARM_AUDIO = "arm_audio"
    DROP_AUDIO = "drop_audio"
    MUTE = "mute"
    UNMUTE = "unmute"
    SET_VOLUME = "set_volume"


def valid_delta(value):
    return type(value) in (int, float) and abs(value) <= 3600


def valid_volume(value):
    return type(value) is int and 0 <= value <= 100


def _valid_value(command, value):
    if command == VideoCommand.SEEK:
        return valid_delta(value)
    if command in (VideoCommand.ARM_AUDIO, VideoCommand.SET_VOLUME):
        return valid_volume(value)
    return value is None


def video_expression(url, command, value):
    if not isinstance(command, VideoCommand) or not _valid_value(command, value):
        raise ChromiumError(Failure.INVALID_SPEC)
    return (
        f"location.href === {json.dumps(url)} && "
        f"window.postcardVideo?.({json.dumps(command)}, {json.dumps(value)})"
    )
