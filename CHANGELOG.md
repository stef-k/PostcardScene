# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
An undated version is a candidate. Check [GitHub Releases](https://github.com/stef-k/PostcardScene/releases)
for published builds.

## [Unreleased]

## [0.1.0]

### Added

- Create photo presentations from local folders or mounted shares, pair
  portraits and mix photos with videos and isolated web pages.
- Set up the frame on screen or from a browser. Preview and save a show
  without interrupting playback, then choose **Show on frame** to switch.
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
- On-screen controls were tested with simulated input. Some narrow screens
  have layout and navigation issues. See [known UI issues](https://github.com/stef-k/PostcardScene/issues/299).
