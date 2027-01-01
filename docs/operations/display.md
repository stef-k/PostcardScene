# Set up the TV and control sleep

[User guide](../index.md) · [Administration and troubleshooting](../operations.md)

Connect one HDMI display, select the correct input on the TV and
[enable the frame](installation.md#enable-the-frame). PostcardScene
prefers an advertised 4K mode near 60 Hz, then 1080p near 60 Hz.
Only [1080p HDMI](../display-hardware.md#qualification-status) has been
verified on the reference Pi. Use the same presentations at either size.

<a id="linux-graphical-session-62"></a>

<a id="hdmi-output-reconciliation-63"></a>

<a id="isolated-chromium-control-64"></a>

<a id="shared-surface-and-overlay-capability-65"></a>

<a id="supervised-video-capability-73"></a>

<a id="panel-power-capabilities-111"></a>

<a id="live-panel-runtime-and-local-control-113"></a>

## Display settings and status

Open **Display**. Start with **Automatic**, choose a wake delay (0–30
seconds) and set the maximum time for an unchanged picture. Save all
three together. Allow time for the player to apply changes, then use
**Refresh live status**. Compare the saved choice with the mode in use.

| Mode | When to use it |
| --- | --- |
| Automatic | Tries available HDMI-CEC, DDC/CI, then HDMI signal control in that order. |
| HDMI-CEC | The TV accepts power commands over HDMI. Enable CEC on the TV and [approve the connector](installation.md#enable-hdmi-cec). |
| DDC/CI | A compatible monitor supports power commands and the player has I²C access. |
| HDMI signal only | Stop sending a picture during Sleep. The TV may show **No Signal** and stay lit. |
| HDMI signal + CEC wake | The TV sleeps by itself after signal loss and needs a separate wake command. Choose this explicitly. |

Test before relying on overnight operation. With a show playing, open
[Schedule](runtime.md#weekly-schedule-and-temporary-overrides), set a
temporary **Sleep** long enough for the TV to enter standby, then use
**Keep active** from another device. Watch for both picture and sound to
stop and for playback to return. Choose **Resume schedule now** afterwards.
A paused show stays paused. A TV can report On while visibly in standby.

### Compatibility wake

Choose **HDMI signal + CEC wake** only if the TV ignores standby
commands, sleeps after losing signal and needs a wake command. First
[enable CEC](installation.md#enable-hdmi-cec) for the connected port.

Sleep turns off the HDMI signal. Your TV decides when to enter standby
and may stay lit indefinitely. On wake, the frame restores HDMI and
sends a CEC wake command. Playback waits for a successful command, an On
reply from the TV, an active signal and your wake delay.

If you change modes while the TV sleeps, the previous mode still handles
that wake, even across a reboot.

### Troubleshoot panel status

- **No picture** — check the cable, TV input, active hours and
  [player status](runtime.md#check-playback). Reconnecting HDMI should
  trigger another check. If several displays are connected, set
  `DISPLAY_CONNECTOR = "HDMI-A-2"` to your actual connector in
  `/etc/postcardscene/config.py` and restart the runtime. An unplugged
  configured port will not switch to another port.
- **No Signal after Sleep** — check the TV's own standby timer. Returning
  HDMI alone may leave the TV asleep. Test [compatibility wake](#compatibility-wake).
- **Unknown or degraded** — check the [runtime service](runtime.md#services-and-logs),
  TV CEC setting, connector approval and device permissions. DDC/CI needs
  VCP D6 support. See [host settings](../reference/display.md#live-panel-runtime-and-local-control-113).
- **No audio** — [check HDMI sound](runtime.md#hdmi-audio). Power control
  does not enable video audio.

<a id="utility-screensaver-115"></a>

## Clock screensaver

If a picture stays unchanged, the player tries another item. If none is
ready or playback is paused, the dim screensaver moves across the screen.
It also appears when the selected media is unavailable. The clock uses your
application timezone and a 24-hour display. Compare these two captures.

| First position | About two minutes later |
| --- | --- |
| ![Clock near the upper right at 16:08](../evidence/116-160837.png) | ![Clock near the lower left at 16:10](../evidence/116-161042.png) |

The default limit is 30 minutes. In **Display**, choose 300–14400 seconds
(5 minutes to 4 hours). You cannot switch it off. This precaution cannot
guarantee protection from burn-in. It leaves the TV powered.

Click or touch the bottom edge to try to reveal the picture without
changing Pause. Hovering only shows [controls](../composition.md#local-playback-controls).
If the screensaver returns, check Pause and [refresh missing media](../sources.md#refresh-the-catalog).
**None / Idle** stays black. During scheduled Sleep, local controls are unavailable.

### Choose what moves

Open **Display → Utility screensaver** over HTTPS or on the frame. Start
with Clock and Date. Use **Add component** to add either one back or
choose a [Weather Source](runtime.md#show-weather-on-the-frame). Set °C
or °F and the details to show. Each Weather Source can appear once. With several
locations, labels stay on even when only one forecast is available.
Add [Headlines or a mapped value](../sources.md#news-and-data) to show
the first eligible title from a feed or one labelled field. Each feed
can appear once. Pick different fields to reuse a mapped Source.
Use **Up** and **Down** to set priority, or **Remove** to free a slot.

**Preview** shows the draft at the size you choose. Check the notes for
missing data or details that did not fit. Try fewer rows if credits or
location names need more room. Preview uses cached observations and never
changes playback. Pausing motion leaves time and expiry running.

Confirm and choose **Save screensaver** to update a visible saver immediately.
The confirmation verifies the save. Live output remains unverified.
**Cancel** discards your edits. If another editor saved first or the result
is uncertain, reload and check the saved summary before editing again.
In local setup, save before returning to the presentation.

If no configured component can display, including when the list is empty,
the built-in Clock and Date appear temporarily. Your saved list stays unchanged.
Otherwise the frame shows only the rows that work. Use **Manage Sources**
to retry a failed refresh. Removing a row leaves Source refresh running.
After restore or access withdrawal, remove affected rows and save, repair
and review the Sources, then select them again.
