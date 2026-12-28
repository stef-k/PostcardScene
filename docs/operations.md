# Administration and troubleshooting

[User guide](index.md) · [First installation](operations/installation.md) · [Create a presentation](composition.md)

<a id="release-inputs-138"></a>
<a id="read-only-managed-host-preflight-139"></a>
<a id="managed-initial-installation-140"></a>
<a id="production-control-plane-131"></a>
<a id="linux-graphical-session-62"></a>
<a id="hdmi-output-reconciliation-63"></a>
<a id="isolated-chromium-control-64"></a>
<a id="shared-surface-and-overlay-capability-65"></a>
<a id="weekly-schedule-and-temporary-overrides"></a>
<a id="panel-power-capabilities-111"></a>
<a id="live-panel-runtime-and-local-control-113"></a>
<a id="display-settings-and-status"></a>

## Administration

Use the web interface for everyday settings. Use a Linux console or SSH
for installation, service changes, password recovery and archive commands.

| Task | Instructions |
| --- | --- |
| Prepare the host | [Requirements](operations/installation.md#host-requirements) · [Verify the download](operations/installation.md#download-and-verify) · [Install](operations/installation.md#install-and-create-an-administrator) |
| Set up playback | [Enable the frame](operations/installation.md#enable-the-frame) · [Allow media folders](sources.md#before-adding-a-filesystem-source) · [HDMI audio](operations/runtime.md#hdmi-audio) |
| Manage access | [SSH tunnel](operations/installation.md#connect-from-another-device) · [HTTPS](operations/runtime.md#network-access) · [Sign out](operations/runtime.md#signing-out) |
| Control operating hours | [Schedule](operations/runtime.md#weekly-schedule-and-temporary-overrides) · [Display power](operations/display.md#display-settings-and-status) · [Enable CEC](operations/installation.md#enable-hdmi-cec) |
| Protect data | [Back up and verify](operations/installation.md#back-up-the-frame) · [Daily backups](operations/installation.md#schedule-daily-backups) · [Restore or replace a machine](operations/installation.md#restore-a-backup) |
| Maintain the appliance | [Update Chrome](operations/installation.md#install-and-update-chrome) · [Update PostcardScene](operations/installation.md#update-the-frame) · [Remove and reinstall](operations/installation.md#remove-and-reinstall) · [Erase application data](operations/installation.md#start-over-permanently) |

<a id="installed-runtime-service-122"></a>
<a id="installed-web-service-125"></a>
<a id="owned-storage-snapshot-123"></a>
<a id="playback-worker-capability-89"></a>
<a id="installed-read-only-diagnostics-141"></a>

## Troubleshooting

| Symptom | First steps |
| --- | --- |
| Setup stopped at the administrator prompt | [Resume setup](operations/installation.md#install-and-create-an-administrator) with the same bundle. |
| Cannot open the sign-in page | Check the [SSH tunnel](operations/installation.md#connect-from-another-device) is still open, then check the [web service](operations/runtime.md#services-and-logs). |
| Forgotten password or too many attempts | [Recover access](operations/runtime.md#recover-administrator-access) from the host. |
| **Set up frame** is missing | Check the [local setup requirements](operations/runtime.md#setup-on-the-appliance) or connect remotely. |
| Black screen or wrong show | Compare the selection with [player status](operations/runtime.md#check-playback), then check Pause and Schedule. |
| A moving clock replaces photos | Check [static display time](operations/display.md#clock-screensaver) and folder availability. |
| The TV stays on or fails to wake | Check [signal and power status](operations/display.md#troubleshoot-panel-status) and the TV's own timer. |
| New files missing or NAS offline | Reconnect storage, [refresh the catalog](sources.md#refresh-the-catalog) and check the last successful scan. |
| A video skips or plays silently | Check [file compatibility](composition.md#video-compatibility), [HDMI routing and Widget volume](operations/runtime.md#hdmi-audio). |
| A draft stopped saving | [Recover pending edits](composition.md#overlap-and-recovery) before closing the tab. |
| Storage warning or failed backup | Check [free space](operations/runtime.md#low-disk-space), the destination mount and [backup timer](operations/installation.md#schedule-daily-backups). |
| Update stopped | Preserve both releases and follow [interrupted update recovery](operations/installation.md#interrupted-update). |

For persistent problems, run the [installation check](operations/installation.md#check-the-installation)
and inspect [service logs](operations/runtime.md#services-and-logs).

## Technical references

[Architecture](architecture.md) · [Installer and recovery](reference/installation.md) · [Runtime and web services](reference/runtime.md) · [Graphics and panel control](reference/display.md)
