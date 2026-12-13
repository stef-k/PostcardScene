"""Canonical direct-child photo identities shared by setup and persistence."""

from postcardscene.filesystem_source import (
    classify_media_candidate,
    validate_relative_path,
)

MAX_MEMBERS = 768
MAX_EDITOR_PICKS = 64
MAX_CANDIDATES = 8


def validate_picks(paths, *, limit=MAX_MEMBERS):
    """Validate the complete membership independently of preview sampling."""
    if type(paths) not in (tuple, list) or len(paths) > limit:
        raise ValueError(f"Choose up to {limit} photos.")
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
