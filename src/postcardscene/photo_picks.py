"""Canonical source-relative photo identities shared by setup and persistence."""

from postcardscene.filesystem_source import (
    classify_media_candidate,
    validate_relative_path,
)

MAX_DIRECTORY_DEPTH = 16
MAX_MEMBERS = 768
CHECK_BATCH = 8


def validate_picks(paths, *, limit=MAX_MEMBERS, recursive=False):
    """Validate the complete membership independently of preview sampling."""
    if type(paths) not in (tuple, list) or len(paths) > limit:
        raise ValueError(f"Choose up to {limit} photos.")
    for path in paths:
        if (
            validate_relative_path(path).count("/")
            > (MAX_DIRECTORY_DEPTH if recursive else 0)
            or any(len(part.encode()) > 255 for part in path.split("/"))
            or "\r" in path
            or "\n" in path
            or classify_media_candidate(path) != "image"
        ):
            raise ValueError("Choose photo names from this folder only.")
    if len(set(paths)) != len(paths):
        raise ValueError("Choose each photo only once.")
    return tuple(sorted(paths))
