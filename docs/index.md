---
layout: default
title: PostcardScene documentation
---

# PostcardScene documentation

Use your TV as a photo frame, schedule when it plays and manage it
from the frame or another device. Your photos and videos stay on your
own storage.

## Start here

1. **Installing the frame?** Check the [tested hardware](display-hardware.md#qualification-status)
   and follow [installation and first run](operations/installation.md).
2. **Already installed?** Press **F12** on the awake frame and choose
   [Set up frame](operations/runtime.md#setup-on-the-appliance), or
   [connect from another device](operations/installation.md#connect-from-another-device).
   Sign in with your PostcardScene administrator account.
3. Open **Presentations** and [create your first show](composition.md#prepare-a-photo-presentation).
   Add a folder or pick individual photos, preview them and **Save inactive**.
   Confirm **Show on frame** to start. For video or web pages, use
   [Advanced](composition.md).
4. To change photos without interrupting playback, choose **Edit a copy**
   remotely. On the frame, **Return to presentation** ends local setup.
   [Check playback](operations/runtime.md#check-playback) if the screen stays blank.

## Administration and everyday use

The [Appliance operations index](operations.md) leads to the installation,
runtime and display guides. Use these existing guides for detailed procedures:

| Task | Guide |
| --- | --- |
| Installation, deployment and host configuration | [Installation and diagnostics](operations/installation.md) |
| Sources, trusted media roots, NAS outages and catalog refresh | [Sources](sources.md) |
| Everyday usage, composition and playback selection | [Composition configuration](composition.md) |
| Services, logs, status and troubleshooting | [Runtime and services](operations/runtime.md) |
| Timezone, weekly schedules and temporary overrides | [Schedule configuration](operations/runtime.md#weekly-schedule-and-temporary-overrides) |
| Display configuration, graphics, video/audio and panel power | [Display, rendering and panel control](operations/display.md) |
| Backup creation and verification | [Manual sensitive backups](operations/installation.md#manual-sensitive-backups-158) |
| Automatic backup configuration and status | [Backup policy](operations/installation.md#backup-policy-and-advisory-status-165) |
| In-place and replacement-host recovery | [Managed same-version restore](operations/installation.md#managed-same-version-restore-170) |
| Upgrade and interrupted-update recovery | [Managed forward update](operations/installation.md#managed-forward-update-177) |
| Interrupted administrator setup | [Resume setup](operations/installation.md#managed-initial-installation-140) |
| Forgotten password | [Recover access](operations/runtime.md#local-administrator-recovery-133) |
| Permanent removal of application data | [Confirmed purge](operations/installation.md#start-over-permanently) |
| Safe removal and reinstall | [Managed remove and reinstall](operations/installation.md#managed-remove-and-reinstall-142) |
| Security, network exposure, HTTPS and signing secrets | [Production control plane](operations/runtime.md#production-control-plane-131) |
| External web-content isolation | [Web URL Sources](sources.md#web-url-sources) |

## Technical and contributor reference

- [Architecture](architecture.md): system boundaries and subsystem contracts.
- [UI design](ui-design.md): control-interface design and accessibility conventions.
- [Roadmap](roadmap.md): V0 completion gates and later capability milestones.
- [Development and build notes](https://github.com/stef-k/PostcardScene/blob/main/README.md#development).
- [Source repository](https://github.com/stef-k/PostcardScene) and
  [releases](https://github.com/stef-k/PostcardScene/releases).
