# Add folders and web pages

[User guide](index.md) · [Administration and troubleshooting](operations.md)

A Source is a folder or a web address the frame can use. For a photo
show, [Presentations](composition.md#prepare-a-photo-presentation) sets up
the Sources for you. Open **Advanced → Sources** to manage them, add videos
or websites and check folder scans. Your files stay where they are.

## News and data

Open **Sources** over HTTPS or in local setup. Choose an endpoint that
allows the frame to retain and display public information with a short
credit. Check the suggested name and credit. Enabled Sources refresh even
off screen while Presentation or Screensaver is running. Each Test also
uses provider quota. Leave secrets out of addresses and field names.

- For **News feed**, paste the final HTTPS RSS 2.0 or Atom 1.0 address.
  Choose the age limit and number of titles, then **Test and preview**.
  If the publisher omits dates, choose no age limit.
- For **Mapped JSON**, enter the final HTTPS address and, if required,
  the provider's X-Api-Key in the protected key field. Use **Test and
  inspect** and select a field such as rates → USD. Give it a label
  such as “1 EUR”, choose Number, four decimal places and the unit USD.
  Array positions follow row numbers even if the publisher reorders rows.

Save the Source. In a Rich Scene add **Headlines** and choose up to two
feeds, or add **Mapped value** and choose a field. Check the preview
before showing the presentation. Test results are separate from saved
refreshes. Allow time for the first successful refresh.

If a field disappears, switch away from any selected show using the
Source and remove its screensaver rows. Inspect again and use **Replace
field** to choose a replacement of the same type. Check units and affected
uses before confirming. For a different type, add a new field and update
the Widgets. Reopen drafts to refresh changed selections. After restore,
review the destination and re-enter any required key before resuming.

## Before adding a filesystem Source

On the appliance, use `sudoedit /etc/postcardscene/config.py` to approve
the smallest directories that contain the media you want to share.
For example, for local albums in `/srv/photos` and an SMB share already
mounted at `/mnt/family`, set the following.

```python
MEDIA_ALLOWED_ROOTS = ["/srv/photos", "/mnt/family"]
```

Use absolute paths without symlinks. You cannot approve `/` or use `..`
to go outside an approved folder. Give the `postcardscene` account read
access to files and permission to enter the directories. The web account
does not need direct access. The browser cannot grant these permissions.
After editing, reload the configuration. This interrupts playback.

```bash
sudo systemctl restart postcardscene-web.service postcardscene-runtime.service
```

## Add or edit a Source

1. Log in, open **Sources**, and choose **Add Source**.
2. Enter a recognizable **Name** and select the **Kind**:
   - **Local directory**: a directory on local host storage.
   - **Mounted network directory**: an already-mounted Linux NFS/SMB directory.
3. Enter the absolute **Path** beneath an allowed root. This advanced form uses
   direct entry. To browse local or mounted folders, use [Presentations](composition.md#prepare-a-photo-presentation).
4. Select **Include subdirectories** for recursive discovery. Leave it unchecked
   for direct-only discovery of files immediately inside the chosen directory.
   Descendant symlink files and directories are not followed.
5. Leave **Enabled** checked to allow catalog refresh, then choose **Save Source**.

For network storage, Linux must already have mounted the share. PostcardScene V0
**does not mount shares, collect NAS credentials here, or run mount/unmount
commands**. A missing network mount is treated as unavailable; a similarly named
local directory is not a substitute for the configured network storage.

Use **Edit** on a Source to change these fields. Renaming alone keeps its catalog
and refresh history and does not queue another refresh. Changing kind, path or
recursive behavior clears the old derived catalog and queues a fresh build if the
Source is enabled. A Source with individual photo picks keeps its kind, path
and recursion setting locked, even while disabled. Create another Source or
presentation to use a different folder. Your files stay intact.

Turn off **Enabled** to keep a Source and its catalog but stop using it.
Enable it again to request a new scan.

## Refresh the catalog

After adding, replacing or removing files, choose **Refresh** on the
enabled Source. V0 has no periodic scan. **Catalog refresh queued** means
the player will scan in the background. Reload **Sources** to check progress.
If it stays queued, check the [runtime service](operations/runtime.md#services-and-logs).
If a Source saved but the refresh request failed, retry **Refresh**.

## Understand health and counts

The page shows the last scan even if the drive has since gone offline.
Check the time of the last successful scan before relying on counts.

| Status | What to do |
| --- | --- |
| **Never scanned** | Check that the Source is enabled and choose **Refresh**. |
| **Refresh queued** | Wait for the player to start the scan. |
| **Refreshing / interrupted** | Reload later. If unchanged, check the service and storage. |
| **Ready** | The scan finished. Check for pending or failed photo details if items are missing. |
| **Source unavailable** | Check the drive, network mount and permissions, then refresh. |
| **Needs attention** | Check service logs and storage before retrying. |
| **Cancelled** | Request another scan when ready. |
| **Disabled** | Enable the Source to scan or play it again. |

An interrupted scan or NAS outage leaves previously indexed files listed.
A complete scan removes entries for files that are gone. File counts do
not guarantee [format compatibility](composition.md#image-compatibility).
Restore a missing share at the same path and refresh it. Never change its
kind to local to bypass a mount problem.

## Delete a Source

Open **Edit** and choose **Delete Source**. If a Widget uses it, reassign
or remove that Widget first. Deleting a Source removes its catalog but
leaves original files intact.

## Web URL Sources

Choose **Add web Source**, enter a **Name** and **Display URL**, leave
**Enabled** checked and save. Use an absolute HTTP or HTTPS address such
as `https://example.org/`. The frame must be able to reach it, including
any local network address. HTTPS needs a certificate the browser trusts.

Do not put passwords or secrets in the URL. Embedded login details, local
files and scripts are rejected. Treat share links as private. Choose a page
that works unattended. Cookies can persist between visits but are separate
from administration and excluded from backups. There is no automatic login.

[Add a Web view Widget, Scene and Sequence](composition.md#mix-photos-video-and-web-pages)
to show the page. Saving does not load it. Each new visit loads the address
again. While paused, scripts on the page can still update it. There is no
periodic reload option.

If a page fails to load, the player retries once before moving on. An HTTP
error page can still count as loaded. Check the URL, network and certificate
if the wrong page appears. For URL limits and browser isolation see the
[technical reference](architecture/rendering.md#web-content-isolation).
