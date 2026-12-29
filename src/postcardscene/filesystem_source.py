"""Filesystem semantics, independent of persistence and Flask.

Enumerators (#23/#24) yield MediaEntry incrementally. Only normal exhaustion is
complete: every FilesystemSourceError means incomplete traversal and forbids
absence-based deletion. Observe the runtime stop predicate between operations
and yields, raising ScanCancelled rather than returning. Never hold a database
transaction during traversal. Kernel filesystem calls can hang; #24 must bound
mounted-storage operations outside this synchronous path-checking seam.
"""

import os
import stat
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class FilesystemSourceError(Exception):
    """Filesystem operation did not complete authoritatively."""


class InvalidSource(FilesystemSourceError, ValueError):
    """Invalid configuration, identity, or path authority."""


class StaleMediaItem(InvalidSource):
    """The pinned regular file no longer matches the candidate metadata."""


class SourceUnavailable(FilesystemSourceError):
    """Storage is missing, unreadable, or not currently a directory/file."""


class ScanCancelled(FilesystemSourceError):
    """Cooperative stop requested; never translate to successful exhaustion."""


class EnumerationFailed(FilesystemSourceError):
    """Unexpected traversal failure; previously yielded entries are partial."""


class SourceStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


class MediaType(StrEnum):
    IMAGE = "image"
    VIDEO = "video"


def _absolute_path(value: object) -> Path:
    if not isinstance(value, str) or not value.startswith("/"):
        raise InvalidSource("Path must be an absolute Linux path string.")
    # Literal configuration only: never expand shell, glob, or URI input.
    if any(c in value for c in "\0~$`*?[]{}();|&<>\\\n\r\"'") or "://" in value:
        raise InvalidSource("Path must not contain expansion or command syntax.")
    if ".." in value.split("/"):
        raise InvalidSource("Parent path components are forbidden.")
    return Path("/" + "/".join(p for p in value.split("/") if p not in ("", ".")))


@dataclass(frozen=True)
class PathPolicy:
    """Trusted host authority, never populated from ordinary Source JSON/UI."""

    allowed_roots: tuple[Path, ...]

    def __post_init__(self):
        if not isinstance(self.allowed_roots, (tuple, list)):
            raise InvalidSource("Allowed roots must be an explicit list or tuple.")
        roots = tuple(_absolute_path(str(p)) for p in self.allowed_roots)
        if any(
            Path("/etc/postcardscene").is_relative_to(root)
            or root.is_relative_to(Path("/etc/postcardscene"))
            for root in roots
        ):
            raise InvalidSource("The filesystem root cannot be allowed authority.")
        object.__setattr__(self, "allowed_roots", roots)

    def check(self, path: Path) -> None:
        """Check lexical and resolvable canonical authority; I/O may propagate."""
        roots = [root for root in self.allowed_roots if path.is_relative_to(root)]
        if not roots:
            raise InvalidSource("Source is outside allowed media roots.")
        # Non-strict resolution also detects escapes through existing ancestors
        # when the final path is missing. Strict availability is checked separately.
        canonical = path.resolve()
        if canonical.is_relative_to("/etc/postcardscene"):
            raise InvalidSource("Application configuration cannot be used as media.")
        for root in roots:
            authority = root.resolve()
            if not Path("/etc/postcardscene").is_relative_to(
                authority
            ) and canonical.is_relative_to(authority):
                return
        raise InvalidSource("Source canonical path escapes allowed authority.")


def validate_source(kind: object, configuration: object, policy: PathPolicy) -> dict:
    """Return normalized whole JSON config; unavailable storage remains valid.

    Operational adapters and #25 must call this before use/persistence. Generic
    domain create/update remains structural only. Probing may block in the OS.
    """
    if not isinstance(kind, str) or kind not in (
        "local_directory",
        "mounted_directory",
    ):
        raise InvalidSource("Unsupported filesystem Source kind.")
    if type(configuration) is not dict or set(configuration) != {"path", "recursive"}:
        raise InvalidSource("Configuration requires exactly path and recursive.")
    if type(configuration["recursive"]) is not bool:
        raise InvalidSource("Recursive must be a boolean.")
    path = _absolute_path(configuration["path"])
    try:
        policy.check(path)
    except (OSError, RuntimeError):
        # RuntimeError is pathlib's symlink-loop result on Python 3.11/3.12.
        # No successful availability claim follows a failed canonical probe.
        pass
    return {"path": str(path), "recursive": configuration["recursive"]}


def _source_directory(kind: object, configuration: object, policy: PathPolicy) -> Path:
    normalized = validate_source(kind, configuration, policy)
    path = Path(normalized["path"])
    policy.check(path)
    canonical = path.resolve(strict=True)
    if not stat.S_ISDIR(canonical.stat().st_mode):
        raise SourceUnavailable("Source is not a directory.")
    if not os.access(canonical, os.R_OK | os.X_OK, effective_ids=True):
        raise SourceUnavailable("Source is unreadable.")
    return canonical


def source_status(
    kind: object, configuration: object, policy: PathPolicy
) -> SourceStatus:
    """Safe one-shot status, without raw error text or a syscall time guarantee."""
    try:
        _source_directory(kind, configuration, policy)
    except InvalidSource:
        return SourceStatus.INVALID
    except (SourceUnavailable, OSError, RuntimeError):
        return SourceStatus.UNAVAILABLE
    return SourceStatus.AVAILABLE


def validate_relative_path(value: object) -> str:
    """Validate canonical identity without rewriting Linux case or Unicode."""
    if not isinstance(value, str) or "\0" in value:
        raise InvalidSource("Item identity must be a relative path string.")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise InvalidSource(
            "Item identity must contain only normal relative components."
        )
    return value


def resolve_item_path(
    kind: object, configuration: object, policy: PathPolicy, relative_path: str
) -> Path:
    """Re-check current authority and every descendant; accept regular files only.

    This is a point-in-time path check, not an open file capability. Consumers
    must not cache its result as authority or assume immunity to concurrent
    rename/replacement between checking and opening a file.
    """
    relative_path = validate_relative_path(relative_path)
    try:
        current = _source_directory(kind, configuration, policy)
        parts = relative_path.split("/")
        if not configuration["recursive"] and len(parts) != 1:
            raise InvalidSource("Nonrecursive Sources allow only direct children.")
        for index, part in enumerate(parts):
            current = current / part
            mode = current.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise InvalidSource("Symlink descendants are forbidden.")
            expected = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
            if not expected(mode):
                raise InvalidSource(
                    "Item must use normal directories and a regular file."
                )
        root = _source_directory(kind, configuration, policy)
        if not current.resolve(strict=True).is_relative_to(root):
            raise InvalidSource("Item escapes Source authority.")
        return current
    except (OSError, RuntimeError) as error:
        raise SourceUnavailable("Item storage is unavailable.") from error


@dataclass(frozen=True)
class MediaEntry:
    """Candidate occurrence; discovery does not prove playback support."""

    relative_path: str
    media_type: MediaType
    size_bytes: int
    mtime_ns: int

    def __post_init__(self):
        validate_relative_path(self.relative_path)
        try:
            object.__setattr__(self, "media_type", MediaType(self.media_type))
        except (ValueError, TypeError) as error:
            raise InvalidSource("Media type must be image or video.") from error
        if type(self.size_bytes) is not int or self.size_bytes < 0:
            raise InvalidSource("Size must be a nonnegative integer.")
        if type(self.mtime_ns) is not int:
            raise InvalidSource("Modification freshness must be an integer.")


_IMAGE_EXTENSIONS = frozenset(
    (
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".heic",
        ".heif",
        ".avif",
    )
)
_VIDEO_EXTENSIONS = frozenset(
    (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mpg", ".mpeg", ".mts", ".m2ts")
)


def classify_media_candidate(name: str) -> MediaType | None:
    """Classify the suffix only; this is not a decoder/support probe."""
    suffix = Path(name).suffix.lower()
    if suffix in _IMAGE_EXTENSIONS:
        return MediaType.IMAGE
    if suffix in _VIDEO_EXTENSIONS:
        return MediaType.VIDEO
    return None


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise ScanCancelled("Source enumeration was cancelled.")


@contextmanager
def _open_directory(path: Path | str, *, parent: int | None = None):
    descriptor = os.open(
        path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
    )
    try:
        yield descriptor
    except BaseException:
        # Cleanup must not replace cancellation or the primary traversal failure.
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise
    else:
        os.close(descriptor)


def _walk_directory(
    descriptor: int,
    names: list[str],
    relative: str,
    recursive: bool,
    cancelled: Callable[[], bool] | None,
    progress: Callable[[], None],
) -> Generator[MediaEntry, None, bool]:
    """Yield sorted depth-first candidates; return whether any work failed.

    Hold only active directory listings/descriptors, never accumulated media.
    Descriptor-relative inspection prevents following replacement child symlinks.
    """
    incomplete = False
    for name in names:
        _check_cancelled(cancelled)
        progress()
        child = f"{relative}/{name}" if relative else name
        try:
            info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            progress()
            if stat.S_ISDIR(info.st_mode) and recursive:
                _check_cancelled(cancelled)
                with _open_directory(name, parent=descriptor) as directory:
                    progress()
                    children = sorted(os.listdir(directory))
                    progress()
                    _check_cancelled(cancelled)
                    failed = yield from _walk_directory(
                        directory, children, child, recursive, cancelled, progress
                    )
                    incomplete = incomplete or failed
            elif stat.S_ISREG(info.st_mode):
                media_type = classify_media_candidate(name)
                if media_type is not None:
                    _check_cancelled(cancelled)
                    yield MediaEntry(child, media_type, info.st_size, info.st_mtime_ns)
        except OSError:
            incomplete = True
    _check_cancelled(cancelled)
    return incomplete


def enumerate_local_directory(
    configuration: object,
    policy: PathPolicy,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> Iterator[MediaEntry]:
    """Enumerate local candidates; only normal exhaustion means a complete scan.

    InvalidSource and SourceUnavailable distinguish invalid authority from root
    unavailability. Child I/O failures allow sibling progress, then raise
    EnumerationFailed. Cancellation raises ScanCancelled immediately at the next
    cooperative check. Close the iterator when abandoning consumption early.
    Individual kernel calls are synchronous and may block; #24 owns isolation.
    """
    yield from _enumerate_directory(
        "local_directory", configuration, policy, cancelled=cancelled
    )


def _enumerate_directory(
    kind: str,
    configuration: object,
    policy: PathPolicy,
    *,
    cancelled: Callable[[], bool] | None = None,
    progress: Callable[[], None] = lambda: None,
) -> Iterator[MediaEntry]:
    """Shared traversal; mounted callers must run this inside their child."""
    _check_cancelled(cancelled)
    started = False
    try:
        root = _source_directory(kind, configuration, policy)
        progress()
        with _open_directory(root) as directory:
            _check_cancelled(cancelled)
            progress()
            names = sorted(os.listdir(directory))
            progress()
            _check_cancelled(cancelled)
            started = True
            incomplete = yield from _walk_directory(
                directory, names, "", configuration["recursive"], cancelled, progress
            )
            if incomplete:
                raise EnumerationFailed("Source enumeration was incomplete.")
    except (OSError, RuntimeError) as error:
        if started:
            raise EnumerationFailed("Source enumeration was incomplete.") from error
        raise SourceUnavailable("Source storage is unavailable.") from error


@contextmanager
def _open_media_item(
    kind,
    configuration,
    policy,
    relative_path,
    size_bytes,
    mtime_ns,
    *,
    progress=lambda: None,
):
    """Pin a regular, fresh asset using no-follow descriptor-relative opens.

    Canonical Source roots retain #22 semantics. Walk even their ancestors with
    no-follow opens so a concurrent symlink replacement cannot redirect authority.
    All callers must isolate this potentially blocking operation in a helper.
    """
    relative_path = validate_relative_path(relative_path)
    parts = relative_path.split("/")
    try:
        root = _source_directory(kind, configuration, policy)
        progress()
    except (OSError, RuntimeError) as error:
        raise SourceUnavailable("Source storage is unavailable.") from error
    if not configuration["recursive"] and len(parts) != 1:
        raise InvalidSource("Nonrecursive Sources allow only direct children.")
    with ExitStack() as stack:
        try:
            directory = stack.enter_context(_open_directory("/"))
            for part in root.parts[1:]:
                directory = stack.enter_context(_open_directory(part, parent=directory))
                progress()
        except OSError as error:
            raise SourceUnavailable("Source storage is unavailable.") from error
        try:
            for part in parts[:-1]:
                directory = stack.enter_context(_open_directory(part, parent=directory))
                progress()
            descriptor = os.open(
                parts[-1],
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
            stack.callback(os.close, descriptor)
            progress()
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise InvalidSource("Media item must be a regular file.")
            if (info.st_size, info.st_mtime_ns) != (size_bytes, mtime_ns):
                raise StaleMediaItem("Media item is stale.")
            stream = stack.enter_context(
                os.fdopen(descriptor, "rb", buffering=0, closefd=False)
            )
        except OSError as error:
            raise InvalidSource("Image cannot be safely opened.") from error
        yield stream


def open_image_item(
    kind,
    configuration,
    policy,
    relative_path,
    size_bytes,
    mtime_ns,
    *,
    progress=lambda: None,
):
    """Preserve the image stream contract over the shared no-follow opener."""
    return _open_media_item(
        kind,
        configuration,
        policy,
        relative_path,
        size_bytes,
        mtime_ns,
        progress=progress,
    )
