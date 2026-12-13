"""Build the playback owners from one trusted host launch group."""

import os
from pathlib import Path

from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumLaunchSpec,
)
from postcardscene.graphics.chromium._managed import managed_spec
from postcardscene.graphics.hdmi_audio import HDMI_CARDS
from postcardscene.graphics.local_input import InputChannel
from postcardscene.graphics.overlay import Overlay
from postcardscene.graphics.surfaces import ContentSurfaces
from postcardscene.runtime.cache_cleanup import CacheCleanup
from postcardscene.runtime.controls import Controls
from postcardscene.runtime.playback import PlaybackWorker

_GROUP = {"command", "trusted_profile", "web_profile", "overlay_python"}


def _check_executable(path):
    if not Path(path).is_file() or not os.access(path, os.X_OK):
        raise ValueError("Invalid playback executable.")


def _launch_specs(group):
    if type(group) is not dict or group.keys() != _GROUP:
        raise ValueError("Incomplete or invalid playback launch group.")
    image = ChromiumLaunchSpec(group["command"], group["trusted_profile"])
    site = ChromiumLaunchSpec(group["command"], group["web_profile"])
    if image.profile_root.is_relative_to(site.profile_root) or (
        site.profile_root.is_relative_to(image.profile_root)
    ):
        raise ValueError("Playback profiles must be distinct and non-nested.")
    _check_executable(image.command[0])
    return image, site, group["overlay_python"]


def playback_components(
    group, session, database, policy, stop_event, *, audio_output=None
):
    if group is False:
        return None, None, None
    if database is None:
        raise ValueError("Playback requires Database.")
    if group == "managed":
        if audio_output is None:
            trusted = managed_spec(BrowserContext.TRUSTED_IMAGE)
        else:
            trusted = managed_spec(
                BrowserContext.TRUSTED_IMAGE, hdmi_card=HDMI_CARDS[audio_output]
            )
        web = managed_spec(BrowserContext.UNTRUSTED_WEB)
        system_python = "/usr/bin/python3"
    else:
        trusted, web, system_python = _launch_specs(group)
    overlay = Overlay(session, system_python)
    _check_executable(overlay.command[0])
    browsers = (
        ChromiumController(session, BrowserContext.TRUSTED_IMAGE, trusted),
        ChromiumController(session, BrowserContext.UNTRUSTED_WEB, web),
    )
    surfaces = ContentSurfaces(*browsers)
    worker = PlaybackWorker.for_surfaces(
        database, policy, surfaces, stop_event, hdmi_card=trusted.hdmi_card
    )
    controls = Controls(worker, overlay, InputChannel(session), stop_event)
    cleanup = (
        CacheCleanup(browsers, stop_event)
        if trusted.managed_cache and web.managed_cache
        else None
    )
    return worker, controls, cleanup
