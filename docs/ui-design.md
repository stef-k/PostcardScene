# UI design

PostcardScene is a quiet, image-led display appliance. Photography, video and maps
provide the visual richness; the interface provides clear hierarchy and restraint.
This is the design authority for later UI work, not a component catalogue.

Start with [task layout](#task-layout), then follow the relevant journey
for [local setup](#setup-on-the-appliance-239), [photo selection](#one-workspace),
[rich shows](#rich-scenes-workflow), [preview fitting](#whole-frame-preview)
or [projected text](#projected-scenes-and-information-overlays).

## Control interface

The Flask/Jinja control interface uses Bootstrap 5.3.x, pinned initially to 5.3.8,
for layout and component primitives. PostcardScene CSS loads after Bootstrap and
adapts its CSS custom properties through a small `--psc-*` semantic token layer.
Bootstrap is infrastructure, not the product identity.

Dark is the default, even when the browser's operating-system preference is light.
An explicit **Light theme** toggle uses Bootstrap's `data-bs-theme` mechanism; its
pressed state means light is selected. The browser stores this presentation-only
choice in `localStorage` under `postcardscene.control-theme`. Only `light` and
`dark` are meaningful; absent, invalid or unreadable preferences default to dark.
Clearing site storage resets the preference. Storage failure still permits a
page-local switch. With JavaScript disabled, the switch is hidden and the shell
remains usable in dark mode. Native modules apply saved preferences after parsing,
so a saved light preference may briefly show the dark default during loading.

The preference does not change application settings, server state, or projected
scene styling. Authentication and settings behavior belong to their owning issues.

Use charcoal/slate surfaces and one restrained cool accent in dark mode. Light
mode uses pale neutral backgrounds, opaque white surfaces and a darker cool accent.
Control forms, diagnostics, errors and tables should have predictable, mostly
opaque surfaces. Do not turn every control card into a translucent panel.

Current tokens in `web/static/control.css` cover body, surface, elevated surface,
primary/muted text, accent, focus, border and radius. Reuse these semantic roles
before introducing more tokens. Exact color values may evolve with real UI needs.
Bootstrap's spacing utilities are sufficient for the current shell; avoid a
parallel spacing system or speculative component classes.

### Shared control patterns for V1.1

Keep **Presentations** in the main navigation and **Sources**, **Widgets**,
**Scenes** and **Sequences** under **Advanced**. Open the disclosure on
entry to its pages, including forms. Show the current section by more than
color and expose it to assistive technology. Keep the disclosure operable.
Beside the saved list, even when empty, explain that guided editing covers
supported photo shows and link directly to **Advanced → Sequences** for
disabled or other unsupported arrangements. Preserve specific repair guidance.

Use one page heading and a consistent heading/action row on lists. Wrap
actions in reading order. Give the next step primary emphasis, group equivalent
creation choices together and keep secondary and destructive actions distinct.
On forms keep visible labels, associated inline errors and submitted values.
After invalid submission focus the first invalid field or a linked summary.
Keep operation errors actionable and separate from polite progress and success
messages. Preserve the [editor recovery rules](#autosave-feedback).

In both themes require 4.5:1 for enabled normal-size outlined button text
against its rendered background at rest, hover, keyboard focus and press,
including destructive actions. Keep unchecked photo borders at least 3:1
against both interior and surroundings at rest and on focus. Preserve a visible
keyboard outline and distinct checked mark. Keep full confirmation targets
and actions in flow, including long unbroken names at 320 CSS px.

### Task layout

Apply the [V1.2 findings](evidence/315-ui-journeys.md) as surfaces change.
Use familiar Bootstrap controls, shared fields, theme buttons and spacing
utilities. Follow the [rendered journey checks](development.md#rendered-journey-checks).

- Keep Overview and Presentations easy to reach. Use consistent links
  between Settings, Schedule, Display and Backup with task names and a
  clear way back. Keep Advanced composition discoverable. At narrow widths
  use a compact disclosure for secondary destinations that still identifies
  the current section. Keep local Return guidance visible on entry.
- Align configuration headings and forms to the same grid edge. Use one
  page title, h2 task headings, body-size labels and subordinate help.
  Keep field, hint and error closer together than separate field groups.
  Use the same card padding at a given breakpoint. Avoid introductory
  banners that push the first decision out of view.
- Lead each task with a short saved-state summary. Distinguish proposed
  values and live observations. Group related fields and their scoped
  action together, for example timezone with **Save timezone**. Keep
  cancel or return secondary and destructive operations apart. Disclose
  detailed diagnostics and uncommon options on demand. Leave prerequisites,
  failure, stale state and consequences visible, including when collapsed.
- Allow vertical scrolling for lists and long forms. At 1366×768 a
  timezone change should show the field, hint and save together. At
  320×680 submit “Athens” and reach the visible error by focus without
  searching. Correct it and verify Schedule reflects the saved timezone.
  On multi-section pages provide direct jumps to tasks and back without
  losing edits. Reuse the photo workspace pattern where appropriate.

## V0 user journeys and help

Make the first presentation and everyday content changes discoverable from the
authenticated control interface. Guide users through browsing an approved local
or mounted directory, inspecting eligible items, adding whole folders or
individual photos across folders, and previewing representative media. Keep
direct path entry and advanced forms
available. The common path does not require a separate editing visit for every
composition object.

Keep draft edits isolated from the active presentation, including its shared
dependencies. Use the same setup flow locally and remotely. Remote admin UI,
errors and previews stay on the phone or computer and leave playback unchanged.
Explicit local setup temporarily uses the appliance display and suppresses
playback and audio. Provide a visible return action that leaves the active
selection intact. Make activation an explicit confirmation separate from
preview and inactive save. Respect scheduled Sleep and allow a brief black
frame at the switch. Distinguish configured selection from confirmed playback,
and label unavailable or stale status honestly.

Use short inline guidance and actionable empty/error states. Link to the exact
help section for tasks that need more explanation, such as an unavailable NAS or
a host-only prerequisite. Keep important next steps visible without relying on
tooltips. Verify the common journeys at desktop and narrow/mobile sizes with
keyboard access, visible focus and understandable feedback. Reuse the control
shell and components. The [V0 usability epic](https://github.com/stef-k/PostcardScene/issues/211)
owns scope and acceptance evidence.

### Setup on the appliance (#239)

Offer **Set up frame** in trusted controls on awake Idle, playback and scheduled Screensaver.
Make keyboard and pointer confirmation discoverable, with visible focus and
time to act. Experimental input timings are not accessibility requirements.
Keep **Return** reachable through trusted controls throughout,
including login, errors and fullscreen preview. Explain how to reveal it.

Use the same login, editor, preview controls and permissions. **Save inactive**
and Return leave selection untouched, including intervening remote changes.
Keep acknowledged drafts under normal recovery rules. Warn about pending
edits before voluntary departure when possible and at the inactivity warning.
Never claim unacknowledged edits are saved or block Return
or expiry waiting for a save. [Sleep waits for local use to end](architecture/operating-modes.md#local-use-and-inactivity).

Only the guided **Show on frame** confirmation committed for this visit
automatically ends setup on selection. With healthy authority, report known
failures in setup with a recovery action. Remote activation cannot enter or
dismiss setup. In Advanced Settings, **Save active selection** persists even
Idle or a disabled Sequence and leaves setup open. Show “Active selection
saved.” on success. Return honors the latest durable selection under normal
availability and schedule rules. Never promise visible playback on commit.

## Prepare photos (#246 design)

The [operator guide](composition.md#prepare-a-photo-presentation)
describes the unified workspace delivered by #252. **Opening a folder
only browses**. Add whole folders explicitly and mix them with exact picks.

For #247, let administrators browse and play any accessible recording
without adding its folder. Start muted on deliberate Play. Provide responsive
native controls for pause, seeking both ways, unmuting, replay and fullscreen
where supported. Include Stop and allow playback through completion.
Explain storage and format failures inline and keep photo choices usable.
If Play confirms a Local folder is reserved for Network, announce how to
choose Network (NAS), reopen the folder and select the video again.
Preview never changes membership or activates a presentation.

### Interaction research

These are comparisons of documented workflows, without hands-on usability
testing. Adopt the smallest useful part of each.

- [Bridge collections](https://helpx.adobe.com/bridge/desktop/organize-and-find-files/organize-files-and-folders/use-collections.html)
  bring files from different disks together and reveal their original folder.
  Keep location and a return link on every group. The path costs space but
  distinguishes two folders called Trips.
- [Lightroom Classic Quick Collection](https://helpx.adobe.com/lightroom-classic/desktop/organize-photos-in-lightroom-classic/photo-collections.html)
  separates temporary membership from the current view. Make removal equally
  reversible by adding again, with visible controls instead of hover or a shortcut.
- [Dolphin](https://docs.kde.org/stable_kf6/en/dolphin/dolphin/dolphin-view.html)
  lets a click toggle membership in selection mode.
  [iPhone Photos](https://support.apple.com/en-gb/104967) supports tapping
  several items after Select. Keep the easy successive taps. Persistent checks
  take a little more room but avoid mode mistakes, drag gestures and modifiers.
- Follow the [WAI disclosure pattern](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
  for long lists. One extra expansion keeps hundreds of names out of the
  keyboard path to Preview. Keep counts and problems visible when collapsed.

### Presentations and draft recovery

Keep unfinished work separate from the selected and saved presentations.
Use the same actions at both widths. Stack the desktop row on narrow screens.

```text
Presentations                                     [Create]
Selected for frame · Morning · 02AF-91E3 [Review] [Edit a copy]
Drafts · newest changes first
Summer · Draft A904-261D   Modified 15 Dec 2026 14:32 EET   [Resume] [Rename] [Delete]
[Previous] [Next]
Saved · inactive
Winter · 35B2-E4AC               [Review] [Edit] [Edit a copy]

Narrow
Drafts
Summer · Draft A904-261D
Editing Winter · 35B2-E4AC
15 Dec 2026 14:32 EET
[Resume] [Rename] [Delete]
[Previous] [Next]
```

Pair every saved name with the first eight uppercase hexadecimal digits of
its immutable instance, in groups of four. Extend matching prefixes by four
digits until distinct across all stored Sequences, including disabled ones.
Use the same rule for draft IDs on the current page. References are display
only and never enter a proof or identify a write. Include them in action
names after the visible verb. Lead native Settings choices with the reference
and repeat the proposed choice in wrapping text before Save.

Show configured picks or whole-folder scope and effective timing on guided
cards. Use occurrence count and mode for general Sequences. Describe both
sides of activation and the stored deletion target in the proof’s snapshot.
Show the proposed draft name separately from its current original. Match
both ID and instance and report changed or unavailable context conservatively.
Keep list hints tentative until Resume validates the draft. Only preview
and save decide eligibility.

**Create** starts an empty draft with configured defaults. **Edit a copy**
on any supported presentation, including the selected one, starts a new
draft with “Copy of …”, all choices in order and effective settings.
Neither changes the original. Show “Untitled draft” for an empty name.
**Rename** edits the proposed presentation name inline with Apply and
Cancel. Only activating Apply saves the name. Pressing Enter in the field
does nothing. Cancelling Delete preserves pending Rename text. Cancelling Rename
returns focus to Rename without saving. With scripts it restores the saved
name. Without scripts the open summary becomes Cancel and closing it leaves
the unsaved text in the field if reopened on the same page. **Resume**
restores acknowledged choices and fields even when the NAS is offline.
Show unresolved locations and request a new preview.
**Delete** asks “Delete the Summer draft? Saved presentations and original
photos will stay.” Offer Cancel first and Delete draft. On success focus
the next draft or Create. On failure retain the row and explain recovery.
Only saved presentations offer playback actions. **Edit** opens the same
workspace for an inactive presentation and identifies the original separately
from the proposed name. For inactive saved presentations, both interfaces
confirm the stored name and reference. Guided deletion explains that original
photos and videos, other presentations and drafts stay. Advanced can also
name the retained dependencies.
Without scripts, the open Delete summary becomes Cancel. With scripts,
Cancel is the first button in the confirmation. Both keep focus on or
return it to the summary without resetting Advanced edits. A stale confirmation
requires fresh review. For a selected presentation link to Settings to switch
or choose Idle first. Pause and Sleep leave the selection in place.

### One workspace

Use the same Jinja form, Bootstrap grid, theme tokens and native controls at
all widths. These sketches show the same autosaved draft after preview.

Desktop, two columns at Bootstrap lg and above

```text
Prepare photos · Draft saved 14:32        Selected for frame · Morning
[Selection · 1 folder + 2 photos]         [Skip to playback] [Close draft]

Browse                                    Selection
[Local] [Network (NAS)]                   1  Local /media/Coast    [Open]
[Approved folders] [Enter full path]         All photos + subfolders
NAS / trips / Athens   [Back] [Up]           New photos after refresh [Remove]
[This folder only v] [Add folder]         2  NAS /trips/Athens     [Open]
[Open Plaka]                                [2 individual photos ▾]
[x] dawn.jpg                                   dawn.jpg           [Remove]
[x] dusk.jpg                                   dusk.jpg           [Remove]
[ ] rain.jpg
[Exact file name         ] [Add photo]    Playback
                                          Name [Summer]  Seconds [10]
                                          (•) Fit ( ) Fill   [In order v]
                                          [Preview photos]

Sample · 16:9    [ Coast / sea.jpg ]      [ Athens / dawn.jpg ]
Morning stays selected until you switch.               [Save inactive]
```

Narrow, one column, with the same selection expanded in flow

```text
Prepare photos
Draft saved 14:32
Selected · Morning
[1 folder + 2 photos ▾]
[Playback] [Close draft]
Local /media/Coast [Open]
All + subfolders [Remove]
NAS /trips/Athens  [Open]
[2 individual photos ▾]
 dawn.jpg        [Remove]
 dusk.jpg        [Remove]
[Back to browsing]

[Local] [Network (NAS)]
[Roots] [Enter full path]
NAS / trips / Athens
[Back] [Up] [Open Plaka]
[This folder only v]
[Add folder]
[x] dawn.jpg
[x] dusk.jpg
[ ] rain.jpg
[Exact name] [Add photo]

Name [Summer] Seconds [10]
(•) Fit   ( ) Fill
[In order v]
[Preview photos]
[ 16:9 Coast / sea.jpg ]
[ 16:9 Athens / dawn.jpg ]
[Save inactive]
```

Use one summary in the DOM, ahead of the browser in reading order.
Keep its count/jump control in reach while
scrolling. Selection focuses the summary at its beginning, with the heading
and first group below the sticky bar. Resizing keeps the start aligned until
the user scrolls away. Preserve group disclosures. A new jump from below
the summary uses the visible listing as its return position. Browse
and Back to browsing restore the originating control and position, or a
nearby row in the same list if it disappeared. On narrow screens expand
inline and collapse on return. Wrap full paths, names and
actions at 320 CSS px. Aim for 44 px touch rows. No nested scrolling trap,
hover-only action or second mobile editor. The appliance header explains
how to reveal **Return to frame**. Recovery links replace the current
page. Warn before leaving pending edits in the single-window editor.
Remote pages retain their new-tab recovery and never offer takeover.

### Autosave feedback

- Keep editor controls disabled until validation and autosave handlers are
  ready. If startup stalls or fails, keep the draft readable, explain how
  to retry and withhold **Draft saved**.
- Automatically submit each selection, removal, overlap choice and setting
  change. Group typing after a short pause and flush on blur. Show **Saving…**
  immediately. Announce **Draft saved** with server time only when the latest
  change commits. An older response cannot clear newer pending input.
  A saved draft can have field errors. Explain “Fix seconds to preview”.
- **Close draft** waits for pending writes. Failure keeps the page open.
  **Leave** explicitly abandons pending work. Explain that leaving or
  reloading may lose changes and warn on other exits where possible, even
  after saving stops. Never depend on an unload write.
- On definite rejection show **Changes not saved**. Keep the failed action
  and subsequent input visible. **Stay and retry** submits the retained
  operation with any explicit corrections, then continues pending work.
  Never let another action silently replace it. Before corrective removal,
  require Retry or **Discard all unsaved selection changes**. Discard restores
  the acknowledged selection only. Independent settings still autosave.
- For an uncertain result show **Checking save status** and read back the
  authenticated revision. Offer manual retry only on a matching revision.
  Never infer success from a changed revision or replay an uncertain write.
- Stop on stale authority, expiry or unverifiable state. Keep local values
  readable and copyable, disable editing and offer a separate tab for
  comparison and manual reapplication. On expiry offer Sign in then Resume.
  Reject obsolete responses after edits, logout, deletion or page retirement.
- Block Preview and both saves while pending, failed, stopped or invalid.
  Require a fresh successful Preview after changes or a failed save.
  Announce routine status without stealing focus. Follow the
  [draft recovery rules](architecture/control-plane-and-security.md#guided-draft-lifetime-246).

Acknowledge confirmed conversion and draft removal together. Confirm draft
deletion separately and explain what remains. A missing draft alone proves
neither outcome. Direct users to Drafts and saved presentations without
recreating work. Distinguish an unavailable check from an unavailable draft.
Reveal recovery feedback and move keyboard focus to it after navigation,
including Back and restored scroll. Keep deletion feedback beside the next
focused action. Scope each success message to the initiating navigation
and its destination. Render deletion feedback beside the next Resume or
Create control even without JavaScript.

After restore, stop pending submissions and require sign-in and Resume.
Explain “The backup restored an earlier snapshot. Check what was saved
before reapplying changes.” Keep unsent input available for comparison
in the open editor. Never retry old actions automatically. If a location
was deleted or replaced, link to the affected choices and offer removal
and fresh selection, even when the path looks unchanged.

### Browse and choose

For V1.1 lead an empty selection with **Browse folders** before limits.
Use a single prominent jump to the existing browser, including on Resume.
Focus the approved choices or path entry without picking a root or changing
storage. Keep direct entry and host guidance available. With a folder open,
lead with the available folder and photo actions instead of another jump.

Place **Skip to Videos** before expanded photo candidates. Focus the current
folder’s Videos heading and let Tab continue into its controls. Keep the
listing open and preserve selections. Videos remain preview-only in V1.1.
Keep Browse and Playback anchors clear even before script initialization
or when scripts fail. Editing still requires JavaScript.

- Show approved roots, storage choice and an absolute path alternative in
  the same browser. Breadcrumbs, Up within the root, picker Back to the last
  successful location, and Open from the summary change only position.
  Preserve checks, settings (including invalid text) and summary on every
  move. Failed navigation keeps the prior location and the attempted input.
  Keep the refusal and the next step visible through automatic saves and
  overlap checks. A new folder request, explicit retry or higher-priority
  recovery message replaces it. Never replay a cancelled request.
  Never apply an old listing or exact-name input to another folder.
- Show subfolders and direct photo candidates with distinct labels. A
  bounded **Browse photos** disclosure may load the latter on demand.
  **View** opens only that photo in a dialog, even before selection.
  After decoding, confirm the session and original draft revision before
  showing the photo. If verification fails, clear the image and explain
  how to recover. Stop editing on a current authority failure or an
  unverifiable revision check. An image load or decode failure alone leaves
  editing available. Close or Escape returns to the same row or, if editing
  stopped, to recovery guidance.
  Successful inspection preserves the draft
  and the representative **Preview photos** sample with its Fit/Fill setting.
  Check to add immediately, uncheck to remove. **Add photo** verifies a
  direct name with extension even beyond the list. Reopening derives checks
  from the draft. Removing the last name drops that group and leaves an
  otherwise empty selection empty. Disable Preview and Save with a hint.
- **Add folder** uses the visible scope, default **This folder only** or
  explicitly **Include subfolders**. Reset on changing location. Changing
  the control alone never edits a prior choice. Show that whole folders
  track eligible additions after refresh and individual picks follow only
  those names, including replacements. To exclude a photo from a whole
  folder, remove the folder and choose individual names. No exclusion mode.
- Count whole folders and individual picks separately. Never estimate the
  number in a dynamic folder. Show storage, full path, scope, status and
  Remove per folder or individual name. Page long groups in the same summary
  with range, total and Previous/Next. Keep unresolved items discoverable
  with counts and a jump to the first problem. Removal affects only the draft.

### Resolve overlap in place

An identical addition says “Already selected” and links to the row. For
either addition order, show one inline comparison per affected scope using
the [coverage rules](architecture/composition-and-catalog.md#picker-scope-and-overlap-246).
For example, “Coast including subfolders would replace Coast/May. New photos
in other subfolders could also appear.” List affected paths and counts,
expandable down to names. Show the resulting order before accepting.

For the same location, name the path once per comparison and distinguish
the scopes, for example “The Coast folder includes your 5 picks”.
Keep both full paths and storage identities available via the group links.
Disambiguate different locations with the same last component. Never infer
proof from matching labels.

Offer **Use broader folder** or **Keep narrower choices** for proven overlap.
The latter removes or declines the broader choice even when it came first.
Autosave both intents and block conversion until resolved. Allow removal to
resolve the conflict. Mark inherited rows “Included via Coast” with a link
to its scope. Choosing a specific included item offers the narrower option,
never a misleading exclusion checkbox. Keep accepted covered choices visible
as included until conversion. Removing the broader folder restores them unless
separately removed. Count effective choices once.

If the folder covers available.jpg but missing.jpg would be left alone,
show “Only available.jpg can play in this selection. Keep missing.jpg selected
so it can play again after refresh.” Disable **Use broader folder** and explain
why. Offer **Keep both · photos may repeat** or **Keep narrower choices**
in either order. Keeping both shows two playback turns in addition order
and keeps both names checked in the exact group. Removing the folder
leaves both names. Removing the exact group leaves the folder. Allow
explicit removal of missing.jpg, or **Check again** after recovery.
Update the comparison and ask again on changed coverage or reselection.
Link unresolved choices from the summary and explain what blocks Save.

For uncertain coverage say “May repeat” and explain why. Keep both visible
and separately removable. No forced decision or silent pruning. If proof
changes, discard the affected decision and show the revised comparison.
No confirmation for ordinary checks, removal, navigation or unchanged decisions.

### Playback, preview and save

Use one name (1–128 characters after trimming), seconds per photo (1–86400,
initially the configured dwell), Fit (whole image, possible bars) or Fill
(center crop), and In order or Shuffle. Default to Fit and In order on Create.
Explain the example above in place. “One from Coast, one from Athens, then
the next from each. Shuffle varies the order.” Show first-added groups in
playback order. Picking more from Athens gives it no extra turn per cycle.

**Preview photos** shows one oriented, captioned sample per effective group
in a 16:9 frame with the chosen fit. Identify folder and file in accessible
text. At preview and inactive save, explain the sample limit and that
missing picks stay selected but are skipped while unavailable. Identify
unavailable names only from the current preview. Actual screen shape and
next photo may differ. Never substitute an
unselected sibling. Changing choices, coverage or settings invalidates Save
until the updated preview is shown. Browsing alone keeps the review valid.
Keep preview and **Save inactive** on this page. Explain whether Save
updates the inactive original or creates a new presentation, removes
the draft and leaves the selection unchanged. On target conflict, explain
why and offer **Save as copy** only through a fresh preview. Show the reviewed
name and offer “Copy of …” as an optional ordinary name edit. Applying it
autosaves the change, invalidates the preview and requires a new one. No
second preview approval. Failed conversion keeps the draft for correction
and retry. A lost reply requires checking Drafts and saved presentations.

After save, open read-only review of every group, settings, missing picks and
preparation status. Make it reachable later from Presentations. **Check again**
refreshes status. Only a ready inactive review offers **Show on frame**.
That button is the confirmation. Name what it replaces and explain possible
brief black, normal playback boundaries, Pause and scheduled Sleep. Show
“Selected for the frame · playback unverified” on success only where review
remains visible. A known stale or rejected switch returns to review with a
reason and a fresh check while authorized. Never auto-retry.

### Feedback and focus

Use Tab and Shift+Tab in logical reading order with skips to browsing,
selection and playback. Space toggles a checkbox, Enter activates the
relevant action, and Enter or Space operates disclosure buttons with
expanded state. Typing a path and pressing Enter only opens it. Never default
to Save or Show. Keep focus on a toggled row, move to the location heading
after navigation, or the next removal control, previous one or empty summary
after removal. Focus the preview heading on success and a linked error
summary on failure. Announce count and busy changes politely without moving
focus. Give repeated actions names that include their target.

| Observation | Response |
| --- | --- |
| Loading | Name the operation and location, mark busy, prevent duplicate submission and keep the summary readable. |
| No roots or invalid path | Explain host setup or identify the field to correct. Link to [folder requirements](sources.md#before-adding-a-filesystem-source). |
| No listed subfolders or candidates | Describe only that list. Offer direct entry. Only a complete empty search warrants “No files here”. |
| Partial list or inconclusive sample | Explain the limit. Offer exact name, full path or a more specific folder. Never claim absence. |
| Unsupported or missing | Distinguish unreadable format from a missing name. Suggest JPEG/PNG or restoring the original name and refreshing. |
| Unavailable, timeout or runtime down | Identify the affected location when known. Distinguish checking access/mount, retrying a slow read and checking the runtime. Allow Retry or removal without clearing other choices. |
| Preparing or failed refresh | Show the affected group and Check again or [refresh help](sources.md#refresh-the-catalog). Retain saved membership. |

## Rich Scenes workflow

Apply this contract to every user-facing [V1 unit](roadmap.md#implementation-order).
Keep the short photo path. Start a richer show from **Presentations** or
manage a reusable connection from **Sources**. Provide a clear way to add
a missing Source while editing and return to the same draft and placement.
Explain which arrangements require Advanced and link directly to the right
page. Never silently flatten a show the current editor cannot represent.

1. **Connect and select.** Show one obvious first action. Offer a connection
   test where relevant. Reuse the picker for folders and media, show albums
   and asset previews for Immich, and use direct fields for a location or
   feed. Skip irrelevant steps. Explain the scope of shared changes.
2. **Configure and preview.** Let users select a region, add or replace a
   Widget and adjust its settings in context. Show a labeled layer order
   with keyboard and touch controls. Keep every operation available without
   dragging. On narrow screens retain selection and focus when moving
   between the preview and controls.
3. **Check the result.** Update a representative draft preview as choices
   change. Reflect the target aspect ratio, crop, stacking and transitions.
   Distinguish sample, live, stale and unavailable content. Explain any
   placeholder, including isolated web pages. Ignore superseded results.
   Show empty results separately from failures and offer a next action
   without losing valid input.
4. **Save and show.** Distinguish autosaved work, inactive save, confirmed
   activation and observed playback. Preserve the existing local setup hold
   and remote playback isolation. Never autosave credential input in drafts.

Use the same labels, spacing, focus behavior, progress, error and recovery
patterns across integrations. Check desktop and 320 CSS px, both themes,
keyboard and touch. Keep feedback readable and focused fields clear of
sticky controls. Check projected legibility separately.

V1.8 revisits the entire journey from first login through daily use and
recovery. Implement improvements to the shared shell, existing screens,
editor, provider flows and projected presentation together. Check that a
user can trace a playback problem to its source, fix it and return without
losing their place.

### Connection management

For feeds and mapped JSON use the [setup and preview journey](architecture/feeds-and-data.md#setup-and-preview).

For Weather use the approved [Source and Widget journey](architecture/weather.md#authoring-journey).

Follow the [V1.3 contract](architecture/connections.md) from Sources.
Use #321's configuration template, compact navigation, task links and
shared labeled fields. Keep the saved summary separate from draft feedback.
[Grafana](https://grafana.com/developers/plugin-tools/how-to-guides/data-source-plugins/add-authentication-for-data-source-plugins)
shows why saved secrets need a configured indicator and explicit replacement.
[Home Assistant](https://contributors.home-assistant.io/core/integrations/config-flow/)
separates reauthentication from setup. Keep references intact during repair.

1. Choose **Add connection** or open a saved row. Show saved enabled state,
   latest value or empty, freshness, age, overdue status, last success
   (or Never), last attempt,
   failure and next retry or reason paused. Mark unknown runtime status
   unavailable. Group Service (name, network, origin, project), Access,
   Refresh (minutes, enabled), then **Test connection**, **Save connection**
   and secondary Cancel. Use one save scope. Separate saved Retry and Remove.
   Keep the private approval prerequisite and affected uses visible.
2. Show **Token configured**, **Replace token** and **Clear token** as
   applicable. Use a blank masked input with autocomplete off, no spellcheck
   or autofill by the app. Explain where the token goes before Test or Save.
   Require deliberate entry after a target change. Confirm clearing with
   the consequence that access becomes anonymous. Never reveal a saved value.
3. Edit in page memory only. Test validates exactly those inputs, even if
   disabled, except where review is required or saved grants mismatch.
   There, disable Test and Retry and explain the required reviewed Save.
   Require explicit confirmation of the displayed destination and approval
   scope on that Save. A dispatched Test makes one read without saving,
   activating, changing saved health or populating cache. It may consume upstream quota.
   Show **Waiting** immediately when behind a read, then **Testing**.
   Offer **Cancel test** in both states. Explain Busy and when to retry
   under the [shared turn rules](architecture/connections.md#turn-selection).
   On edit, cancel or navigation invalidate
   the attempt and ignore late replies. Announce **Test only** with success,
   empty, timeout or specific correction. A successful test is optional.
   Keep entered token only in the live input for unchanged-target Save.
   Clear on target change, form cancellation, successful save, page exit,
   login loss or local visit end. On server redisplay leave it blank with
   a re-entry hint. Never serialize it into an autosave or return link.
4. Save validates configuration, grant and credential availability locally.
   Reject unapproved targets. DNS, TLS and provider acceptance are observed
   during Test or refresh. Allow offline save with **Unverified** pending
   status. Disable duplicate submissions. On lost acknowledgment reread
   saved state before another attempt. Preserve nonsecret proposed fields
   on rejection and offer reload on conflict with discard confirmation.
   Focus the first invalid field or linked summary and associate its error.
   Preserve input and focus on polling. Announce changes without repeated
   alerts. Retry acts only on saved settings and leaves edits intact.
   Offer Replace for refused access, host approval for denied destinations,
   certificate repair for TLS, Retry for timeout and project checks for empty.
5. On dirty Cancel or navigation offer **Keep editing** or **Discard**.
   Never obstruct forced visit expiry or Return. Restore focus to the
   invoking control on dismissal, saved row after Save or Cancel, and list
   heading after deletion. List dependent Widgets and shows, selected use
   and later saver bindings. Block removal while referenced with links to
   detach first. Warn that saved drafts will require repair. For an unused
   Source confirm by name, explaining loss of stored access and cache and
   the need to revoke upstream separately. Default focus to Cancel. Recheck
   dependencies on submit. No cascading edits or playback commands.

## Viewport editor

For [#310](architecture/rich-scenes.md), keep **Create photo show** and
offer **Create rich show** alongside it. Start an ordered draft with
one blank single Scene and **Add Widget**. Show the Scene list with
number, name, effective time and errors. Add, reorder, remove with
confirmation, and select Scenes without leaving the draft. Offer
ordered/shuffle, inherited or explicit Scene and occurrence seconds,
Cut/Fade and a summary of video EOF behavior. Reopen saved rich shows
via **Edit a copy**. Show the original and the new name before saving.

Keep one shared editor. On desktop place the viewport beside the
selected layer inspector. Stack at widths below 768 CSS px with jump
links between preview, layers and fields. Preserve selection, scroll
anchor and focus after changes. Keep local setup return reachable,
including on error. Use the existing single-window visit and remote
login rules. Never request remote takeover.

### Whole-frame preview

In normal editing fit the complete target inside both available width
and height after allowing for controls. Center unused space. Scale the
composed target and selection together without changing target pixels,
stored bounds or media fit. Give the preview priority beside a compact
inspector for the selected layer. Group content, appearance and bounds.
Keep the current selection, its warnings and the route to Review evident.

At 1366×768 and local 1920×1080, switch from 16:9 to 4:3 to portrait
and back. With the workspace in view, see all four edges together without
panning while editing the selected property. At 320 CSS px fit the target
above the stacked controls and verify both jump directions. Resize and
return from enlarged Arrange without drift. Keep enlarged scrolling,
keyboard and tap alternatives and drag cancellation intact.

### Arrange and revise

1. Choose a [starting layout](architecture/rich-scenes.md#composition)
   or add to the current one. The two split names describe the divider.
   Fill empty slots in order. Additional
   Widgets start centered at 50% × 50% on top. Reapplying a preset
   previews the change, keeps existing Widgets in paint order and
   requires Apply. Leave unfilled slots explicit. Refuse fewer slots
   than Widgets until the user removes some. Cancel restores the prior
   arrangement. Replacing content retains the box and position.
   Retain compatible placement settings and reset incompatible ones
   to visible defaults. Adding and removing never moves other boxes.
2. Select an existing Widget as an independent copy or configure one
   in place. Reuse an approved Source, #246 picker and overlap
   decisions within a selection. Separate Widgets may intentionally
   reuse photos. For a missing Source open **Add Source** with a return
   to the same draft, slot and acknowledged revision. Explicitly saving
   a Source is separate and survives draft deletion. Cancel adds nothing.
   Revalidate on return. Use existing #82 configuration for web.
3. Select the topmost box at the pointer or any named row in **Layers**
   (front first). Outline it and show its name and dimensions, even
   when hidden. Offer **Forward**, **Backward** (one step), **Use as
   background** (media only, move to bottom, full viewport, Cover),
   **Replace** and **Remove**. Disable unavailable directions. Removal
   keeps remaining geometry and selects the nearest remaining row,
   preferring the one below. Never delete a shared object.
4. Explain capacity and fit limits beside the affected action. Show
   text truncation, resource omissions and obscured layers before save.
   For web explain “Web pages need their own full-screen Scene. Add
   this page as a separate Scene.” Offer that explicit insertion after
   the current Scene. Cancel preserves the original composition.
   Never auto-convert a saved split, including on an Advanced route.

### Move and resize

Use [Pointer Events](https://www.w3.org/TR/pointerevents3/) with one
captured primary pointer. Drag a selected body to move or a corner to
resize both axes independently about the opposite corner. No aspect
lock. Fit controls media proportions. Use touch-action none only on
active drag affordances. On touch require explicit **Arrange** mode
for body drags, with a visible Done action. Otherwise allow page scroll.
Keep 44 CSS px touch targets. Where handles would conflict, provide a
separate enlarged arrangement view with scrollable margins and the
same controls. Never require zoom or precise dragging.

- Measure deltas from pointer-down against the displayed target content
  box excluding borders and letterbox margins. Convert each axis to
  10000 units, round the proposed moving edge to nearest unit (ties
  toward positive infinity). Use original edges every time. Clamp moves
  preserving size, and resize edges preserving the opposite edge and
  10% minimum. Never flip or wrap. Show live bounds and guides.
- **Snap** starts on per visit and affects pointer operations only.
  After clamping, compare moving edges and, on moves, center against
  viewport and other box edges and centers on that axis. Use the
  nearest legal translation within 100 units inclusive. Break ties by
  viewport first, then frontmost reference layer, then smaller target
  coordinate, then leading moving edge before center before trailing.
  Round half-unit centers up. Resize snaps only the dragged edges.
  Resolve axes independently. No persistent constraints.
- Release commits one changed placement. Escape, Cancel, pointer cancel,
  unexpected capture loss, second touch, resize of the editing surface
  or navigation before release restores the original with no write.
  Do not treat normal lost capture after release as cancellation.
- Meet [WCAG dragging alternatives](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)
  with labeled X, Y, Width and Height percentage fields (up to two
  decimals), tap buttons and keyboard steps of one percentage point.
  Provide left, center, right and top, middle, bottom alignment within
  the viewport, centering with half units rounded up. Steps clamp and
  keep top left fixed when changing size. Use arrows on a focused box
  for moves only. Never intercept text input or normal Tab navigation.
  Validate typed fields together on Apply. Show the allowable range,
  focus the first error and retain typed values and last valid box.
  Allow Cancel. Do not autosave or silently clamp invalid typed input.
  Announce committed bounds and stacking changes without per-frame chatter.

### Preview and delivery

Update draft geometry immediately using the last authorized sample.
Start with a labeled 1920×1080 target, offer 4:3 (1440×1080), portrait
(900×1200) and current logical size when known. Distinguish the assumed
target from observed output. Provide **Play transition** on demand
and honor reduced motion. Do not scale layout to the phone's aspect.
Use the same [geometry and paint](architecture/rich-scenes.md#geometry-and-paint)
for all targets. Warn when rounding hides video at that target and
explain that playback omits it until another visit.

For rich photo preview return an uncropped, unpadded, oriented JPEG
thumbnail with the original presentation width and height after EXIF
orientation, verified from the same authorized file before reduction.
Use those dimensions for aspect, Contain bars and centered Cover crop.
Map the complete sample into that calculated image box before clipping.
Never infer the ratio from rounded thumbnail dimensions. For example,
6000×4000 at 2160 high spans 3240 pixels even with a 320×213 sample.
Keep placement edges and stacking exact at target size. Label detail,
alpha flattened into JPEG and crop landmarks approximate. If dimensions
cannot be verified, show the unavailable state within existing limits.

Preview one selected Scene at a time. Show representative ordered
samples (first eligible candidates even for shuffle), real text, visible
crop, layer labels outside the composition and distinct empty, missing,
unverified and failed states. Reuse bounded photo samples and #247
explicit muted video preview with the chosen file's first decoded frame.
Use an inert labeled placeholder until requested or on failure. Web
always uses a placeholder. No live frame stream. Stop old readers and
media on replacement, exit or visit loss. Ignore replies for an old
revision, selection, sample or visit. Explain approximate content,
font differences and how to retry. No polling.

Keep #235 sample and #247 range authorization, visit and packet limits.
Recheck saved Source bindings and exact selections on each request.
Use one five-second sample budget per Scene for stills. Mark remaining
cells unavailable on exhaustion. For video use explicit Play sample
and Stop, no sound, one active player and existing #247 stream bounds.
Chosen samples are page-local and never become saved video picks.

Keep [autosave feedback](#autosave-feedback). Review the acknowledged
whole draft with ordered summaries, warnings and links to each Scene.
Changing the draft invalidates review. **Save inactive** consumes only
that draft. Show the saved identity, catalog readiness and **Show on
frame** with separate current → proposed confirmation. Separate
selection, waiting for wake/setup exit and observed playback. Link
failures back to the affected layer or Source.

Carry known truncation into Review beside the affected Scene and layer.
Identify the sampled target, offer a return to the layer and distinguish
unchecked targets from verified results. Changing target must not present
an obsolete warning as current. Never infer actual playback from a sample.

Verify both themes at 320 CSS px and desktop, keyboard-only, touch and
local F12 setup. Drag, resize and reproduce the same box without drag.
With a box 3000 units wide and no neighbors, moving x to 6950 snaps
to 7000. Snap off retains 6950. Typing 70.01% fails. Resize past the
opposite edge, cancel and confirm no draft revision changed. Select a
covered layer, reorder, preview, close, resume after login and reboot,
conflict in another tab, recover, save and activate. Verify remote
editing leaves playback alone and local exit respects Sleep.

## Projected scenes and information overlays

For literal panels follow the [shared fitting rules](architecture/rich-scenes.md#geometry-and-paint).
Verify whole visible glyphs inside the placement, including the leading
accent and descender in the [frame example](evidence/315-ui-journeys.md#presentation-text).
Keep the specified inset for layout and allow for glyph overhang within
the panel. Check short and overflowing text at minimum and ordinary sizes
in preview and output, including over light and dark imagery. Require
readable wrapping, deliberate grapheme-safe ellipsis with truthful status
or the defined failure state. Never bleed into another placement.
For future structured Widgets keep values and units together and define
which secondary details yield space first in the provider contract.

The display-facing UI shares the restrained design language but has a different
job. Images, video, maps and other content remain visually dominant. Do not project
the administration shell or make a scene look like a dashboard by default.

Text/information overlays normally use **dark translucent panels or scrims** with
strong light-text contrast, subtle separation/borders and modest corner radii.
Keep opacity only as strong as needed for legibility over the actual content.
Restrained blur via `backdrop-filter` is progressive enhancement: provide a
readable dark fallback when blur is unavailable. Check contrast against both light
and dark imagery; blur alone never guarantees readable text.

Overlay/scrim and overlay-text are future display token concepts, independent of
the control theme. Switching administration to light must not turn projected
information panels white. Later widgets/scenes may deliberately override this
baseline where their content requires it. This issue supplies design guidance,
not renderer code or speculative overlay components.

## Transient projected playback controls

#92 uses one compact bottom GTK3 layer-shell panel above image/video/web content,
with a charcoal translucent background, light text, visible labels and generous
button padding. Previous, Play/Pause and Next are always present when visible;
seek ±10 seconds appears only for seekable video, and mute/volume ±10 only with
audio capability. Play/Pause reflects logical pause; no filenames, URLs, scrubber
or permanent dashboard chrome is shown. Native button activation emits one typed
action tagged with the acknowledged input paint. Legacy compositor playback
keys remain reserved during playback but do not invoke actions.

Controls start hidden. Local actions reveal/reset a fixed five-second timer;
pause and status refresh do not prevent auto-hide. A separate transparent
8-logical-pixel bottom-edge hotspot accepts pointer enter/click/touch only while
the main panel is hidden. Suppression disables both surfaces. Arbitrary pointer
motion over content does not reveal controls. The #115 utility saver
is not suppression. It reuses the same transient overlay and hotspot, without
video-only controls. Ordinary playback preserves pointer-enter chrome reveal.
On the saver, movement within the mapped hotspot can show controls, but
entry or focus from a remap is inert. Only a fresh click or touch activation
on the hotspot requests held-content reveal. Overlay actions follow the
[local admission boundary](architecture/runtime-and-scheduling.md#local-action-admission)
so an action for a retired saver cannot affect recovered media. Scheduled
Sleep still disables both surfaces. The earlier installed #93 path was exercised with compositor-level keyboard
and pointer input on native Pi HDMI. The #115 changes still require #116
qualification.
Physical keyboard, mouse and touchscreen compatibility was not tested. See the
[mixed-Sequence evidence](evidence/94-pi-mixed-sequence.md#pause-native-controls-and-ownership).

## Typography, surfaces and interaction

- Use the local system sans-serif stack; no remote fonts are required.
- Favor a clear heading hierarchy, comfortable line height and restrained text
  widths. Larger overview headings may provide emphasis without decorative art.
- Use comfortable spacing, modest radii, subtle borders and minimal shadows.
- Reserve accent color for orientation and interaction. Do not rely on color alone
  for active, selected, error or focus states.
- Avoid gratuitous gradients, glass effects, ornament and animation. Any later
  motion must serve comprehension and respect reduced-motion preferences.

Keep visible labels, semantic landmarks, native keyboard controls, visible focus
and useful error feedback. Preserve the skip-to-content link and current-page
navigation semantics. Content must wrap without horizontal overflow on narrow
screens; controls should remain comfortably operable by touch. Verify desktop and
mobile widths, keyboard navigation and readable contrast in both themes whenever
material UI changes are introduced. The projected display requires its own
content/legibility validation; control-browser checks cannot prove HDMI support.

## Browser code and assets

Use modern vanilla JavaScript in readable `.js` files with native ES modules
(`<script type="module">`, browser-native `import`/`export` when needed). Keep DOM
wiring explicit and small, with no inline handlers or first-party global `window`
state. Separate pure reusable logic only when a real seam exists. Use JSDoc for
non-obvious contracts rather than annotating trivial functions.

TypeScript is a future option when substantial client state, typed API contracts,
reusable client logic or editor/drag-and-drop behavior makes its build cost
proportionate. A later explicit issue must own that decision.

Vendor official production/minified third-party assets locally under packaged
`web/static/vendor`. Bootstrap CSS and `bootstrap.bundle.min.js` are unmodified
upstream 5.3.8 distributions, with license and provenance alongside them. Runtime
pages require no CDN or internet access. See the [vendored notice](https://github.com/stef-k/PostcardScene/blob/main/src/postcardscene/web/static/vendor/bootstrap-5.3.8/README.md).

Serve first-party CSS/JS source directly, readable and unminified. Do not add
parallel generated `.min.*` files, source maps, precompressed `.gz`/`.br` variants,
concatenation, asset manifests or hashed/fingerprinted filenames. Normal browser
caching is sufficient now. Production compression and versioned/immutable caching
belong to #29/#26 when justified.

There is no Node/npm, TypeScript compiler, Sass/SCSS, bundler, transpiler, minifier,
tree-shaker, SPA/HTMX or frontend build/test pipeline. Compiled Bootstrap plus CSS
variables serves current needs. Reconsider build tooling only for measured asset
costs or concrete client complexity through an explicit later issue. Browser
visual verification can use temporary external tooling without introducing a
permanent project automation framework.

## Inspiration

These links are inspiration only, not templates or pixel specifications:

- <https://immich.app/>
- <https://prium.github.io/slick/v2.1.0/blocks/header-6.html>
- <https://dribbble.com/shots/10475643-AstroDigital-Website-Redesign-UI-UX-design>
- <https://dribbble.com/shots/27584916-Oil-Trading-Website-Hero-for-Premium-Fintech-Web-Design>
