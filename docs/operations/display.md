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
| Signal only | Stop sending a picture during Sleep. The TV may show **No Signal** and stay lit. |
| HDMI signal + CEC wake | The TV sleeps by itself after signal loss and needs a separate wake command. Choose this explicitly. |

Test before relying on overnight operation. With a show playing, open
[Schedule](runtime.md#weekly-schedule-and-temporary-overrides), set a
temporary **Sleep** long enough for the TV to enter standby, then use
**Keep active** from another device. Watch for both picture and sound to
stop and for playback to return. Choose **Resume schedule now** afterwards.
A paused show stays paused. A TV can report On while visibly in standby.

### Compatibility wake

Choose **HDMI signal + CEC wake** only if your TV ignores direct standby, sleeps
after losing signal and needs directed wake. First [enroll managed CEC](installation.md#enable-hdmi-cec)
on the selected HDMI connector. Sleep retires playback, sound and controls,
then turns off HDMI. Expect No Signal. The TV may stay lit indefinitely.
PostcardScene sends no Standby and sets no timer.

Active restores HDMI before one directed Image View On. Playback release
requires verified transmission, fresh CEC On, current HDMI On and the wake
delay. Pause remains in effect. The signal and CEC readings are separate.
Neither confirms what you see. Changing the saved mode during Sleep leaves
the applied mode responsible through wake, even after a runtime restart or
host reboot. The saved mode can differ from the applied mode during recovery.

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
ready or playback is paused, a dim clock moves across the screen. It also
appears when the selected media is unavailable. The clock uses your
application timezone and a 24-hour display. Compare these two captures.

| First position | About two minutes later |
| --- | --- |
| ![Clock near the upper right at 16:08](../evidence/116-160837.png) | ![Clock near the lower left at 16:10](../evidence/116-161042.png) |

The default limit is 30 minutes. In **Display**, choose 300–14400 seconds
(5 minutes to 4 hours). You cannot switch it off. This precaution cannot
guarantee protection from burn-in. It leaves the TV powered.

Click or touch the bottom edge to try to reveal the picture without
changing Pause. Hovering only shows [controls](../composition.md#local-playback-controls).
If the clock returns, check Pause and [refresh missing media](../sources.md#refresh-the-catalog).
**None / Idle** stays black. During scheduled Sleep, local controls are unavailable.
