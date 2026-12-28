"""Disposable runtime helper. No database or browser state."""

import base64
import errno
import io
import os
import stat
from contextlib import ExitStack, contextmanager
from itertools import islice
from pathlib import Path

from PIL import Image, ImageOps

from postcardscene.filesystem_source import (
    InvalidSource,
    SourceUnavailable,
    StaleMediaItem,
    _open_directory,
    _open_media_item,
    classify_media_candidate,
    open_image_item,
    validate_relative_path,
    validate_source,
)
from postcardscene.mounted_source import (
    _covering_mount,
    _descriptor_mount,
    _mount_table,
)
from postcardscene.panel_client import decode_packet
from postcardscene.photo_picks import CHECK_BATCH, MAX_DIRECTORY_DEPTH, validate_picks

MAX_PREVIEW_NAMES = 64
MAX_DECODE_ATTEMPTS = 8


class ReadBudget:
    """One disposable connection, either preview batches or freshness checks."""

    def __init__(self):
        self.actions = None
        self.bytes_left = 512 << 20
        self.entries_left = 16 * 512
        self.snapshot = None
        self.mounts = {}
        self.coverage = {}
        self.group_mounts = []
        self.group_roots = {}
        self.directories = []
        self.frame_fit = None

    def refresh_mounts(self):
        """Recheck every observed path when the worker's mount table changes."""
        snapshot = Path("/proc/self/mountinfo").read_text()
        if snapshot == self.snapshot:
            return
        mounts = _mount_table(snapshot)
        for path, original in self.coverage.items():
            if _covering_mount(path, mounts) != original:
                raise SourceUnavailable
        self.snapshot = snapshot
        self.mounts = mounts

    def accept(self, action):
        if self.actions is None and action in ("rich", "rich_check"):
            self.actions = (action,)
            return
        if self.actions is None and action == "group":
            self.actions = ("group",)
        elif self.actions is None:
            self.actions = (
                ("sample", "picks")
                if action in ("sample", "picks")
                else ("check", "check_picks")
            )
        elif action not in self.actions:
            raise InvalidSource


class SampleLimit(Exception):
    pass


def _decode(folder, candidate):
    try:
        return _read_image(folder, candidate)
    except (InvalidSource, SourceUnavailable) as error:
        # The shared no-follow opener wraps OS errors. Keep unsafe paths
        # invalid and distinguish a missing item from an unavailable root.
        cause = error.__cause__
        if isinstance(cause, TimeoutError):
            raise cause
        if isinstance(error, InvalidSource) and isinstance(cause, OSError):
            if isinstance(cause, FileNotFoundError):
                raise cause
            if cause.errno not in (errno.ELOOP, errno.ENOTDIR):
                raise SourceUnavailable from error
        raise


def _read_image(folder, candidate):
    relative, size, modified = candidate
    validate_relative_path(relative)
    if len(Path(relative).parent.parts) > MAX_DIRECTORY_DEPTH:
        raise SampleLimit
    if (
        classify_media_candidate(relative) != "image"
        or type(size) is not int
        or type(modified) is not int
    ):
        raise InvalidSource
    path = folder.root / relative
    folder.mount(path)
    if size < 0:
        raise InvalidSource
    if size > 64 << 20 or size > folder.budget.bytes_left:
        raise SampleLimit
    with open_image_item(
        folder.kind, folder.config, folder.policy, relative, size, modified
    ) as stream:
        folder.verify(path, stream.fileno())
        # #22 permits canonical Source roots. Setup requires a literal path.
        if os.readlink(f"/proc/self/fd/{stream.fileno()}") != str(path):
            raise SourceUnavailable
        folder.budget.bytes_left -= size
        try:
            with Image.open(
                stream, formats=("JPEG", "PNG", "WEBP", "AVIF", "GIF", "BMP")
            ) as original:
                if original.width * original.height > 48_000_000:
                    raise SampleLimit
                width, height = original.size
                if Image.Image.getexif(original).get(274) in (5, 6, 7, 8):
                    width, height = height, width
                if folder.budget.actions in (("rich",), ("rich_check",)) and (
                    size > 32 << 20 or width * height > 24000000
                ):
                    raise SampleLimit
                if folder.budget.actions == ("rich_check",):
                    return dict(verified=True, width=width, height=height)
                original.thumbnail((320, 320))
                photo = ImageOps.exif_transpose(original).convert("RGBA")
                result = Image.new("RGB", photo.size)
                result.paste(photo, mask=photo.getchannel("A"))
                if folder.budget.frame_fit:
                    resize = (
                        ImageOps.pad
                        if folder.budget.frame_fit == "contain"
                        else ImageOps.fit
                    )
                    result = resize(result, (320, 180))
                data = io.BytesIO()
                result.save(data, format="JPEG", quality=65)
        except (SampleLimit, MemoryError, TimeoutError):
            raise
        except Exception as error:
            # Pillow plug-ins also raise OSError for malformed images. Preserve
            # actual filesystem errors instead of claiming unsupported media.
            if isinstance(error, OSError) and error.errno is not None:
                raise SourceUnavailable from error
            return None
        info = os.fstat(stream.fileno())
        if (info.st_size, info.st_mtime_ns) != (size, modified):
            raise SourceUnavailable
        encoded = base64.b64encode(data.getvalue()).decode("ascii")
        if folder.budget.actions == ("rich",):
            return dict(photo=encoded, width=width, height=height)
        return encoded


class Folder:
    def __init__(self, policy, kind, config, budget):
        self.budget = budget
        self.kind = kind
        self.policy = policy
        self.config = config
        self.root = Path(config["path"])
        budget.refresh_mounts()
        self.mounts = budget.mounts
        self.remaining = min(512, budget.entries_left)
        self.has_files = False
        self.truncated = False

    def mount(self, path):
        mount = _covering_mount(path, self.mounts)
        if not mount or mount.network != (self.kind == "mounted_directory"):
            raise SourceUnavailable
        self.budget.coverage[path] = mount
        return mount.identity

    def verify(self, path, fd):
        try:
            identity = _descriptor_mount(fd)
        except FileNotFoundError as error:
            # Missing fdinfo is a failed authority check, not a missing entry.
            raise SourceUnavailable from error
        if identity != self.mount(path):
            raise SourceUnavailable

    def info(self, fd, name, prefix=Path()):
        path = self.root / prefix / name
        self.mount(path)
        # Pin even listing and lookup results before trusting their metadata.
        item = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
        try:
            self.verify(path, item)
            return os.fstat(item)
        finally:
            os.close(item)

    def entries(self, fd, prefix=Path()):
        with os.scandir(fd) as listing:
            names = [entry.name for entry in islice(listing, self.remaining + 1)]
        if len(names) > self.remaining:
            self.truncated = True
            names.pop()
        self.remaining -= len(names)
        self.budget.entries_left -= len(names)
        for name in sorted(names):
            name.encode()
            mount = _covering_mount(self.root / prefix / name, self.mounts)
            if self.kind == "local_directory" and mount and mount.network:
                self.truncated = True
                continue
            try:
                info = self.info(fd, name, prefix)
            except FileNotFoundError:
                self.truncated = True
                continue
            yield name, info

    def listing(self, fd, *, photos=False, prefix=Path()):
        folders = []
        names = []
        for name, info in self.entries(fd, prefix):
            if stat.S_ISDIR(info.st_mode):
                if photos and not self.config["recursive"]:
                    continue
                if len(folders) == 32 or len(prefix.parts) == MAX_DIRECTORY_DEPTH:
                    self.truncated = True
                    if not photos:
                        break
                    continue
                folders.append(name)
            elif stat.S_ISREG(info.st_mode) and classify_media_candidate(name) == (
                "image" if photos else "video"
            ):
                if (not photos and len(names) == 32) or "\r" in name or "\n" in name:
                    self.truncated = True
                else:
                    names.append(str(prefix / name))
        if not photos:
            return dict(folders=folders, videos=names, partial=self.truncated)
        result = dict(names=names, partial=self.truncated)
        if self.config["recursive"]:
            result["folders"] = folders
        return result

    def list_photos(self, fd, folder):
        if folder is None:
            return self.listing(fd, photos=True)
        if not self.config["recursive"]:
            raise InvalidSource
        relative = Path(validate_relative_path(folder))
        if len(relative.parts) > MAX_DIRECTORY_DEPTH:
            raise SampleLimit
        with ExitStack() as stack:
            prefix = Path()
            for part in relative.parts:
                prefix /= part
                self.mount(self.root / prefix)
                fd = stack.enter_context(_open_directory(part, parent=fd))
                self.verify(self.root / prefix, fd)
            return self.listing(fd, photos=True, prefix=prefix)

    def lookup(self, fd, name):
        validate_picks([name])
        try:
            info = self.info(fd, name)
        except FileNotFoundError:
            return {"names": []}
        return {"names": [name] if stat.S_ISREG(info.st_mode) else []}

    def picks(self, fd, paths, expected=None, *, metadata_only=False):
        limit = MAX_PREVIEW_NAMES if expected is None else CHECK_BATCH
        if not validate_picks(paths, limit=limit):
            raise InvalidSource
        images = []
        missing = []
        unsupported = []
        pinned = []
        attempts = 0
        for name in paths:
            try:
                info = self.info(fd, name)
                if not stat.S_ISREG(info.st_mode):
                    raise InvalidSource
                item = [name, info.st_size, info.st_mtime_ns]
                if expected is not None and item != expected[name]:
                    raise InvalidSource
                pinned.append(item)
                if metadata_only or len(images) == (1 if self.budget.frame_fit else 2):
                    continue
                if attempts >= MAX_DECODE_ATTEMPTS:
                    self.truncated = True
                    continue
                attempts += 1
                data = _decode(self, item)
            except (FileNotFoundError, InvalidSource):
                missing.append(name)
                continue
            except SampleLimit:
                self.truncated = True
                continue
            if not data:
                unsupported.append(name)
            else:
                images.append({"photo": data, "item": item})
        result = {"missing": missing, "unsupported": unsupported}
        if self.budget.frame_fit:
            result["pinned"] = pinned
        if images:
            return dict(result, images=images)
        return dict(result, error="limit" if self.truncated else "no_picks")

    def candidates(self, fd, prefix=Path()):
        for name, info in self.entries(fd, prefix):
            relative = prefix / name
            if stat.S_ISREG(info.st_mode):
                self.has_files = True
                if classify_media_candidate(name) == "image":
                    yield [str(relative), info.st_size, info.st_mtime_ns]
            elif stat.S_ISDIR(info.st_mode) and self.config["recursive"]:
                if len(relative.parts) > MAX_DIRECTORY_DEPTH or not self.remaining:
                    self.truncated = True
                    continue
                with ExitStack() as stack:
                    try:
                        child = stack.enter_context(_open_directory(name, parent=fd))
                    except FileNotFoundError:
                        self.recheck_root()
                        self.truncated = True
                        continue
                    self.verify(self.root / relative, child)
                    yield from self.candidates(child, relative)

    def sample(self, candidates):
        images = []
        missing = []
        unsupported = False
        for index, candidate in enumerate(candidates):
            if index >= MAX_DECODE_ATTEMPTS:
                self.truncated = True
                break
            try:
                data = _decode(self, candidate)
            except (FileNotFoundError, StaleMediaItem):
                missing.append(candidate[0])
                continue
            except SampleLimit:
                self.truncated = True
                continue
            if not data:
                unsupported = True
                continue
            images.append({"photo": data, "item": candidate})
            if len(images) == (1 if self.budget.frame_fit else 2):
                break
        if images:
            return {"images": images}
        if self.truncated:
            return {"error": "limit"}
        if missing and not unsupported:
            return {"error": "no_picks", "missing": missing}
        return {"error": "unsupported" if self.has_files else "empty"}

    @contextmanager
    def open_root(self):
        self.mount(self.root)
        with ExitStack() as stack:
            fd = stack.enter_context(_open_directory("/"))
            for part in self.root.parts[1:]:
                fd = stack.enter_context(_open_directory(part, parent=fd))
            self.verify(self.root, fd)
            yield fd

    def recheck_root(self):
        # A renamed root can remain readable through the pinned descriptor.
        with self.open_root() as current:
            if not os.path.samestat(self.root_info, os.fstat(current)):
                raise SourceUnavailable

    def read(self, action, candidates):
        with self.open_root() as fd:
            self.root_info = os.fstat(fd)
            result = self.dispatch(fd, action, candidates)
            self.recheck_root()
            return result

    def group(self, fd, options):
        """Compare covering mounts in this worker. Expose only an equivalence class."""
        fit, names, metadata_only = options
        if fit not in ("contain", "cover") or type(metadata_only) is not bool:
            raise InvalidSource
        identity = self.root_info.st_dev, self.root_info.st_ino
        if self.budget.group_roots.setdefault(self.root, identity) != identity:
            raise SourceUnavailable
        directories = self.budget.directories
        if identity not in directories:
            directories.append(identity)
        self.budget.frame_fit = fit
        mount = self.mount(self.root)
        mounts = self.budget.group_mounts
        if mount not in mounts:
            mounts.append(mount)
        if names is None:
            result = self.sample(self.candidates(fd))
        elif type(names) is list and len(names) <= CHECK_BATCH:
            result = self.picks(fd, names, metadata_only=metadata_only)
        else:
            raise InvalidSource
        result["authority"] = mounts.index(mount)
        result["directory"] = directories.index(identity)
        return result

    def rich_sample(self, candidates):
        if type(candidates) is not list or len(candidates) != 1:
            raise InvalidSource
        name, size, modified = candidates[0]
        if classify_media_candidate(validate_relative_path(name)) == "video":
            with _open_media_item(
                self.kind, self.config, self.policy, name, size, modified
            ) as stream:
                self.verify(self.root / name, stream.fileno())
                return {"video": True}
        return _decode(self, candidates[0]) or {"error": "unsupported"}

    def dispatch(self, fd, action, candidates):
        if action in ("rich", "rich_check"):
            return self.rich_sample(candidates)
        if action == "group":
            return self.group(fd, candidates)
        if action == "lookup":
            return self.lookup(fd, candidates)
        if action == "picks":
            return self.picks(fd, candidates)
        if action in ("check", "check_picks"):
            if type(candidates) is not list or not 1 <= len(candidates) <= CHECK_BATCH:
                raise InvalidSource
            self.has_files = True
            if action == "check_picks":
                paths = [name for name, _, _ in candidates]
                return self.picks(fd, paths, dict(zip(paths, candidates, strict=True)))
            return self.sample(candidates)
        if action == "list_photos":
            return self.list_photos(fd, candidates)
        if candidates is not None:
            raise InvalidSource
        if action == "browse":
            return self.listing(fd)
        if action == "sample":
            return self.sample(self.candidates(fd))
        raise InvalidSource


def inspect_folder(policy, packet, budget):
    try:
        request = decode_packet(packet)
        if type(request) is not dict or set(request) != {
            "action",
            "kind",
            "path",
            "recursive",
            "candidates",
        }:
            raise InvalidSource
        budget.accept(request["action"])
        config = validate_source(
            request["kind"],
            dict(path=request["path"], recursive=request["recursive"]),
            policy,
        )
        if config["path"] != request["path"]:
            raise InvalidSource
        folder = Folder(policy, request["kind"], config, budget)
        result = folder.read(request["action"], request["candidates"])
        budget.refresh_mounts()
        return result
    except (ValueError, TypeError, RecursionError):
        return {"error": "invalid"}
    except (SampleLimit, MemoryError):
        return {"error": "limit"}
    except TimeoutError:
        return {"error": "timeout"}
    except (OSError, SourceUnavailable, RuntimeError):
        return {"error": "unavailable"}
