"""Closed, target-free controls vocabulary shared with system Python (stdlib only)."""

import json
from dataclasses import asdict, dataclass
from enum import StrEnum

MAX_MESSAGE_BYTES = 1024
REQUEST_SEQUENCE_WIDTH = 16
REQUEST_NONCE_BYTES = 16
REQUEST_ID_WIDTH = REQUEST_SEQUENCE_WIDTH + 2 * REQUEST_NONCE_BYTES
POINTER_ENTER = "pointer_enter"
POINTER_MOVE = "pointer_move"


def valid_request_id(tag):
    return len(tag) == REQUEST_ID_WIDTH and all(
        digit in b"0123456789abcdef" for digit in tag
    )


class TrustedAction(StrEnum):
    SETUP = "setup"
    RETURN = "return"
    CONTINUE = "continue"
    DISMISS = "dismiss"


class Action(StrEnum):
    ACTIVITY = "activity"
    PREVIOUS = "previous"
    TOGGLE_PAUSE = "toggle_pause"
    NEXT = "next"
    SEEK_BACK = "seek_back_10"
    SEEK_FORWARD = "seek_forward_10"
    TOGGLE_MUTE = "toggle_mute"
    VOLUME_DOWN = "volume_down_10"
    VOLUME_UP = "volume_up_10"


VIDEO_ACTIONS = frozenset(
    {
        Action.SEEK_BACK,
        Action.SEEK_FORWARD,
        Action.TOGGLE_MUTE,
        Action.VOLUME_DOWN,
        Action.VOLUME_UP,
    }
)


@dataclass(frozen=True)
class ControlState:
    enabled: bool = False
    visible: bool = False
    paused: bool = False
    seekable: bool = False
    audio: bool = False
    muted: bool | None = None
    volume: int | None = None
    trusted: str | None = None
    setup_only: bool = False
    keyboard: bool = False
    warning: bool = False
    covered: bool = False

    def __post_init__(self):
        if (
            self.trusted not in (None, "setup", "return")
            or ((self.keyboard or self.warning or self.trusted) and not self.visible)
            or (self.keyboard and not self.trusted)
            or (self.warning and self.trusted != "return")
        ):
            raise ValueError("invalid_state")
        if any(
            type(value) is not bool
            for value in (
                self.enabled,
                self.setup_only,
                self.visible,
                self.paused,
                self.seekable,
                self.audio,
                self.keyboard,
                self.warning,
                self.covered,
            )
        ):
            raise ValueError("invalid_state")
        if self.muted is not None and type(self.muted) is not bool:
            raise ValueError("invalid_state")
        if self.volume is not None and (
            type(self.volume) is not int or not 0 <= self.volume <= 100
        ):
            raise ValueError("invalid_state")
        if self.visible and not self.enabled:
            raise ValueError("invalid_state")

    def encode(self):
        return json.dumps(asdict(self), separators=(",", ":"), ensure_ascii=True)

    @property
    def can_raise_silent_volume(self):
        """A valid zero-volume track can try opening its configured PCM."""
        return not self.audio and self.volume == 0


def decode_state(line):
    try:
        if len(line) + 1 > MAX_MESSAGE_BYTES or not line.startswith(b"{"):
            raise ValueError
        # Reject duplicate keys rather than accepting an ambiguous schema.
        pairs = json.loads(line.decode("ascii"), object_pairs_hook=list)
        if not isinstance(pairs, list):
            raise ValueError
        data = dict(pairs)
        if len(data) != len(pairs) or set(data) != set(
            ControlState.__dataclass_fields__
        ):
            raise ValueError
        return ControlState(**data)
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("invalid_state") from None


def buttons(state):
    """Ordered visible labels/actions; no content text crosses this boundary."""
    if state.setup_only:
        return [(TrustedAction.SETUP, "Set up frame"), (TrustedAction.DISMISS, "Hide")]
    if state.trusted == "return":
        result = [(TrustedAction.RETURN, "Return to presentation")]
        if state.warning:
            return [(TrustedAction.CONTINUE, "Continue"), *result]
        return result + [(TrustedAction.DISMISS, "Hide")]
    result = [
        (Action.PREVIOUS, "Previous"),
        (Action.TOGGLE_PAUSE, "Play" if state.paused else "Pause"),
        (Action.NEXT, "Next"),
    ]
    if state.seekable:
        result.extend(((Action.SEEK_BACK, "-10s"), (Action.SEEK_FORWARD, "+10s")))
    if state.audio:
        result.extend(
            (
                (Action.TOGGLE_MUTE, "Unmute" if state.muted else "Mute"),
                (Action.VOLUME_DOWN, "Volume -10"),
                (Action.VOLUME_UP, "Volume +10"),
            )
        )
    elif state.can_raise_silent_volume:
        result.append((Action.VOLUME_UP, "Volume +10"))
    if state.trusted == "setup":
        result.extend(
            ((TrustedAction.SETUP, "Set up frame"), (TrustedAction.DISMISS, "Hide"))
        )
    return result
