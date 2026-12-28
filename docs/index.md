---
layout: default
title: PostcardScene user guide
---

# PostcardScene user guide

PostcardScene turns a small Linux computer and an HDMI screen into a
self-hosted photo frame. Show family albums, play home videos or rotate
through web pages. Set active hours and change the show from another
device. Your files stay on your own disks or network shares.

**V0 is in development.** These pages describe the current source.
Check [Releases](https://github.com/stef-k/PostcardScene/releases) for
available builds and use the guide at your version tag. Earlier prereleases
can have different installation steps and fewer controls.

## Get a picture on the screen

1. **Choose a system.** The [tested setup](display-hardware.md) uses a Pi 5,
   Ubuntu Server 26.04.1 ARM64 and a 1080p HDMI display.
   [Install the frame](operations/installation.md), enable playback and
   approve the folder containing your photos.
2. **Sign in.** [Connect from another computer](operations/installation.md#connect-from-another-device)
   to keep the current show playing. On the TV, press **F12** and choose
   [Set up frame](operations/runtime.md#setup-on-the-appliance). Local setup pauses the show.
3. **Choose photos.** Open **Presentations → Create your first presentation**.
   [Add a folder or individual photos](composition.md#prepare-a-photo-presentation).
   Preview your selection and choose **Save inactive**.
4. **Start the show.** Review the name and photos, then confirm **Show on frame**.
   If the screen stays dark, [check playback](operations/runtime.md#check-playback).

## Everyday tasks

| I want to… | Where to go |
| --- | --- |
| Change a show without interrupting it | [Edit a copy and save a draft](composition.md#prepare-a-photo-presentation) |
| Pause, skip or adjust sound | [On-screen controls](composition.md#local-playback-controls) |
| Show two portraits together, videos or websites | [Advanced presentations](composition.md#mix-photos-video-and-web-pages) |
| Add a network share or pick up new files | [Folders and sources](sources.md) |
| Check a file format | [Photos](composition.md#image-compatibility) · [Videos](composition.md#video-compatibility) |
| Set a bedtime or stay awake for guests | [Schedule and temporary overrides](operations/runtime.md#weekly-schedule-and-temporary-overrides) |
| Change how the TV sleeps or when the clock appears | [Display settings](operations/display.md) |

## Look after the frame

[Administration](operations.md) covers access, services, backups, restore,
updates and removal. Start with [troubleshooting](operations.md#troubleshooting)
if something goes wrong.

## Future plans and technical references

V0 shows one Widget per Scene. Multi-widget layouts, weather, Immich and
travel integrations are [future plans](roadmap.md).

For contributors, see [development and builds](development.md),
[architecture](architecture.md), [interface design](ui-design.md) and
[technical references](operations.md#technical-references).
