# Video preview qualification in progress (#247)

**Draft only. No qualified mapping or default.** Compare against the
[accepted gates](247-video-preview.md#implementation-gates-after-review).
The operator should leave export disabled. The database starts at 128 MiB.

## Corrections after the independent review

At [4953bc9](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6396320830)
local probes reproduced admission after resetting the web baseline and
separately after unrelated reclamation masked proxy growth. The authenticated
route reported a changed selection after a second pread failed. Both success
and refusal accepted an empty record as EOF. Chrome hid Stop at 375 px and
lost keyboard focus after a delayed save.

- Trial 3 removes the baseline. Charge full cgroup v2 memory.current and
  memory.swap.current of web, runtime, Caddy on HTTPS and user.slice, plus
  the common system.slice socket counter even where charges overlap.
  This includes non-preview allocations and cache. Keep the existing host
  and finite cgroup reserve checks. Assume the standard service layout and
  all local setup browsers under user.slice. Missing accounting refuses.
  Simulated counters check fresh web state, unchanged aggregate despite
  retained proxy bytes, runtime and user-session charges and downgrade.
- Always allow for a possible local browser. Add 128 MiB (above the earlier
  observed Chrome peak increase) and two sample copies to the earlier
  reader and delivery estimate. Before residuals that is 193.5, 222, 240
  and 294 MiB respectively. **64 and the default 128 always refuse**.
  Even 256 and 512 can refuse indefinitely. This deliberately conservative
  gate does not establish a bound on browser internals or prove usable
  profiles. Remeasure placement, Blob materialization and retention before
  considering a less restrictive mapping.
- Both private hops prefix each media record with one zero byte outside the
  payload length. JSON aborts can replace any record. Linux SO_PASSCRED
  distinguishes even zero-length records from EOF under the same deadline.
  Spawned-reader faults exercise storage, timeout and allocation errors
  through the authenticated route, including a short remainder. No partial
  attachment. Protocol faults report reader unavailability. Two local
  spawned readers exited cleanly without a traceback on disconnect before
  the header and after one full packet with a 7 MiB plus 8 byte fixture.
- Chrome with a generated WebM and intercepted video response exercises
  keyboard start, advancing frames, 1280 to 375 px resize, touch Stop and
  Enter then Space while a save reply is delayed. The matching control
  retains focus and stopped status without another media request.

## Historical ARM64 trial

Product revision b5aac973d5efe1d92d0681140572cb91e0472dd2 on piserver,
Ubuntu 26.04 ARM64, Python 3.14.4, installed Waitress 3.0.2 and extracted
distribution Caddy 2.6.2. Used temporary system.slice services, installed
postcardscene-web and postcardscene UIDs and group, separate configuration,
database, signing authority, approval, media and socket directory. Web UID
read of the 0600 recording failed. The running appliance remained separate.
Used the production web entry point and the actual PhotoListener with
managed runtime config and spawned reader, without the rest of RuntimeHost.
The service limit lookup for postcardscene-runtime.service consequently
saw the live unit while the sampled reader ran in pcs247-runtime.service.
This is isolated ARM64 evidence, not an installed upgrade or playback run.

Start each mode afresh. Log in, open a saved draft with one local whole
folder, change settings via CSRF forms, wait 4.2 seconds, then POST the
same draft and read in 64 KiB chunks. Use ascending profiles in one process
per mode. Direct loopback on 18080. HTTPS inside a network namespace with
the [stock site](247-stock-delivery.md#stock-profile) on 443, upstream
127.0.0.1:8080, trusted temporary IP certificate and no access log.
The client verified the chain. Sample service memory.current and anonymous
bytes plus system.slice sock every 10 ms until 500 ms after completion.
All eight transfers returned the expected lengths in 0.84–0.94 seconds.

MiB below. Prefix also applies to WebM. Ceiling covers source and logical
Blob. The last columns give incremental sampled aggregate service peak and
end, followed by peak incremental slice socket charge. Do not sum overlapping
counters. Each start uses 64 KiB packets and checks available memory for
the budget plus 512 MiB reserve, including finite service caps.

| Budget | Head + tail | Ceiling | Spacing s | Socket refusal | Direct peak / end / sock | HTTPS peak / end / sock |
| --- | --- | --- | --- | --- | --- | --- |
| 64 | 1 + 0.25 | 32 | 2 | 2 | 61.9 / 7.8 / 0.16 | 62.2 / 9.3 / 0.31 |
| 128 | 5 + 1 | 96 | 2 | 4 | 57.8 / 0.1 / 0.37 | 58.1 / 1.5 / 3.80 |
| 256 | 8 + 1 | 256 | 3 | 8 | 68.1 / 5.5 / 1.67 | 67.8 / 5.2 / 4.32 |
| 512 | 16 + 2 | 384 | 4 | 8 | 84.8 / 15.3 / 1.59 | 85.1 / 19.7 / 8.71 |

The first 64 MiB experiment with 2 + 0.5 MiB reached 67,174,400 bytes
over baseline on HTTPS. Reduced and repeated above. A 512 to 64 downgrade
after earlier direct transfers refused in 11 ms. The revised 64 tier has
little margin. At 512 the HTTPS socket counter overshot by 0.71 MiB even
without deliberate stalls. That build used a trial allowance of 58 MiB plus
four times the sample cap and charges slice anonymous growth since the
lowest observed start plus current socket usage. Other processes could mask
growth or provoke refusal. A web restart lost the observed floor.

At 256 MiB repeat three cycles per mode with a 4096-byte receive buffer,
read only 32 response bytes, immediately attempt a competing POST, wait
three seconds, fetch Settings, disconnect, wait four seconds, fully read
a retry, wait three seconds. All slow starts returned 200, competing POSTs
returned busy in 8–9 ms direct and 18–19 ms HTTPS. Settings remained
available and all retries returned 9 MiB. Socket usage returned to 8192
bytes after each retry. Aggregate anonymous residency after recovery was
168.0, 168.3, 168.5 MiB direct and 217.5, 217.8, 218.1 MiB HTTPS.
These short observations cannot exclude continuing growth.

## Browser trials

Headless Chrome 159.0.8154.107 on Linux x86-64 over SSH forwarding to
the direct service, real pages and media, no Playwright mute flag. FFmpeg
testsrc2 at 30 fps, five seconds, ultrafast H.264 with AAC sine, index at
end. The 16 Mbit/s target used 1280 × 720, the others 1920 × 1080.
Numbers are observed frame callbacks. Short results gave bounded-sample
feedback. 60–61 reached the two-second stop. Video was absent before the
gesture and removed afterwards. Widths 375 and 1280 had no page overflow.

| Bytes / target Mbit/s | 64 | 128 | 256 | 512 |
| --- | --- | --- | --- | --- |
| 9,921,510 / 16 | 9 | 60 | 60 | 60 |
| 17,236,250 / 26 | 11* | 36 | 61 | 60 |
| 23,566,122 / 48 | 8* | 28 | 48 | 61 |

The first row's 64 and 128 observations used the revised trial. Other
observations used a05c521 with identical browser and upper-tier windows.
Asterisks mark the superseded 64 tier. Each adjacent increase yielded
sustained motion on one more fixture. No broad camera compatibility claim.
The isolated PipeWire monitor recorded zero samples above silence on the
16 Mbit/s runs. Playing the extracted audio to the same sink produced
nonzero samples. No acoustic measurement.

On the largest fixture, sampling Chrome process PSS at roughly 100 ms
intervals gave peak increases of 119899, 120702, 100924 and 95751 KiB in
ascending order on the original trial. End changes were +26141, −8128,
−8564 and −18316 KiB. Keyboard Stop during fetch left focus on the
control and zero video elements. At 375 px the revised trial also stopped
during autosave and via touch and keyboard during motion with focus retained.
This unconstrained remote browser alone
could exceed the small appliance tiers if colocated.

## Integration and open gates

Local tests exercise the real draft, review, conversion and scheduling
owners with software playback endpoints. test_presentations covers direct
entry, copy, validation, grouping, exact picks, stale confirmation, inactive
save, separate Show and Sleep. test_photo_groups, test_guided_photos and
test_mounted_photos exercise exact streams across sources, overlap, missing
items, mixed groups and mount decoys with simulated topology. The extended
remote-copy journey checks ordered images and unchanged active state
during a FIFO-stalled video read, timeout, child retirement and successful
retry. test_photo_recovery covers the rendered narrow selection and recovery.
No final #237 acceptance.

Still require the actual installed service topology, real mounted outage,
remote direct LAN and external TLS enrollment, forwarding and renewal,
restart and crash under pressure, protocol and malformed client cases,
matched refusal and control loads, spill and FD accounting, near-threshold
and sustained pressure, and playback headroom. Verify constrained and local
browser memory and disk near Blob ceilings, overlapping tabs, more recording
types and cancellation races. The remaining integrated #237 browser journey
and independent review stay open. No release or hardware support claim.
