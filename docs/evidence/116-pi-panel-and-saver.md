# Raspberry Pi panel power and utility screensaver (#116)

On the **Pi 5 / LG 32LE5300**, scheduled **HDMI signal + CEC wake**
passed [integrated qualification](#integrated-schedule-and-wake). The LG
owns its roughly 15-minute standby timeout. Direct CEC Standby failed,
DDC D6 was unavailable and restoring HDMI alone left the sleeping TV dark.
Automatic remains the default. Results below are specific to this unit and
native 1080p. The original failures are retained in chronological order.

## Exact reference and method

This run reuses the [#66 native-1080p rig](66-pi-phase-b.md). On 2026-12-06 UTC
the managed units loaded an isolated, root-owned wheel built from merged
main `c6e60d5abbbe90b940bfdd30d8fb169efd291048` (PR #214). Wheel SHA-256:
`05a10df54c344197f797aee43bf7f8e6e0cab81b165b73a3d552cf9ece019083`.
This was a temporary installed-service qualification payload, not a published
upgrade. The installed `0.1.0.dev4` venv, production entry points, identities,
labwc session and Chrome launch policy remained in use. The test used its own
schema `0013_override_revision` database, signing key, browser profiles and
media. The production database and configuration were not used for test writes.

| Component | Observed |
| --- | --- |
| Host | Raspberry Pi 5 Model B Rev 1.0, 8 GB, ARM64 Ubuntu Server 26.04.1 LTS, Linux `7.0.0-1024-raspi`, CPython `3.14.4` |
| Session | labwc `0.9.3-1`, wlr-randr `0.4.1-1build1`, wlopm `1.0.0-1`, signed Chrome Stable ARM64 `158.0.8127.107-1` |
| Panel | LG TV, EDID `GSM/0001`, Pi HDMI-A-2 at 1920×1080 at 60 Hz and scale 1; later identified as LG 32LE5300 |
| Panel command tools | `cec-ctl` from v4l-utils `1.32.0-2ubuntu1`, ddcutil `2.2.5-1`; native `wlopm` on the same labwc session |
| Access | Non-root runtime in `video` (`/dev/cec1`), `i2c` (`/dev/i2c-14`), `audio` (HDMI PCM), and `render`; separate web UID in the shared application group only |

Temporary configuration was set through authenticated forms. The private v3
socket, native output captures, DRM connector, Chrome owner and ALSA PCM were
read-only runtime observations. The maintainer observed the live TV independently.
Wayland virtual pointer events target the real labwc seat and shipped GTK
controls. They are not a physical-peripheral claim. Passive CEC bus monitoring
requires privilege on this host. PostcardScene's CEC commands did not use it.

## Backend observations

- The connected HDMI-A-2 mapped to `/dev/cec1` (physical address `1.0.0.0`).
  The other connector was disconnected. `/dev/cec1` had no logical address
  at baseline. The temporary host setup allocated Playback Device 1 (logical
  address 4) using the runtime UID. The TV's initial status reply was On.
- DDC/CI probing opened the connected I2C bus, but `ddcutil --brief detect`
  classed it as an invalid display. A targeted D6 read failed. No D6 writes
  were attempted and DDC power is unqualified on this display.

## Native static presentation

The authenticated Display form saved a 300 s maximum, HDMI-CEC and a 5 s
wake delay. An ordered Sequence held two distinct synthetic photos with
420 s occurrence durations. Chrome started the run at 19:49:58 UTC. Native
capture showed A, then B at 19:55:02.518, with a brief black transition
behind the controls. That is approximately 304 s from Chrome launch,
not a measurement of the internal readiness timestamp. B appeared well
before the 420 s occurrence could end. No power transition was requested.

The virtual pointer clicked Pause on the real GTK overlay at B. The Next and
Previous buttons remained visible around **Play**, confirming logical Pause.
The scheduled baseline was then set to Sleep and a temporary **Keep active**
override kept the panel On. The 300 s timer was not shortened, disabled,
mocked or advanced by a clock change.

At 20:00:02.450 UTC B gave way to black, with the utility visible at
20:00:04.451. Native captures at 20:00:05 and 20:00:20 showed `22:00` and
`Sunday, 6 December 2026` in the Athens timezone. Non-black pixel bounds
moved from (175, 90)–(462, 154) to (499, 126)–(786, 190) within the
1920×1080 frame. The brightest text pixel was RGB (119,119,119). These
are compositor pixels, not luminance or viewing-distance measurements.
[First capture](116-clock-first.png) · [Second capture](116-clock-second.png).
The bundled clock has no network dependency. The runtime stayed Active
using CEC, with a closed HDMI PCM and no monitored CEC power transition.
The maintainer confirmed the clock was readable and moved smoothly without
clipping from the usual viewing position. On the saver, entering the native
bottom-edge hotspot left the clock undisturbed. Actual movement within the
hotspot revealed **Previous**, **Play** and **Next** over it, without exiting
or unpausing it.

## CEC schedule, suppression and Pause

The 20:01:23 temporary **Sleep** replaced **Keep active** while the paused
saver was visible. The runtime sample had no Chrome owner at 20:01:29.027,
before the first directed CEC Standby at 20:01:29.226. HDMI PCM was closed.
During Sleep, bottom-edge and former Play-button clicks left the output at
the original all-black framebuffer, with no deferred playback action visible.

This TV still reported On after the initial command and every retry in this
interval. Display showed **Sleep**, “Physical state confirmed: on”, and
**degraded / state mismatch**. The quoted label reflected the software's
classification of the CEC reply, not an independent observation of the panel.
The runtime did not treat retired content as standby or switch to another
backend. The authenticated Schedule page remained usable. At 20:02:43.977 the
new Keep active intent again read On from the TV. B returned at 20:02:45.711
with **Play** on the overlay. This proves Pause and held identity through
schedule suppression and release, not a physical wake or its delay. The
runtime did not apply the wake delay when it accepted that On reply.

In a separate run the maintainer turned the TV off with its remote at
20:05:22–29. HPD remained connected, but the power-status query timed out
and Display showed **unknown / degraded** with no raw output. The first
Keep active status query returned a valid On reply at 20:05:38.336 while the
maintainer still saw the physical panel in standby. The runtime therefore
did not transmit Image View On or wait its wake delay. This panel's reply
was not reliable physical ground truth. The requested backend stayed CEC;
no other backend stacked over that uncertainty.

With the runtime stopped, a single non-root Image View On at 20:06:18
did physically wake the TV on the Pi's HDMI input, as independently
observed by the maintainer. The TV subsequently queried Active Source,
but the Pi did not send it and input switching was not needed for this
wake. That is a direct command capability observation, not a managed
scheduled wake pass. Brief HPD loss was observed during this wake, not
during the preceding standby interval. Other TV CEC settings or cable
variants were not tested.

## Media availability and recovery

While the TV remained On, a runtime-only restart left the web and graphics
MainPIDs unchanged. The saved A-only Sequence referenced an indexed local JPEG
that had been moved out of its fixture directory. The native output showed the
same utility at 20:04:25.261, then briefly blanked for a bounded retry. Replacing
the file at 20:04:39 returned A at 20:04:40.267 without a catalog refresh,
input, or runtime restart. The runtime PID remained 306513. This exercises the
real production media path, not a NAS-server or induced decoder stall.

For a separate local-exit check, B was the only selected presentation and
its Source was temporarily disabled. The utility stayed visible while the
GTK Pause button changed to Play. Restoring the fixture and enabling its
Source did not make the paused saver advance. Selecting **Next** on the
existing overlay revealed B at 20:07:22.342 with **Play** still visible.
No physical pointer or keyboard was used.

## Weekly schedule and HDMI signal

With **Signal only** selected and one real labwc output, a Sunday schedule
in Europe/Athens ended its first Active window at 22:09 and opened the next
at 22:10. The running 1920×1080 H.264/AAC fixture used the actual HDMI-A-2
ALSA device, with only card 1 running. The maintainer saw moving video and
heard the tone, then reported that both stopped and the TV showed
**No Signal**. Signal returned after about one minute, before the TV entered
standby.

| Record (UTC) | Observation |
| --- | --- |
| 20:07:53.902 | HDMI-A-2 PCM running; unused HDMI-A-1 PCM closed |
| 20:09:06.380 | Both PCMs closed; panel intent still Active |
| 20:09:06.607 | Chrome owner gone; named signal-off invoked after retirement |
| 20:09:06.683 | Signal off, physical state unknown; intentional signal sleep held |
| 20:09:26 and 20:09:51 | Independent `wlopm` readback still HDMI-A-2 off; runtime, graphics and web remained available |
| 20:10:06.381 | Signal on, wake-delay state, still no Chrome owner or PCM |
| 20:10:11.379 | Active ready after the configured 5 s; intentional sleep ownership released |
| 20:10:12.820–14.561 | New owner, PCM running again, then native video captured |

The healthy wake used five seconds and did not release early. This verifies
the configured delay on this path, not the smallest possible delay. The
authenticated Display page showed **Signal output off/on; physical panel
unknown**. It exposed no transient panel actions or protection status.

For the timezone check, the only weekly Active window was Sunday
22:10–24:00. The green Web fixture was visible and logically paused.
Changing the application timezone from Athens to UTC (without changing
the host clock) took the runtime directly to Sleep. The isolated browser
was gone before the one Signal off operation at 20:11:21.623. There was no
replay of the crossed schedule windows. A one-minute Keep active override
brought the same Web fixture back after the five-second wake delay, with
**Play** on the overlay. After expiry the owner retired and Signal off was
confirmed at 20:12:36.685. No historical windows replayed.

## Hotplug, restart and Automatic startup

- With the Signal backend intentionally asleep, the maintainer unplugged
  and reconnected the original HDMI cable. HPD disconnected at 20:13:07 and
  returned at 20:13:30. Once the absent output was observed, status showed
  unknown/degraded and retained Signal ownership. No Chrome or audio started.
  On reconnect the compositor briefly supplied a black signal, then the
  same runtime reasserted off at 20:13:36.704. This was bounded convergence,
  not continuous signal-off across the unplug/replug.
- Restarting the runtime alone while sleeping left HDMI-A-2 off. Display
  showed **Runtime panel status unavailable** while the runtime was stopped,
  with the separate web service still usable. The restarted owner adopted
  the saved Sleep decision and observed the output already off.
- Restarting the compositor while sleeping left the runtime PID unchanged.
  The new compositor briefly supplied black, and the same panel owner
  reasserted signal-off at 20:14:19.491. Neither lifecycle operation started
  media or a competing panel owner.
- **Original Automatic startup failure (2026-12-06).** On the approved real
  host reboot with saved Sleep, **Automatic** did not turn the signal off.
  The new runtime and web were still live. The first post-boot sample at
  20:15:17 showed both PCMs closed but HDMI-A-2 on.
  The runtime stayed at Sleep / selected DDC/CI / degraded / malformed
  output. No media or audio was observed in the available post-boot
  samples. These samples do not cover the earliest compositor startup.

The new boot had no CEC logical address allocated. With the runtime's
minimal environment, the installed ddcutil returned exit 0 and wrote
`Unable to determine dynamic sleep stats file name` to **stdout** before
a complete `Invalid display` entry for the LG. The deployed DDC discovery
parser rejected the extra line. As a result Auto could not classify DDC
as unavailable and stopped rather than switching to the usable Signal
backend. A direct unprivileged reproduction with the same executable,
arguments and environment returned the same **malformed output** result.
There was no DDC power write. This is separate from the TV's CEC behavior.

[#215](https://github.com/stef-k/PostcardScene/issues/215) tracked the correction
to recognize only the evidenced advisory in discovery, leave all other
validation and uncertainty handling intact, regress the captured bytes and
repeat the managed startup. This original candidate was not patched.
Saving **Signal only** and restarting the runtime recovered the scheduled
signal-off behavior on the new boot. A subsequent Keep active restored the
mode and displayed the blue photo.

## Restoration and #10 assessment

The temporary managed service drop-ins, payload, configuration, isolated
database, signing key, profiles, fixtures and probes were removed. The
original release symlink, configuration, production database and signing
key matched their pre-run values. Graphics, runtime, web and the backup
timer were active, the original login returned HTTP 200, and HDMI-A-2
was on with both PCMs closed. The CEC adapter had no allocated logical
address, as before. The final black Idle capture matched the baseline
byte-for-byte, SHA-256
`c1161e09bb43363d2777bdb410b3e59e98b33eae3b374322b5e86079ab089a12`.

| #116 / #10 requirement | Historical result on the original 2026-12-06 candidate |
| --- | --- |
| Real representative panel-power path | **Open.** Signal-only is usable on the tested rig, but the TV showed No Signal. No managed physical standby/wake pass. |
| Backend limits and installation permissions | **Evidenced for this rig.** Non-root CEC device and I2C access, DDC D6 unsupported, false CEC On reply and direct Image View On behavior documented. |
| Operating ordering, Pause and recovery | **Evidenced on explicit Signal** for weekly scheduling, audio, web, Pause, override expiry, timezone convergence and bounded recovery. Auto startup failed on this candidate (#215). |
| Native utility and local interaction | **Evidenced.** Actual 300 s, different content, paused expiry, readable moving clock, local/automatic recovery, Sleep precedence and no saver power request. |
| UI and status | **Signal and unavailable evidence distinguished.** CEC's valid-looking On response did not reflect the visible panel. Do not rely on that backend with this TV. |
| Umbrella | **Remained open.** #110–#115 were closed. The #215 fix and retest were pending, and #116/#10 still needed a qualified physical power path. |

## Follow-up after this qualification

The display was subsequently identified as the **LG 32LE5300**. The accepted
2026-12-07 [#215](https://github.com/stef-k/PostcardScene/issues/215) candidate
in [PR #219](https://github.com/stef-k/PostcardScene/pull/219) was commit
`89fd45edaa98955f311956b7310bc3d9c68bd5a9`, tree
`4b2882a461bbefe617ea59c3994b3ecc7b32d273`. The physical retest used the same
managed Pi/LG, with **Automatic** selected, weekly **Sleep** due on cold boot,
and no allocated CEC logical address. The nonresponsive DDC display was
classified unavailable, HDMI-A-2 signal-off was verified, and playback and
audio stayed suppressed. Display reported **Signal output off; physical panel
unknown**. The maintainer found the TV already in standby after boot and did
not witness its starting state or the transition. The retest does not establish
that PostcardScene caused standby. The original managed baseline was restored.

In the separate 2026-12-07 [targeted LG investigation](https://github.com/stef-k/PostcardScene/issues/116),
the TV entered its own standby after about 16 minutes of HDMI signal loss.
Restoring signal alone did not wake it. A separate directed CEC Image View On
probe woke it. This differs from the original one-minute Signal cycle, which
restored HDMI before standby. After overnight Sleep, HDMI signal can return
while the TV stays dark. The TV-owned timeout is not direct scheduled standby,
and the probe is not managed wake qualification.

## CEC wake and installation authority

On [#217](https://github.com/stef-k/PostcardScene/issues/217) head
`aef597e8e360c379aaa25d3da50e4cea96e418ed`, the sleeping LG reported On.
The weekly wake still sent one directed Image View On. The managed command
and selected output below are a transcript, never a second command to run
alongside the runtime.

```text
/usr/bin/cec-ctl --device /dev/cec1 --skip-info --show-raw --from 4 --to 0 --timeout 1000 --verbose --image-view-on
Transmit from Playback Device 1 to TV (4 to 0):
IMAGE_VIEW_ON (0x04)
    Raw: 0x40 0x04 (@ )
    Sequence: 8 Tx Timestamp: 82805.196361s
    Tx, OK
/usr/bin/cec-ctl --device /dev/cec1 --skip-info --show-raw --from 4 --to 0 --timeout 1000 --give-device-power-status
```

The maintainer saw the TV wake on the Pi input without Active Source.
Initial readback failure and route loss held playback. Fresh On arrived at
17:10:22.826 UTC and readiness at 17:10:33.071 after the configured 10 s.
The next Standby left the panel awake with a visible status mismatch.

[#221 provisioning](https://github.com/stef-k/PostcardScene/issues/221#issuecomment-7561136803)
used root approval for HDMI-A-2, DRM card 1 connector 45, physical address
3.0.0.0 on this input. Runtime UID 999 claimed Playback 4 on connected
boot, recovered on reconnect and waited through disconnected boot.
The web UID had no device access. Missing or unsafe approval and the wrong
adapter caused no claim. The device nodes were 0660 root:video for cec1
and root:i2c for i2c-14. The runtime runs wlopm in its own labwc session.
[Enrollment](../operations/installation.md#enroll-managed-hdmi-cec-221)
does not establish TV power state.

## Integrated schedule and wake

[PR #223 physical receipt](https://github.com/stef-k/PostcardScene/issues/218#issuecomment-7655022801),
2026-12-12 UTC. Head `a4dd8e2f5be98d5337b7dba94b760033d68efed9` and
merge `a8bf89ff470853dce051a6305ec120f48055bdd3` share tree
`7b93e4cfead2519cce0052c8a27e183550253758`. Wheel SHA-256
`f50a5a5f0dbba59df4138c36c504dbbb4cb124ba82de4046e330db0066011906`.
The first temporary overlay omitted the isolated CEC helper. No wake
was dispatched. The corrected namespace supplied the verified candidate
package. The following trials used that setup and authenticated Display
settings of **HDMI signal + CEC wake**, 8 s and 300 s.

At weekly Sleep, HDMI audio closed at 15:01:13.043, Chrome was gone at
.234 and HDMI-A-2 disabled at .329. The same ordering held for the paused
image, saver and Web. Successful retirement included the controls gate.
There was no separate compositor unmap timestamp. The LG showed No Signal.
The maintainer confirmed standby with the lamp lit after about 15 minutes.
Without enrollment, restoring HDMI left the LG asleep and playback held.
After renewed Sleep and restored approval, the weekly wake returned the
blue video and audible tone. Temporary route loss and an unacknowledged
query delayed release without another wake.

| Active edge | Directed wake / fresh On sequences | Fresh On UTC | First Chrome UTC |
| --- | --- | --- | --- |
| Before TV standby | 138 / 139 | 14:59:13.569 | 14:59:29.489 |
| After TV standby | 267 / 275 | 15:20:19.930 | 15:20:35.950 |
| Paused image | 298 / 299 | 15:23:50.228 | 15:24:04.636 |
| Saver | 375 / 376 | 15:30:50.109 | 15:31:04.559 |
| Web | 396 / 397 | 15:32:50.030 | 15:33:04.635 |

Each edge had one directed `40 04`, fresh `04 90 00`, current signal
and the configured delay before release. Eight seconds worked here.
Minimum delay was not measured. Display separated signal, CEC report
and unknown physical state. Restart during Sleep and a saved policy
change preserved the pending handoff. Active restart did not replay wake.
The real paused 300 s expiry showed a moving clock without a power request.
Sleep retired it at 15:29:49.757 before signal-off at .900. Wake restored
the same image paused.

The original managed files, database, key, profiles and units matched after
cleanup. Services and backup timer were active, login returned 200, signal
was 1080p60, audio closed, Chrome absent and CEC unclaimed. The maintainer
saw black with a pointer and manually turned off the LG. This supersedes
the pending visual check in the receipt.

## Native motion check

On 2026-12-12 the merged tree reproduced the wheel digest above. Only the
runtime used a temporary service namespace, isolated schema 0014 database,
configuration, media root and profiles. The existing labwc session drove
HDMI-A-2 at 1920×1080/60, scale 1, with Chrome Stable ARM64 159.0.8154.58-1.
An Active Sequence with a disabled image Source showed the normal unavailable
saver. The isolated settings used Signal only, 300 s and Europe/Athens.
The earlier real expiry trials cover timing. No Sleep or wake trial was repeated.

The maintainer confirmed readable local time, weekday and date, smooth
slow movement, no clipping and no fixed bright marks. Larger type remains
a preference for #211. The bundled clock uses four 64-second legs.
The live observation assesses smoothness. The native samples below check
position, contrast and output state independently.

From 16:07:50 to 16:12:31 UTC, 55 native captures with
`grim -o HDMI-A-2` spanned a complete circuit. At 16:09:39 UTC the
panel image read **18:09** and **Saturday, 12 December 2026**.

| UTC capture | Non-black pixel bounds (right and bottom exclusive) |
| --- | --- |
| [16:08:37](116-160837.png) | (1454, 275)–(1772, 339) |
| [16:09:39](116-160939.png) | (1201, 933)–(1519, 997) |
| [16:10:42](116-161042.png) | (139, 785)–(457, 849) |
| [16:11:49](116-161149.png) | (205, 93)–(522, 158) |

All samples had black background and peak RGB (119,119,119). No pixel
was lit in every sample. These are compositor values, not measured panel
luminance. Each `wlopm` sample returned `HDMI-A-2 on`, DRM stayed enabled
and both PCMs were closed. Passive `cec-ctl -d /dev/cec1 --monitor --wall-clock --show-raw`
showed no power traffic from startup through restoration.

At 16:12:45 UTC the pre/post inventory differed only in time and the
runtime and child PIDs. Original dev4 payload, configuration, database,
key, profiles, unit definitions and release target matched. Graphics,
runtime, web and backup timer were active, login returned 200, HDMI-A-2
was on at 1080p60, both PCMs closed, no Chrome owner and CEC mask 0x0000.
The temporary override, monitor and staging were removed. Both Idle captures
matched the [original hash](#restoration-and-10-assessment).
The maintainer saw black with the mouse pointer on the restored LG.
No automatic standby is inferred.

## Acceptance audit for #116 and #10

| Gate | Result on the reference rig |
| --- | --- |
| Scheduled panel path | PASS. Opt-in signal sleep and directed wake before and after TV-owned standby. |
| Backend limits | PASS. Named signal readback, route loss, cold boot and reconnect recorded. Direct CEC Standby and DDC D6 are unsupported on this LG. |
| Schedule, retirement and Pause | PASS. Weekly Sleep, both overrides, expiry, timezone change without replay, restart, audio retirement and current wake readiness. |
| Utility and recovery | PASS. Running A to B, paused expiry, readable moving saver, local Next retaining Pause, automatic file return, input suppressed during Sleep and paused return. No saver power request. |
| Authenticated diagnostics | PASS. Settings applied, control remained available, degraded and unavailable states surfaced, signal and CEC distinguished from physical state. |
| Installation access | PASS. Runtime device permissions, labwc access and trusted connector approval documented for #26. |
| Umbrella review | PASS for the technical scope. #104, #110–#115, #215, #217, #221 and #218 are closed. Accept the evidence and resolve #116 before closing #10. |

The #115 planner, local action semantics and utility renderer are unchanged
since the original run. The later controls change added retirement
acknowledgement, exercised by #218. The earlier real-seat interaction and
recovery results therefore still apply. The authenticated status conclusions
use the updated #217/#218 behavior. The [#66 live unplug trials](66-pi-phase-b.md)
complement the Sleep reconnect and #221 route recovery above.

No separate preferred-backend failure was forced mid-command in Automatic.
Cold boot exercised unavailable CEC and DDC before Signal selection.
No mains fault, physical peripheral, other display, native 4K or burn-in
lifetime was tested here. #224 concerns ordinary playback controls.
No remaining #10 blocker was identified for this hardware.
