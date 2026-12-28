# Create and play presentations

[User guide](index.md) · [Administration and troubleshooting](operations.md)

Open **Presentations** to create a photo show or [arrange a rich show](#arrange-a-rich-show).
[Advanced](#mix-photos-video-and-web-pages) also supports existing single Scenes. Already playing? Jump to
[on-screen controls](#local-playback-controls) or [change the active show](#select-active-playback-and-fallback-dwell).

## Prepare a photo presentation

Open **Presentations** from Overview in a browser with JavaScript enabled.
If there are no approved folders, ask the installer to
[allow your media folder](sources.md#before-adding-a-filesystem-source)
and [enable playback](operations/installation.md#enable-the-frame).

For example, to show a holiday album, choose **Create photo show**,
choose **Browse folders** and open your holiday folder under **Local**. Choose **Add folder**,
name it **Summer**, set 10 seconds per photo and choose **Fit**.
Choose **Preview photos**, then **Save inactive**. Open **Review**, check
the name and confirm **Show on frame**. [Check playback](operations/runtime.md#check-playback)
if you don't see the album.

### Change the selection

Names can repeat. Match the reference beside the name when comparing
Presentations, Settings and Advanced. To change the current show while
it plays, open the editor remotely and choose **Edit a copy**.

1. Choose **Create**, **Edit** or **Edit a copy**. Each starts a separate
   draft. Edit starts with the saved name and choices and is available only
   while the presentation is inactive. For the selected one, edit a copy.
   Preparing a draft leaves saved presentations unchanged.
2. In an empty draft, **Browse folders** takes you to the approved choices
   without opening or selecting a folder. Choose **Local** or **Network (NAS)** for an already mounted SMB or NFS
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
8. Confirm **Show on frame** to switch. The current item may finish first
   and the frame may briefly go black. Check Pause and Sleep if nothing
   appears. If someone changed the selection, review the latest choices
   and confirm again.

### Preview a video without changing the show

Open a folder in the photo editor. If the photo list is open, choose
**Skip to Videos** to move past it without losing your checks. Under **Videos**, choose **Play** or
enter the exact filename if the list is incomplete. Playback starts muted
in your browser. You can unmute, seek or replay. Choose **Stop** when done.
Browser support varies. Previewing a video does not add it to the photo show.

### Overlap and recovery

Review affected names and playback order before choosing **Use broader
folder** or **Keep narrower choices**. Removing a broader rule restores
the choices it covered. If combining would leave only unavailable picks,
**Keep both** preserves separate turns. Photos may repeat, including when
overlap is uncertain. After a change, check again and review the new preview.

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

If a saved presentation is unavailable because a Scene, Widget or Source is missing,
ask your administrator to repair it. You can still resume drafts and work
with other presentations. Saving another presentation leaves the missing
reference untouched. Opening **Presentations** leaves the frame selection
and saved data unchanged.

After a failed selection, **Stay and retry** keeps all pending photo choices.
Retry or **Discard all unsaved selection changes** before removing another
group. Discard restores the last saved selection and keeps pending settings.
**Close draft** stays open on failure. **Leave and abandon pending changes** discards pending changes.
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

## Arrange a rich show

Choose **Presentations → Create rich show**. For a photo with a caption,
preview **Background and panel**, then choose **Apply layout**.
Select the bottom slot in **Layers**, choose **Photo**, then select a
saved folder and **Cover**. Select the top slot, choose **Text panel**
and enter the caption. **Add Source** saves a separate folder or website
that remains available if you discard the draft.

- Use **Choose photos** to pick individual files. If the Source includes
  subfolders, open a folder and use **Up** to return. Your picks stay
  selected as you browse. **Use whole folder** clears them after confirmation.
- Use **Arrange** to drag a box or resize it by a corner. **Snap** helps
  align nearby edges. For exact placement, enter X, Y, Width and Height
  as percentages and choose **Apply**. **Cancel** restores the last box.
  Select a hidden layer by name, then use **Forward** or **Backward**.
- A Scene fits four layers, one video and up to four photos. A portrait
  pair counts as two and a strip as three. A strip spreads its available
  photos across the longer side. **Contain** shows the entire picture
  with black bars. **Cover** crops around the center.
- Choose a preview target to check cropping, text and overlap. Video
  samples play muted on request. Web pages always occupy a separate
  full-screen Scene and stay offline during preview.
- Add Scenes in playback order. **Override seconds** takes priority
  over Scene seconds. A video ends the entire Scene when it finishes
  or reaches that limit. With no playable video and no explicit limit,
  Settings supplies the duration. Previous, Next and Pause affect the
  whole Scene. Repeated photos and captions keep their static age.

Choose **Review**, check the warnings and **Save inactive**. This creates
a separate show. Wait for any new folders to finish scanning, check the
current and proposed selections, then choose **Show on frame**. Sleep
and local setup still take priority. Check **Overview** for the observed
layers. If a file disappears, other layers can keep playing. Check the
Source, refresh its catalog and wait for the next ordinary visit.

Use **Edit a copy** to change a rich show. To bring over older work,
choose **Review as rich copy** or **Use in new draft** in Scenes.
Include or remove each previously skipped split. Replace or remove
empty slots left by disabled or incompatible content. Originals remain
unchanged. To change the selected show's folder, create a separate Source
or select another show or Idle first. If you disable a selected rich show,
switch away, enable it in Advanced and review it again in Presentations.

Deleting an inactive show preserves its Scenes, Widgets and Sources.
In **Advanced**, delete any unwanted Scenes first, then their Widgets.
You can remove the Source once no Widget uses it. Original files stay in place.

## Mix photos, video and web pages

From **Saved** in Presentations, follow **Advanced → Sequences** to find
disabled Sequences and arrangements outside the guided photo editor.
Opening the list leaves the frame selection unchanged.

Use **Advanced** to build a repeating show. A **Source** tells the player
where to look, a **Widget** tells it how to display the content, a **Scene**
puts one Widget on screen and a **Sequence** orders the Scenes.

For example, alternate a portrait pair, a home movie and a weather page.

1. In [Sources](sources.md#add-or-edit-a-source), add your album and video
   folders. Add a Web URL Source for a page that works without signing in.
   Wait for the folder scans to finish.
2. In [Widgets](#configure-a-widget), create a **Portrait pair** for the
   album, a **Video** for the clips and a **Web view** for the page.
3. In [Scenes](#configure-a-single-scene), add one single Scene per Widget.
   Set portraits to 15 seconds and the page to 30. Leave the video duration
   blank so each clip can finish.
4. In [Sequences](#configure-a-sequence), choose **Ordered**, add those
   Scenes in order and save. In **Settings**, choose this **Active Sequence**
   and **Save active selection**. Each turn shows one item or pair from
   the folder, so the first album does not have to finish before the movie.

## Configure a Widget

Add a [Source](sources.md) first. In **Advanced → Widgets**, choose
**Add Image Widget**, **Add Portrait pair Widget**, **Add Video Widget**
or **Add Web view Widget**. Enter a name, select a compatible Source and
set the options below. A disabled Source can be selected but cannot play.

| Widget kind | Source kinds | Options |
| --- | --- | --- |
| Image | Local or mounted directory | Fit: contain (default) or cover |
| Portrait pair | Local or mounted directory | Fit: contain (default) or cover |
| Video | Local or mounted directory | Enable audio: off by default; volume: integer 0–100, default 50 |
| Web view | Web URL | No Widget-specific options; edit the URL in Sources |

For video sound, also [set up HDMI audio](operations/runtime.md#hdmi-audio).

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
from the tested Chrome browser on Ubuntu Server
26.04.1 and Raspberry Pi 5 at native 1080p HDMI.

| Format | Result on the tested Pi |
| --- | --- |
| JPEG (`.jpg`, `.jpeg`) | Plays. Camera EXIF rotation tested. |
| PNG (`.png`) | Plays. Transparent areas composite over black. |
| WebP (`.webp`), AVIF (`.avif`) | Representative still files play. |
| GIF (`.gif`), BMP (`.bmp`) | Representative still files play. Animation remains unverified. |
| TIFF (`.tif`, `.tiff`) | Catalog recognized the sample, but Chrome did not decode it. |
| HEIC/HEIF (`.heic`, `.heif`) | The frame could not read the sample. |

Start with JPEG, PNG or WebP. Individual files can vary. HDR and native
4K HDMI remain unverified.

PostcardScene sends original files, including embedded ICC profiles, to Chrome
without converting or rewriting them. Chrome handles orientation, color and
scaling. You may still need to adjust the TV’s color settings. A very large
image may be excluded by catalog safety checks. Missing files, unavailable
mounts and decode failures are skipped, with a clock or blank screen if nothing can play.
If you replace files in a Source, [refresh the catalog](sources.md#refresh-the-catalog).

### Video compatibility

Saving a Video Widget does not test its files. Catalog entries and filename
extensions are not playback guarantees. The tested Chrome browser
on Ubuntu 26.04.1 ARM64 and Raspberry Pi 5 played these example
1920×1080 at 30 fps files. Both use 8-bit 4:2:0 and software decode.

| Container | Video | Audio |
| --- | --- | --- |
| MP4 | H.264 High Profile, Level 4.1 | Stereo AAC-LC or no track |
| WebM | VP9 Profile 0 | Stereo Opus |

For best results, start with these combinations. Other bitrates, codecs
(including HEVC), NFS performance and native 4K video remain unverified.
See the [hardware guide](display-hardware.md) for HDMI limits.

The player will skip an unsupported or failed video and continue
with eligible content, or show the clock or a blank screen if none remains. PostcardScene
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
seconds. A duration set in the Sequence takes priority over the Scene.
With neither set, images, pairs and pages use the default in Settings
(initially 30 seconds). A video ends when the clip finishes or its time
limit is reached, whichever comes first.

Existing split Scenes remain intact and are
listed as **Not executable in V0 — reserved for future composition**. They stay skipped until you explicitly include them in a new rich copy.

## Configure a Sequence

Open **Sequences → Add Sequence**. Enter a name, choose **Ordered** or **Shuffle**,
and add at least one single Scene occurrence. Ordered follows the configured
occurrence order; Shuffle varies the occurrence order during playback without
rewriting configuration. Restarting the player clears the playback position and history. Disabled single Scenes remain selectable and are marked **Disabled**.

Match the Scene number at the start of each choice to **Advanced → Scenes**.
Numbers identify current entries and can be reused after deletion.
If a choice becomes invalid, review the current Scene and choose it again
or remove the occurrence. Retrying Save keeps the rejected choice invalid.

The same Scene can appear repeatedly. Each row is a separate occurrence with its
own position and optional duration override; adding a duplicate never merges rows.
Use **Add occurrence**, **Remove occurrence**, **Move Up** and **Move Down** to
prepare the draft, then **Save Sequence** to save all fields and the complete
ordered list together. The ordering buttons do not save; **Cancel** discards the
draft. No dragging or JavaScript is required.

Advanced lets you edit the selected Sequence directly. Saving can change
what plays. If the Sequence, its dependencies or the frame selection changed
since you opened it, Save refuses the edit and keeps your entries on screen.
Open **Sequences** in another tab to review the current configuration before
reapplying changes. Reopen **Edit** for a fresh deletion review after using
the ordering controls or after a failed Save. Keep the editor open in a
separate tab to preserve unsaved changes.

In an ordered Sequence the player sorts files by relative path. Occurrences
that use the same Widget share its media stream. For example, two occurrences of
the same image Scene can show different images. Portrait-pair Widgets use two
consecutive portraits when possible and save the next landscape photo for its own turn. In ordered playback a pair does not straddle the end of the list.

Shuffle visits every configured occurrence once per cycle, including duplicate
Scenes. For each Widget the player also avoids recently shown items
(up to 32) when possible. A large album may repeat a photo before all
photos have appeared.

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
[maximum static duration](operations/display.md#clock-screensaver).
Each Settings button saves only its own setting.

Allow time for the current item to finish or for the player to retry.
If nothing appears, [check playback](operations/runtime.md#check-playback).

## Disable and delete

Disable through the edit form to preserve configuration and references. Disabling
a Widget does not disable its Scene or Source; disabling a Scene does not alter its
Widgets or Sequence memberships.

A Widget referenced by any Scene cannot be deleted. A Scene referenced by any
Sequence cannot be deleted, even when the referring object is disabled. Remove or
reassign the reference first using the Scene or Sequence edit form.

Unreferenced single Scenes can be deleted from their edit page. Deleting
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

Move the pointer to the **bottom edge** or click or touch there to reveal
the controls. They hide after five seconds of inactivity.

- **Previous** goes back through the last 32 steps, skipping missing media.
  A website opens at its current address.
- **Next** moves forward through that history, then picks a new item.
- **Play/Pause** holds or resumes the show. You can step through items
  while paused. A website can still update itself. Restarting the player
  clears history and resumes automatic playback.
- **Seek** is available for videos that support it. Mute and volume
  controls depend on [HDMI audio](operations/runtime.md#hdmi-audio).
  If an audio-enabled clip starts at volume zero, try **Volume +10**.

Use these controls on the frame itself. In a web browser you can change
the selection and check status.

On the [clock screen](operations/display.md#clock-screensaver), click or
touch the bottom edge to try to bring back the picture. Hovering only
shows controls. **Previous** and **Next** preserve Pause. During Sleep,
local controls are unavailable.
