# Composition configuration

PostcardScene uses **Source → Widget → Scene → Sequence**. A Source describes
where content comes from; a Widget defines how that content is presented; a Scene
places a Widget on the display; a Sequence orders Scenes and controls progression.

The **Advanced** menu manages Sources, all four V0 Widget
kinds, single Scenes and Sequences. Settings includes playback selection. Saving these forms
configures durable state. The browser does not preview or test the content when
you save it. The separate runtime plays the active Sequence when managed playback
is enabled. See [playback selection](#select-active-playback-and-fallback-dwell).

## Prepare a photo presentation

Open **Presentations** from Overview. The installer must
[approve media roots](sources.md#before-adding-a-filesystem-source) for both
services and give the runtime read and traversal access. Use
[managed playback](operations/runtime.md#playback-worker-capability-89)
to display the selection. The web account needs no access to the photos.

Names can repeat. Match the reference beside the name across Presentations,
Settings and Advanced, even for identical choices. It follows the saved
presentation through edits, renaming, selection and restore. Matching short
references lengthen in groups of four and can shorten again when a match
goes away. Changing the Settings choice only proposes a switch until Save.

1. Choose **Create**, **Edit** or **Edit a copy**. Each starts an independent
   draft. Edit starts with the saved name and choices and is available only
   while the presentation is inactive. For the selected one, edit a copy.
   Use a browser with JavaScript enabled. The original and the selected
   presentation stay unchanged while you prepare.
2. Choose **Local** or **Network (NAS)** for an already mounted SMB or NFS
   folder. Open an approved root or enter an absolute path without links.
   Opening, Up, Back and the path links only move the browser.
   While changes save, the first folder request waits for the draft and
   overlap check. You can keep checking photos until opening starts.
   If a save fails or an overlap needs a decision, the folder stays put.
   Follow the message, then open the folder again.
3. Choose **Add folder** for all eligible photos directly inside it, or
   select **Include subfolders** first. For individual photos use **Browse
   photos** and check names. The list is limited. Enter the exact file name
   with extension and choose **Add photo** to reach an unlisted photo.
   Repeat across locations. Whole folders track additions after refresh.
   Individual picks follow replacements at the same name. To exclude photos
   from a folder, remove its rule and select the individual names you want.
4. Open **Selection** for paths and removal. Expand individual groups and
   page through long lists. One folder rule or one set of direct picks
   counts as a group. Before combining, allow up to 16 groups and 2,048
   individual photos, up to 768 per group.
5. Set a name, 1–86400 seconds per photo, Fit (whole photo) or Fill
   (center crop). In order takes one from each group in turn, advancing
   within each on its next turn. Shuffle varies the order.
6. **Preview photos** checks storage and shows one oriented 16:9 sample per
   group. Other picks may be unchecked. Unavailable names reflect only that
   preview. The next photo and screen shape may differ. If a check hits a
   limit, try a more specific folder. Each group needs an eligible photo.
7. **Save inactive** applies an Edit to the original. Create and Edit a copy
   save separate presentations. Success removes the draft. Other presentations
   keep their own settings and photos.
   Open **Review** later or use **Check again** after indexing. Restore
   missing files at their original names and [refresh the catalog](sources.md#refresh-the-catalog).
   Missing names stay selected and playback skips them until eligible again.
8. Only **Show on frame** switches the selection. Allow time for the normal
   playback boundary or idle retry and a possible brief black frame.
   Selection does not verify playback, resume Pause or override Sleep.
   Other arrangements remain available under **Advanced**. If the presentation
   or selection changed, review the latest choices before selecting again,
   including in Settings.

### Overlap and recovery

Review affected names and playback order before choosing **Use broader
folder** or **Keep narrower choices**. Removing a broader rule restores
the choices it covered. If combining would leave only unavailable picks,
**Keep both** preserves separate turns. Photos may repeat, including when
overlap is uncertain. After a change, check again and review new evidence.

Wait for **Draft saved** and its timestamp. **Close draft** waits for
pending changes. Closing the browser early can lose unacknowledged edits.
Resume, rename or delete drafts from Presentations. Deletion leaves saved
presentations and originals alone. Reopen even with storage offline, then
reconnect and check again. Remove and reselect changed locations.

Each draft has its own reference. The list shows a **Possible original**
or **New presentation** when the draft metadata allows it. Use **Resume**
to confirm before deciding which draft to keep. Renaming a draft
changes only its proposed name. If the original or frame selection changes,
or the original disappears, preview again. **Save as copy** creates a separate
inactive presentation under the name shown. Keep it, edit it or use the
optional “Copy of …” suggestion (up to 128 characters). Wait for the edit to
save and preview again after a name change. The frame selection stays unchanged.
If the selected Sequence is missing, saving is blocked. Keep the draft and
preview again after the frame selection is repaired. Deliberate Idle allows saving.

If a saved presentation is unavailable because a Widget or Source is missing,
ask your administrator to repair it. You can still resume drafts and work
with other presentations. Saving another presentation leaves the missing
Widget or Source reference untouched. Opening **Presentations** leaves the frame selection
and saved data unchanged.

After a failed selection, **Stay and retry** keeps all pending photo choices.
Retry or **Discard all unsaved selection changes** before removing another
group. Discard restores the last saved selection and keeps pending settings.
**Close draft** stays open on failure. **Leave** abandons pending changes.
Reloading can lose them too.

Wait for the draft check after an interruption. If saving stops, keep the
read-only tab open. Copy local values, open the latest draft separately and manually
reapply edits. Sign in and Resume after session expiry or restore.
A restored backup includes only changes through its capture. Always
preview again before saving.

A confirmed inactive save removes the draft without switching the frame.
A confirmed draft deletion leaves saved presentations and originals alone.
If the result is unknown or a draft is unavailable, check **Drafts** and
**Saved** before trying again. A missing draft cannot tell you which happened.

See [workspace and playback evidence](evidence/235-remote-photos.md#unified-workspace-252).

## Configure a Widget

First add a Source in **Sources**, then open **Widgets** and choose the explicit
**Add Image**, **Add Portrait pair**, **Add Video** or **Add Web view Widget** link.
Enter a name, select a compatible Source and set the options below. Sources marked
**Disabled** remain selectable: disabling preserves configuration, but disabled
content is not eligible for playback. These selectors show names and kinds;
filesystem paths and web URLs remain in Sources.

| Widget kind | Source kinds | Options |
| --- | --- | --- |
| Image (`image`) | Local or mounted directory | Fit: contain (default) or cover |
| Portrait pair (`portrait_image_pair`) | Local or mounted directory | Fit: contain (default) or cover |
| Video (`video`) | Local or mounted directory | Enable audio: off by default; volume: integer 0–100, default 50 |
| Web view (`web_view`) | Web URL | No Widget-specific options; edit the URL in Sources |

Video output-device policy belongs to the host/runtime, not the Widget. Widget
forms do not configure selection order, shuffle, duration or raw JSON.

Use **Edit** to change the name, Source, options or enabled state. The kind is fixed:
to replace image behavior with video or web behavior, create a new Widget and
reassign the Scene. A missing compatible Source prevents saving and links back to
Sources; saving never creates a placeholder Source.

### Image compatibility

**Contain** (the default) shows the whole photo, with black where its aspect
ratio leaves unused space. Choose **Cover** to fill the region and crop evenly
around the center. In a portrait-pair Widget, two consecutive eligible portraits
share equal columns, and the same fit is applied within each column. A landscape
or square appears alone. A portrait followed by a non-portrait appears alone
and does not skip the next photo. An unpaired final portrait in ordered playback
appears alone before the list starts again.

The catalog discovers filenames by extension, but a catalog entry (even one with
ready metadata) does not guarantee playback. These are representative results
from the installed Google Chrome Stable ARM64 SceneCanvas on Ubuntu Server
26.04.1 and Raspberry Pi 5 at native 1080p HDMI.

| Discovered candidate | Reference playback result |
| --- | --- |
| JPEG (`.jpg`, `.jpeg`) | Plays. Camera EXIF rotation tested. |
| PNG (`.png`) | Plays. Transparent areas composite over black. |
| WebP (`.webp`), AVIF (`.avif`) | Representative still files play. |
| GIF (`.gif`), BMP (`.bmp`) | Representative still files play. Animated playback is not qualified. |
| TIFF (`.tif`, `.tiff`) | Catalog recognized the sample, but Chrome did not decode it. |
| HEIC/HEIF (`.heic`, `.heif`) | The HEVC-based sample did not pass catalog metadata and was not sent to Chrome. |

Use JPEG, PNG or WebP for normal photo playback on the reference path. These
results are not an allowlist or a guarantee for every file variant. HDR, other
color pipelines and native 4K HDMI have not been qualified for photos.

PostcardScene sends original files, including embedded ICC profiles, to Chrome
without converting or rewriting them. Chrome handles orientation, color and
scaling. The tested SDR profile conversion is not TV calibration. A very large
image may be excluded by catalog safety checks. Missing files, unavailable
mounts and decode failures are skipped, with black output if nothing can play.
If you replace files in a Source, [refresh the catalog](sources.md#refresh-the-catalog).
See the [Pi evidence](evidence/59-pi-images.md) for measurements and limits.

### Video compatibility

Saving a Video Widget does not test its files. Catalog entries and filename
extensions are not playback guarantees. The installed native Chrome SceneCanvas
on Ubuntu 26.04.1 ARM64 and Raspberry Pi 5 qualifies the following representative
1920×1080 at 30 fps files. Both use 8-bit 4:2:0 and software decode.

| Container | Video | Audio |
| --- | --- | --- |
| MP4 | H.264 High Profile, Level 4.1 | Stereo AAC-LC or no track |
| WebM | VP9 Profile 0 | Stereo Opus |

These are tested combinations, not a decoder allowlist or a maximum-bitrate
guarantee. See the [Pi evidence](evidence/76-pi-video.md) for tested limits,
local and SMB media, and the difference between HDMI routing and audible
observations. NFS performance, other codec/profile/distro combinations, HEVC,
and native 4K video are not qualified. Native 4K HDMI remains a separate,
non-blocking display qualification in #194.

The integrated player will skip an unsupported or failed video and continue
with eligible content, or blank the display if none remains. PostcardScene
leaves originals intact. It does not convert them or require prepared copies.
The host must mount network storage before playback. A missing mount does not
fall back to local files at the mount point.

## Configure a single Scene

Open **Scenes → Add single Scene**. Enter a name, choose one existing Widget for
the **main** region, optionally enter a duration and choose whether it is enabled.
All current Widget kinds, including disabled Widgets, are selectable. If no Widget
exists, add one before saving.

The layout is fixed to **single**. Editing replaces the one main placement and
Scene fields together; it does not change the selected Widget or its Source.

Leave duration blank for no fixed Scene dwell, or enter an integer **1–86400**
seconds. The timing contract gives a Sequence membership's duration override
precedence over Scene duration. Without either, images/portrait pairs/web use the
application default dwell (initially 30 seconds), while video uses natural
completion. Explicitly timed video finishes at end of file or the duration limit,
whichever comes first. This is progression timing, not panel/burn-in protection;
these forms do not activate a runtime. Configure fallback dwell in Settings.

Existing `split_vertical` and `split_horizontal` Scenes remain intact and are
listed as **Not executable in V0 — reserved for future composition**. There is no
split editor or automatic conversion. Create a single Scene for V0 instead.

## Configure a Sequence

Open **Sequences → Add Sequence**. Enter a name, choose **Ordered** or **Shuffle**,
and add at least one single Scene occurrence. Ordered follows the configured
occurrence order; Shuffle varies the occurrence order during playback without
rewriting configuration. Neither mode saves a playback cursor, shuffle seed or
history. Disabled single Scenes remain selectable and are marked **Disabled**.

Match the Scene number at the start of each choice to **Advanced → Scenes**.
Numbers identify current entries and can be reused after deletion.
If a choice becomes invalid, review the current Scene and choose it again
or remove the occurrence. Retrying Save keeps the rejected choice invalid.

The same Scene can appear repeatedly. Each row is a separate occurrence with its
own position and optional duration override; adding a duplicate never merges rows.
Use **Add occurrence**, **Remove occurrence**, **Move Up** and **Move Down** to
prepare the draft, then **Save Sequence** to save all fields and the complete
ordered list together. The ordering buttons do not save; **Cancel** discards the
draft. No dragging or JavaScript is required. Each save may replace occurrence
identities; identities remain stable between saved configuration changes.

Advanced lets you edit the selected Sequence directly. Saving can change
what plays. If the Sequence, its dependencies or the frame selection changed
since you opened it, Save refuses the edit and keeps your entries on screen.
Open **Sequences** in another tab to review the current configuration before
reapplying changes. Reopen **Edit** for a fresh deletion review after using
the ordering controls or after a failed Save. Keep the editor open in a
separate tab to preserve unsaved changes.

Ordinary media steps use relative-path order in an ordered Sequence. Occurrences
that use the same Widget share its media stream. For example, two occurrences of
the same image Scene can show different images. Portrait-pair Widgets use two
consecutive portraits when possible and keep an unpaired lookahead for the next
step. In ordered playback a pair does not straddle the end of the list.

Shuffle visits every configured occurrence once per cycle, including duplicate
Scenes. Media shuffle is separate. It remembers up to 32 consumed identities per
Widget and relaxes the oldest exclusions as needed, avoiding an immediate repeat
when another candidate exists. Large libraries are not played as a full permutation.

Leave an occurrence's duration override blank to defer to Scene timing, or enter
**1–86400** seconds. Timing precedence is **membership override → Scene duration →
default image/portrait-pair/web dwell or natural video completion**. An override
does not change the reusable Scene's duration. Timed video may finish sooner at
end of file.

Split layouts cannot be selected as new V0 memberships. Existing split occurrences
remain visible on the list and in their original edit rows, marked **Not executable
in V0**. They are reserved for future composition. To save an edited Sequence,
explicitly remove or replace every unsupported occurrence with a single Scene;
opening, moving or cancelling the draft never drops or converts stored rows.

## Select active playback and fallback dwell

In **Settings**, choose an **Active Sequence** and **Save active selection**, or
choose **None / Idle** to intentionally select no playback. There is no automatic
first-Sequence fallback. A disabled Sequence may remain selected, but is ineligible
until re-enabled; disabling does not erase selection or its occurrences.

Set **Fallback Scene dwell in seconds** with **Save fallback dwell**. Its default
is **30 seconds**, and accepted values are integers **1–86400**. It applies only
to otherwise untimed image, portrait-pair and web Scenes, not untimed video. This
normal progression setting is separate from the
[maximum static duration](operations/display.md#utility-screensaver-115).
Each Settings button saves only its own setting.

The playback worker consumes active/composition changes at its next display-step
or bounded idle reevaluation. Configuration saves do not send commands to the
runtime or launch/stop Chromium or media; they do not promise an instant
on-screen change. Managed playback is off by default. See the
[runtime guide](operations/runtime.md#playback-worker-capability-89) for Ubuntu
ARM64 activation and local controls.

## Disable and delete

Disable through the edit form to preserve configuration and references. Disabling
a Widget does not disable its Scene or Source; disabling a Scene does not alter its
Widgets or Sequence memberships.

A Widget referenced by any Scene cannot be deleted. A Scene referenced by any
Sequence cannot be deleted, even when the referring object is disabled. Remove or
reassign the reference first using the owning Scene or Sequence edit form.

Unreferenced single Scenes can be deleted from their edit page. Future split
Scenes have a delete action on the list, subject to the same restriction. Deleting
a Scene removes only its placements; deleting a Widget preserves its Source and
media catalog. Neither action deletes original media.

In **Presentations** or **Advanced → Sequences → Edit**, choose **Delete**
and check the saved name before confirming. Cancel keeps unsaved editor values.
For the selected presentation, first choose another Sequence or **None / Idle**
in **Settings**. Pause, Sleep, disabling playback and unavailable media do
not deselect it.

Deletion removes only the inactive Sequence and its occurrences. Scenes,
Widgets, Sources, catalog entries, original media and drafts stay. An edit
draft whose target disappeared can still be reviewed and saved as a copy.
If confirmation is stale, reopen the list and review again. If the connection
drops, check the list before retrying.

## Local playback controls

The common on-display panel provides **Previous**, **Play/Pause** and **Next**
above images, video and web content. Previous retraces up to 32 transient display
steps. Next first returns through existing history before selecting new content.
An unavailable historical image, pair or video is skipped, and a web Scene uses
its currently configured URL. Pause holds automatic
progression and remaining dwell: images remain static, web pages keep their own
scripts/timers running, and video pauses. Previous/Next while paused select and
hold the target; a new video starts paused. Restart begins a fresh unpaused epoch.

Controls are hidden initially and hide after **5 seconds** without local activity,
even while paused. On-screen button activity resets the timer; playback
status updates do not. Move the pointer to, click, or touch the **bottom 8 logical
pixels** to reveal the panel. Pointer movement elsewhere on content does not reveal
it. The edge hotspot is disabled while the panel is visible or output is suppressed.

Seek buttons appear only for seekable active video; mute and volume buttons appear
only when video audio control is available. Unsupported actions do not interrupt
image/web playback. Unknown mute/volume state is unavailable rather than guessed.
Video is silent by default. Saving **Enable audio** only opts that Widget in.
The host must [configure its HDMI output](operations/runtime.md#video-hdmi-audio-76),
and the active Chrome player must open that output. Playback stays silent
when the clip has no audio track or the designated output cannot be used.
If an opted-in clip starts at volume zero, **Volume +10** can try the configured
route. The other audio controls appear once the route is confirmed.
The appliance uses the on-screen controls instead of the former compositor
playback shortcuts. Those reserved keys are inert because delayed invocations
cannot prove when the original key action happened. There is no remote web
playback API. The [mixed-Sequence qualification](evidence/94-pi-mixed-sequence.md)
records the earlier native input baseline and its physical-peripheral limits.

The #115 clock/date screensaver uses the bottom-edge hotspot and on-screen controls.
Click or touch the saver hotspot to try to reveal the retained presentation
without changing Pause. Moving the pointer within the hotspot can show only
the controls. Pointer entry alone, a parked pointer or controls auto-hide
does not reveal held content or reset its age. Previous/Next navigate once
and preserve Pause, without choosing the expired content. Play/Pause toggles
once and tries to reveal the held presentation in the resulting state.
A successful deliberate reveal can restart the static interval. An outage
does not reset it. While paused, only the unexpired held presentation can
return automatically, and it must be ready and safe to show before its original
deadline. Otherwise the saver remains available. Actions for a retired saver
do not carry over to recovered or woken media. Seek/audio controls are
unavailable on the saver. Scheduled Sleep still disables all local controls.
