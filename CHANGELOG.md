# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
An undated version is a candidate. Check [GitHub Releases](https://github.com/stef-k/PostcardScene/releases)
for published builds.

## [Unreleased]

### Added

- Show rotating RSS or Atom headlines and labelled values from JSON
  endpoints in Rich Scenes. Pick fields from a test result, format numbers
  and repair changed fields without rebuilding the Scene. The utility
  screensaver can also show the first eligible headline or a mapped value.
  Access and storage refusals withdraw affected content. Test and refresh
  share provider retry limits. An oversized number leaves other fields usable.

- Schedule Presentation, silent Screensaver or Sleep in one weekly editor.
  Enter overnight hours in one row and temporarily override any mode.
  Existing active hours become Presentation. Gaps still sleep.
- Local setup stays open while you work. Choose the inactivity timeout
  in Settings (15 minutes by default). Return or inactivity applies the
  current mode. Navigating visible controls with Tab also defers Sleep.
  During Sleep use an attached USB keyboard or mouse button to request
  sign-in without starting playback. Physical wake remains
  unqualified. See [local wake and Return](https://github.com/stef-k/PostcardScene/blob/main/docs/operations/runtime.md#local-wake-and-return).

- Choose up to four moving Clock, Date and Weather rows in Display.
  Preview the order, units and details before saving. Existing Weather
  selections carry over. Slow or interrupted Weather checks leave other locations
  visible in Preview. Saved Clock and Date choices still apply while
  Weather is unavailable. Display confirms saves beside the controls and
  explains when the built-in Clock and Date appear temporarily without
  changing your saved list.

- Connect directly to Immich 4.0.1 with a read-only key. Choose albums,
  individual assets, folders or named directories for photo and video
  layers. Review names, order and folder rules before saving. Check media
  identifies missing picks before you confirm Show. Retry from the same page
  after a temporary outage or busy response. Restart expired browsing
  without losing your choices. If the
  frame sleeps during verification, retry after wake. Re-enter any new
  key and confirm the show again. If Immich access changes, the frame
  removes affected layers and keeps available local content on screen.
  Local photos can load while an Immich video starts. A missing video
  drops out of every selection, while loss of access to one album leaves
  other authorized albums available. Browse all authorized albums, even
  beyond page 32. Overview reports when Immich uses a preview or enlarges
  a photo for display. Show identifies the Scene and layer to repair.
  A failed folder query suspends that selection while independent albums
  remain available. A folder move leaves independent album access intact,
  and late failures cannot remove a refreshed selection. Show and playback
  skip unreadable local photo headers before allocating space to later
  strip cells. Conflicting Immich pages, including filename changes for
  the same asset, leave the last authorized selection intact until expiry.

- Choose a place and show Weather beside photos or under the moving
  screensaver clock. Widgets and the saver share one forecast. Choose
  Open-Meteo or Pirate Weather and optionally authorize the other for
  automatic fallback. Pirate Weather requires a personal free-plan key.
  The saver starts with Weather off.

- Test and save a read-only GitLab project connection in **Advanced → Sources**.
  See the latest visible open issue number, refresh status and recovery steps.
  Access tokens are encrypted. After restoring a backup, review each destination
  and enter its token again before the frame contacts it. If a provider key
  reset stops after clearing tokens, repeat it with services and the backup
  timer still stopped.

- Arrange photos, portrait pairs, strips, video and captions in a rich
  Scene. Preview different screen shapes, save an inactive copy and
  review it before showing it on the frame. Older splits stay skipped
  until you include them in a rich copy.
- Pick individual photos from subfolders in rich shows. Remove unused
  Scenes and Widgets separately in Advanced without deleting original media.
- Check individual layers in Overview when a file fails. Surviving
  layers can continue playing, and repeated photos or text retain
  their static protection across Scene changes.

### Changed

- Weather, news, JSON and project refreshes now run one request at a time.
  A slow provider can delay other refreshes. Test and Search show when
  they are waiting and can be cancelled. Visible panels clear after two
  seconds without renewed local authorization.
- On small screens, open **Menu** or the current section beside **Presentations**.
  Jump between tasks in Settings, Schedule, Display and Backup. After a
  rejected change, focus moves to the first problem so you can correct it.
- Start a photo draft with **Browse folders**, compare overlapping choices
  by scope and skip long photo lists to reach video previews. Find other
  arrangements from **Saved** with a direct link to **Advanced → Sequences**.

### Fixed

- Weather keeps the last forecast allowed by the request limit and resumes
  automatic refresh when quota returns. A failed request still allows an
  eligible backup provider to take over.
- Repeated location searches that hit a request limit no longer prolong
  the wait for Immich controls.

- Weather Sources reopen with the saved primary and backup providers.
  If either uses Pirate Weather, you can replace or re-enter the API key
  without reselecting the provider.

- Immich videos keep playing when Chrome temporarily stops reading because
  it has buffered enough of the clip.
  Refreshing an unchanged selection keeps authorized photos and videos
  on screen while the frame checks access again.

- Overview now reports playing and paused scenes with Weather, including
  when a Weather layer is unavailable.

- Weather respects Pirate Weather quota limits even if a request is
  cancelled, superseded or times out.
  It retries the primary provider at the first eligible refresh. A busy
  database no longer extends forecast lifetime or turns a provider access
  refusal into an automatic retry.

- See the whole frame while editing a rich Scene, including portrait
  layouts. Text panels preserve leading accents and descenders. Review
  shows which layers shorten text at the selected screen size and links
  back to their fields.

- Allow managed removal and installation recovery to finish when they
  interrupt a scheduled backup just as the hourly timer fires. If a new
  backup starts and fails during cleanup, its failure stays visible.

- Prevent rich Scenes from ending after a few seconds when Chrome has
  accumulated a long playback history.

- Show numbered regions in empty layout previews and keep the preview
  steady when the frame uses scrollbars.

- Keep typed bounds when changing Widget or Source with the keyboard.
  Rich drafts now explain when photo paths exceed the 192 KiB Widget
  or 512 KiB presentation limit and keep the last saved draft.

- Keep Playback settings visible when the editor cannot start, wrap long
  deletion targets on phones and make form errors easier to find. Improve
  keyboard focus and contrast in both themes.

## [0.1.0] - 2026-12-28

### Added

- Create photo presentations from local folders or mounted shares, pair
  portraits and mix photos with videos and isolated web pages.
- Set up the frame on screen or from a browser. Remote editing and preview
  let the current show keep playing; local setup pauses it. Choose
  **Show on frame** when you are ready to switch.
- Schedule active hours, override them temporarily and check playback
  status remotely. Compatible TVs can sleep and wake with the frame.
- Back up settings and presentations manually or on a schedule. Restore
  them on the same machine or a replacement. Back up original media separately.

### Changed

- Managed playback now uses Google Chrome Stable for photos and video.
  HDMI audio requires explicit configuration.
- Resume interrupted administrator setup by repeating installation from
  the same verified bundle. Ordinary removal preserves data. A separate
  confirmed purge erases application data but keeps media and backup archives.

### Fixed

- When the database is unavailable during sign-out, the frame warns you
  and lets you retry.

### Security

- Updated the bundled dependency pins to require Pillow 13.

### Known limitations

- The tested display setup uses a Raspberry Pi 5, Ubuntu Server 26.04.1 ARM64
  and 1080p HDMI. Native 4K remains unverified. Managed playback requires Ubuntu.
- On-screen setup and playback controls were tested on the reference Pi 5
  with keyboard and mouse; other displays and input devices are unverified.
  Some narrow screens have layout and navigation issues. See
  [known UI issues](https://github.com/stef-k/PostcardScene/issues/299).
