"""Build the playback owners from one trusted host launch group."""

import os
from pathlib import Path

from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumLaunchSpec,
)
from postcardscene.graphics.chromium._managed import managed_spec
from postcardscene.graphics.chromium._snap_tmp import LAUNCHER as SNAP_LAUNCHER
from postcardscene.graphics.local_input import InputChannel
from postcardscene.graphics.overlay import Overlay
from postcardscene.graphics.surfaces import ContentSurfaces
from postcardscene.runtime.controls import Controls
from postcardscene.runtime.playback import PlaybackWorker

_GROUP = {"command", "trusted_profile", "web_profile", "overlay_python"}


def _check_executable(path):
    if not Path(path).is_file() or not os.access(path, os.X_OK):
        raise ValueError("Invalid playback executable.")


def _launch_specs(group):
    trusted, web = BrowserContext.TRUSTED_IMAGE, BrowserContext.UNTRUSTED_WEB
    if group == "managed":
        return managed_spec(trusted), managed_spec(web), "/usr/bin/python3"
    if type(group) is not dict or group.keys() != _GROUP:
        raise ValueError("Incomplete or invalid playback launch group.")
    image = ChromiumLaunchSpec(group["command"], group["trusted_profile"])
    site = ChromiumLaunchSpec(group["command"], group["web_profile"])
    if image.command[0] == SNAP_LAUNCHER:
        raise ValueError("Use the managed launch group for Snap Chromium.")
    if image.profile_root.is_relative_to(site.profile_root) or (
        site.profile_root.is_relative_to(image.profile_root)
    ):
        raise ValueError("Playback profiles must be distinct and non-nested.")
    _check_executable(image.command[0])
    return image, site, group["overlay_python"]


def playback_components(group, session, database, policy, stop_event):
    if group is False:
        return None, None
    if database is None:
        raise ValueError("Playback requires Database.")
    trusted, web, system_python = _launch_specs(group)
    overlay = Overlay(session, system_python)
    _check_executable(overlay.command[0])
    surfaces = ContentSurfaces(
        ChromiumController(session, BrowserContext.TRUSTED_IMAGE, trusted),
        ChromiumController(session, BrowserContext.UNTRUSTED_WEB, web),
    )
    worker = PlaybackWorker.for_surfaces(database, policy, surfaces, stop_event)
    controls = Controls(worker, overlay, InputChannel(session), stop_event)
    return worker, controls
