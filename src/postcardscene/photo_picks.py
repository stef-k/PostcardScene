"""Canonical direct-child photo identities shared by setup and persistence."""

from postcardscene.filesystem_source import (
    classify_media_candidate,
    validate_relative_path,
)

MAX_PICKS = 8


def validate_picks(paths):
    """Bound one editor selection to the runtime's candidate budget."""
    if type(paths) not in (tuple, list) or len(paths) > MAX_PICKS:
        raise ValueError("Choose up to eight photos.")
    for path in paths:
        if (
            "/" in validate_relative_path(path)
            or len(path.encode()) > 255
            or "\r" in path
            or "\n" in path
            or classify_media_candidate(path) != "image"
        ):
            raise ValueError("Choose photo names from this folder only.")
    if len(set(paths)) != len(paths):
        raise ValueError("Choose each photo only once.")
    return tuple(sorted(paths))
