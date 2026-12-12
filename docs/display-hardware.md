# Display hardware guidance

PostcardScene treats the attached television or monitor primarily as an HDMI-connected display panel. Application logic, media selection, composition, scheduling, and most processing belong to PostcardScene and its Linux host rather than to the display's smart-TV platform.

This document records the display characteristics that matter to the project, the compatibility evidence that must eventually be collected, and current candidate hardware. It is not a purchasing guarantee or a list of officially supported displays.

## Target display profile

PostcardScene does not require a particular brand, smart-TV operating system, or panel size.

For photography-oriented installations, a useful target is:

- native 1080p for V0 qualification, with native 4K UHD (`3840x2160`) also intended;
- 60 Hz is sufficient for normal PostcardScene use;
- LCD/QLED/Mini-LED panels are suitable choices for unattended mixed media and static-content use;
- good colour reproduction, useful brightness, contrast, and panel uniformity matter more than television processing features;
- low-reflection or anti-glare treatment is desirable, especially in bright rooms;
- sufficiently wide viewing angles are desirable for wall-mounted ambient displays viewed from several positions;
- narrow bezels and VESA mounting are desirable for picture-frame-style installations;
- HDMI audio is useful where video sound is enabled.

A 55-inch 4K television currently represents an attractive price/size class for a primary PostcardScene installation, but size is an installation choice rather than a project requirement.

1080p and 4K are reference display sizes, not renderer layout targets. PostcardScene-owned presentation derives from the active logical viewport, so changing from a validated 1080p mode to a validated 4K mode must not require a different Scene/layout configuration. A lower or unusual safe fallback mode is not automatically part of the V0 support claim, but the application should still avoid structural breakage caused by fixed 1080p/4K coordinates.

## Compatibility requirements and evidence

A promising specification sheet is not sufficient evidence that a display is compatible with every PostcardScene appliance function.

Relevant characteristics include:

- reliable 4K60 HDMI input where 4K is intended;
- EDID and mode reporting that Linux can consume predictably;
- HDMI-CEC support where CEC is used for standby/wake control;
- predictable CEC standby, wake, and power-state behaviour with the actual Linux/Raspberry Pi stack;
- HDMI reconnect/hotplug behaviour without requiring a host reboot;
- predictable HDMI audio behaviour where sound is required;
- ability to disable or configure television-side automatic sleep, source switching, image processing, and other behaviours that conflict with appliance operation;
- VESA mounting and physical clearances appropriate to the installation.

Advertised HDMI-CEC support must not be treated as proof that PostcardScene can reliably power a specific display on/off. CEC, DDC/CI, DRM/KMS signal control, graphics-session behaviour, 4K output, audio, and hotplug behaviour require representative physical validation where the corresponding support claim is made.

## Qualification status

- **Native 1080p HDMI** is the mandatory V0 graphics baseline (#31/#66).
  [Installed Phase B](evidence/66-pi-phase-b.md) qualifies 1920×1080 at
  60 Hz on the tested Raspberry Pi 5 and Ubuntu Server 26.04.1 ARM64
  configuration. Boot and hotplug used real HDMI. The local control
  mechanism was verified with Wayland virtual input on the installed
  compositor. Physical keyboard, mouse and touchscreen compatibility is
  optional and **NOT TESTED**.
- **Photo playback** was tested on that Pi 5 through HDMI-A-2 at
  1920×1080/60 Hz and scale 1, driving the LG TV (EDID `GSM/0001`). See the
  [physical image evidence](evidence/59-pi-images.md) for photo quality,
  orientation, supported formats and the limits of SDR color observations.
- **Native 4K HDMI** is intended and remains selectable by the output policy.
  It is physically unqualified. [#194](https://github.com/stef-k/PostcardScene/issues/194)
  tracks that evidence separately and does not block V0.
- **Video source compatibility** is independent of HDMI mode. See the
  [video compatibility notes](composition.md#video-compatibility) for the
  codec, container and source-resolution boundary.

**Panel power on the LG reference** ([#116 evidence](evidence/116-pi-panel-and-saver.md)).
The managed Signal backend removed and restored HDMI-A-2 at 1080p in an
approximately one-minute cycle. The **LG 32LE5300** showed **No Signal** and
had not entered standby when signal returned. In a separate test, the TV
entered its own standby after about 16 minutes without signal. Restoring HDMI
signal alone did not wake it, but a separate directed CEC Image View On probe
did. After overnight Sleep, **Signal only** can restore the output while the TV
stays dark.

The TV did not honor scheduled CEC Standby and reported On while the maintainer
saw it in standby. Do not select CEC on this combination expecting reliable
scheduled standby and wake. DDC/CI VCP D6 did not respond. These observations
apply to the tested unit, not other LG models or HDMI adapters. The historical
#215 Automatic-discovery defect was fixed and physically retested in
[PR #219](https://github.com/stef-k/PostcardScene/pull/219).
Generic CEC wake corrections are tracked in [#217](https://github.com/stef-k/PostcardScene/issues/217).

[Two managed-route feasibility trials](https://github.com/stef-k/PostcardScene/issues/218#issuecomment-7649100472)
verified HDMI restoration followed by directed Image View On before and after
TV-owned standby. In the longer trial HDMI alone left the screen dark. Fresh
CEC On arrived about seven seconds after wake despite temporary route loss.
These observations cover the Pi 5 and this LG only. The [opt-in mode](operations/display.md#compatibility-wake)
still needs integrated schedule and playback qualification under #116.

## Image-display qualities

For a display used substantially as a digital photography frame, prefer spending budget on characteristics that affect the displayed image directly:

- colour reproduction and a usable neutral/picture mode;
- brightness appropriate to the room;
- reflection handling;
- contrast and black-level behaviour;
- panel uniformity;
- viewing-angle behaviour;
- native 4K presentation of high-resolution source material.

Premium gaming refresh rates, VRR, tuner features, smart-TV application performance, AI television features, and other television-platform extras are not PostcardScene requirements. They may be present on a suitable panel but should not drive the selection unless the installation has another use for them.

OLED is not excluded, but its cost and static-content considerations should be weighed against the intended unattended-display workload. The [static-content precaution](operations/display.md#utility-screensaver-115) is independent of panel type and does not guarantee burn-in prevention. It is separate from physical scheduled sleep.

## Current candidate displays

The following models are **candidate displays only**. They have been identified during project planning because their advertised panel characteristics and current market positioning appear close to the desired PostcardScene profile.

They have **not** been validated as PostcardScene-compatible hardware and must not be described as supported, recommended from compatibility evidence, or known-good until representative physical testing is completed.

Market observations below are a snapshot from **2026-09-05 in Greece** and are expected to change.

| Candidate | Planning role | Why it is being considered | Status |
| --- | --- | --- | --- |
| Xiaomi TV S Pro Mini LED 55 (2026) | Preferred reference candidate | 55-inch 4K Mini-LED class panel, strong brightness/contrast potential, manufacturer-advertised low-reflection treatment, narrow-bezel design, and HDMI-CEC capability; observed around the EUR 500 class during planning | Candidate only; not physically validated |
| Xiaomi TV A Pro 55 (2026) | Budget reference candidate | 55-inch 4K QLED class panel, narrow-bezel design and HDMI-CEC capability at a substantially lower observed price, around the EUR 370 class during planning | Candidate only; not physically validated |

These models are not dependencies of the project. Other televisions and monitors may be equally or more suitable when they meet the required display and control characteristics.

### Candidate validation checklist

If either candidate, or another display, becomes reference hardware, record at least:

- exact model and relevant firmware version;
- Raspberry Pi/host model and OS/kernel/graphics stack;
- successful native 1080p resolution/refresh operation for V0; record native 4K operation only in the deferred qualification;
- viewport-driven layout at each physically tested mode with the same Scene configuration and no per-resolution layout profiles;
- Chromium SceneCanvas and transient controls targeting the intended display;
- HDMI-CEC standby, wake, and reported-state behaviour where supported;
- HDMI disconnect/reconnect behaviour;
- boot-without-display and later-connect recovery;
- HDMI audio behaviour where applicable;
- observed graphics acceleration, without treating it as proof of hardware video decode;
- obvious brightness, reflection, colour, viewing-angle, or scaling limitations relevant to normal PostcardScene use.

Only after such evidence exists should a candidate move into a tested/known-compatible hardware record.

## Hardware-status terminology

Use hardware labels conservatively:

- **Candidate** — appears promising from specifications, market research, or intended requirements but has not been physically validated with PostcardScene.
- **Tested** — exercised on a documented PostcardScene/Linux configuration with recorded evidence and limitations.
- **Known compatible** — tested evidence covers the specific capabilities being claimed; this does not imply every feature, firmware version, host, cable, resolution, or Linux distribution is universally supported.

When evidence is incomplete, retain the narrower status rather than infer compatibility from brand, HDMI version, or an advertised CEC logo.
