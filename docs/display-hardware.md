# Choose a computer and display

[User guide](index.md) · [Installation](operations/installation.md) · [TV settings](operations/display.md)

For a new frame, start with a **Raspberry Pi 5, Ubuntu Server 26.04.1 ARM64,
Google Chrome Stable and a 1080p HDMI display**. PostcardScene runs on the
computer. The TV needs an HDMI input and no special smart TV app.

Check [installer targets](operations/installation.md#host-requirements)
before choosing a different operating system. Raspberry Pi OS currently
lacks the managed player needed for a working frame.

## Qualification status

| Capability | What has been tested |
| --- | --- |
| Display | [1080p at 60 Hz](evidence/66-pi-phase-b.md), including real HDMI boot and reconnect on the Pi 5. Native 4K output can be selected automatically but remains unverified. |
| Photos | [Still images and camera rotation](composition.md#image-compatibility). Use JPEG, PNG or WebP to start. |
| Video | [1080p MP4 and WebM examples](composition.md#video-compatibility). Source resolution and HDMI resolution are independent. |
| Audio | [Optional HDMI sound](operations/runtime.md#hdmi-audio) on the Pi. Check the TV and clip as well as the player volume. |
| Local controls | The installed display tests used simulated input. Individual physical keyboards, mice and touchscreens remain unverified. |
| TV power | Results depend on the exact TV, firmware, port and cable. Test a complete sleep and wake cycle. |

### Example with an LG 32LE5300

On the tested Pi 5 connected to HDMI-A-2, the TV ignored CEC standby and
sometimes reported On while visibly asleep. DDC/CI power control did not
respond. **HDMI signal only** showed **No Signal**. After about 15–16 minutes the
TV entered its own standby. Restoring HDMI alone could not wake it.

[HDMI signal + CEC wake](operations/display.md#compatibility-wake) with an
eight-second delay worked both before and after the TV entered standby.
**Automatic** does not select this combination. See the [TV test record](evidence/116-pi-panel-and-saver.md#integrated-schedule-and-wake)
for details. Other LG models may behave differently.

## Check your own display

1. Choose a panel you can see clearly from the room's usual seats. Check
   reflections, off-center viewing and mounting clearance. For photos, try
   a portrait and a landscape image with **Fit** and check for cropped edges.
2. Start the frame with the screen disconnected, then connect it. Confirm
   that the picture and [controls](composition.md#local-playback-controls)
   appear on the right input. Try unplugging and reconnecting once more.
3. Play a familiar clip if you need audio. Check volume and lip sync.
4. Review the TV's own standby and input switching options. Test [scheduled
   sleep and wake](operations/display.md#display-settings-and-status) long
   enough for the TV to enter standby. A CEC logo alone cannot predict this.

For OLED and other displays sensitive to static pictures, follow the
manufacturer's precautions. The [moving clock](operations/display.md#clock-screensaver)
limits unchanged pictures but cannot guarantee protection from burn-in.
