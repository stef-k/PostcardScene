# PostcardScene

Turn a Raspberry Pi and an HDMI screen into a photo frame you manage from
your browser or the TV. PostcardScene reads photos and videos where you keep
them, on the Pi or a network share. Your originals stay in place.

[User guide](https://stef-k.github.io/PostcardScene/) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/stef-k/PostcardScene/releases) · [Troubleshooting](docs/operations.md#troubleshooting)

This guide describes PostcardScene 0.1.0. Earlier
prereleases may lack features such as on-screen setup. Use the installation
guide at your release tag. [Future plans](docs/roadmap.md) include multi-widget
layouts, Immich and weather.

## What you can do

- [Build a photo show](docs/composition.md#prepare-a-photo-presentation) from
  folders or individual picks. Preview it and switch when you're ready.
- [Mix photos, videos and web pages](docs/composition.md#mix-photos-video-and-web-pages).
  Pair portraits side by side or play clips with optional HDMI audio.
- [Set active hours](docs/operations/runtime.md#weekly-schedule-and-temporary-overrides)
  and let the frame sleep overnight. TV standby and wake depend on the display.
- [Manage the frame](docs/operations.md) from another computer, check playback
  and back up your settings and presentations.

## Get started

The [tested setup](docs/display-hardware.md) uses a Raspberry Pi 5 running
Ubuntu Server 26.04.1 ARM64, Google Chrome Stable and a 1080p HDMI display.
Use a dedicated machine. Installation takes over the first console.
Native 4K HDMI remains unverified.

1. [Install PostcardScene](docs/operations/installation.md), approve a media
   folder and enable playback.
2. [Connect from a computer](docs/operations/installation.md#connect-from-another-device)
   or press **F12** on the awake frame and choose **Set up frame**.
3. Open **Presentations**, add a folder, choose **Preview photos**, then
   **Save inactive**. Review and confirm **Show on frame**.
4. [Check playback](docs/operations/runtime.md#check-playback) and try the
   [on-screen controls](docs/composition.md#local-playback-controls).

## Development

See the [contributor guide](docs/development.md) for local setup, tests,
database migrations and packaging. Start with the [architecture map](docs/architecture.md#architecture-map)
for design details.

## License

PostcardScene uses the [MIT License](LICENSE). The wheel includes the
[Bootstrap and Popper notices](src/postcardscene/web/static/vendor/bootstrap-5.3.8/README.md).
