# #66 Phase A — managed Ubuntu Chromium at 1080p

## Installed reference

On 2026-12-02, the managed Ubuntu Server 26.04.1 ARM64 installation
on a Raspberry Pi 5 Model B Rev 1.0 (8 GB, kernel `7.0.0-1024-raspi`)
drove an LG TV (EDID GSM/0001) on HDMI-A-2. The selected, preferred and
current mode was 1920×1080 at 60 Hz with scale 1. The appliance used
labwc 0.9.3-1, wlroots 0.19.2-1, wlr-randr 0.4.1-1build1 and the
Canonical stable Chromium snap 158.0.8127.88 revision 3611.

The Mint-built, checksum-verified native bundle was version `0.1.0.dev0`
from `f3c4a6e594c9a39fc73d15503c5baa4729c4df86`. Its native archive
SHA-256 was `de1f881003c850d83ba7bbd0a1a8215f8f2125747d9bfa0e55330a966aaf69e5`.
The installed wheel SHA-256 was
`029f3f618f0562997b3283dfe8e23db2c38d380583fc4206bcb2f06f9f892934`.
The two later installer-only checks at
`c9b36e8dd2664fa60449656ac27334d852d7574e` do not change the wheel
or installed service assets. Their verified native bundle contains the
byte-identical wheel and recognized the same Pi installation in a post-run
read-only managed-authority and preflight check. Hosted Quality and software review are
tracked separately in [PR #196](https://github.com/stef-k/PostcardScene/pull/196).

## Phase A observations

| Check | Result |
| --- | --- |
| Unattended boot and mode | **PASS.** On the first managed boot the maintainer saw black with only the mouse pointer. After installing the corrected bundle and rebooting, SSH returned, the packaged non-root graphics/runtime/web services and backup timer were active, and the same PAM/logind-managed compositor reported ready on the selected 1080p HDMI output. |
| Normal Chromium sandbox and distinct profiles | **PASS.** Both contexts started through the installed `ChromiumController.managed` on native Wayland, under the same dedicated non-root runtime account. Process inspection confirmed different pinned user-data directories, the Snap AppArmor profile in enforce mode, seccomp filtering and no sandbox overrides. Each browser's CDP listener was loopback-only. |
| Trusted decoded frame | **PASS.** Installed #64 navigated to the disposable #57 loopback frame. The real browser asserted decode readiness, the helper was reaped and its listener closed, and the maintainer still saw the frame. The browser reported a 1920×1080 logical viewport at device scale 1. |
| Isolated web, blanking and cleanup | **PASS.** The trusted owner blanked and retired before the distinct web owner opened the temporary green page, which the maintainer saw. The probe killed the web browser leader, restarted through #64 in 1.33 s, blanked and stopped it, and verified retirement of the old and new endpoints. No extra listener remained. The maintainer confirmed the TV returned to black. |
| Installed lifecycle | A prior clean managed install exposed the late CDP handshake and a Python 3.14-generated venv alias that the earlier remove validator rejected. Only that generated link in the prior release needed manual reconciliation. The original bundle then removed normally and the corrected bundle reinstalled with the database, config, key and Chromium-home inodes and passwd identities unchanged. The late-handshake regression was red before the bounded fix and green afterward. |

The temporary qualification unit called the installed controller as
`postcardscene` against the real packaged graphics service. It did not supply
an alternate launcher, profile, socket, sandbox flag or CDP retry. It is not
the future #58/#93 production presenter.

This is the installed Ubuntu/Pi Phase A prerequisite for #58. It does not
qualify video, audio, hotplug, overlay/input, long-running resource viability,
other operating systems, or the full Phase B release gate under #66/#31.
Physical 4K remains deferred to #194.
