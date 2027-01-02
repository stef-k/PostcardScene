"""Public feedback vocabulary. Never include requests, exceptions or server text."""

from datetime import datetime

MESSAGES = {
    "credit": "Enter a display credit of up to 64 characters.",
    "shared": "Confirm changes to all listed uses.",
    "mapping": "Check field types, distinct labels, decimals and units. Currency needs a three-letter uppercase code.",
    "repair": "Confirm the replacement path.",
    "rights": "Confirm permission and credit before saving.",
    "endpoint": "Use a final HTTPS URL without secret parameters or escapes.",
    "no_store": "Storage prohibited. Choose an endpoint that allows caching.",
    "short_sample": "No further eligible sample for this layout.",
    "no_matches": "No matching media.",
    "missing": "Media missing or access withdrawn. Check the selection.",
    "changed": "Media changed. Refresh and retry.",
    "unavailable": "Check the selected media and retry.",
    "version": "Immich 4.0.1 is required. No key was sent.",
    "account": "Use the same server and account or create a new Source.",
    "permissions": "Grant the listed read permissions and try again.",
    "place": "Check the saved place and settings.",
    "query": "Enter a place or postal code of 2 to 80 characters.",
    "permission": "Acknowledge Search before finding places.",
    "consent0": "Authorize the primary forecast destination.",
    "consent1": "Authorize the backup forecast destination.",
    "choice": "Choose a place again.",
    "configuration": "Check the service and access settings.",
    "name": "Enter a name up to 128 characters.",
    "origin": "Enter an HTTPS origin without a path. Public services use port 443.",
    "project": "Enter a positive project number up to 9223372036854775807.",
    "minutes": "Choose a whole number from 5 to 1440 minutes.",
    "token": "Enter a new token (1–512 visible ASCII characters without spaces).",
    "clear": "Confirm Clear token to use anonymous access.",
    "credential": "Credential unavailable. Ask the host administrator to check the key or replace the token.",
    "review": "Review the destination and current approvals, re-enter any token and confirm before saving.",
    "approval": "Ask the host administrator to approve this exact private service. Review and save the current addresses.",
    "conflict": "Settings changed. Reload before editing again.",
    "capacity": "All 32 connection slots are used. Remove an unused connection first.",
    "busy": "Busy. Finish the current operation or retry shortly.",
    "saved_busy": "Busy. Retry after the saved refresh.",
    "waiting": "Waiting for the current refresh…",
    "pending": "Unverified. Waiting for the runtime.",
    "sleep": "Asleep · retry after wake.",
    "offline": "Runtime unavailable. Check frame status and try again.",
    "disabled": "Disabled. Enable refresh to see saved results.",
    "queued": "Retry requested for saved settings.",
    "wait": "Wait for the server delay or one minute between attempts.",
    "testing": "Testing…",
    "expired": "Test stopped. Start a new test.",
    "timeout": "Timed out. Check connectivity and retry.",
    "network": "Network unavailable. Check the connection and retry.",
    "dns": "Server name lookup failed. Check the address and retry.",
    "destination": "Destination denied. Check the address and host approval.",
    "auth": "Access refused. Check access terms and your key or token.",
    "hidden": "Project missing or hidden. Check the number and access.",
    "redirect": "Redirect refused. Use the final HTTPS origin.",
    "tls": "Certificate verification failed. Ask the host administrator to repair HTTPS.",
    "limit": "Request limit reached. Wait before retrying.",
    "server": "Service unavailable. Try again later.",
    "type": "Unexpected content type. Check the service.",
    "size": "Response too large. Check the service.",
    "invalid": "Invalid response. Check the service.",
    "http": "Unexpected server status. Check the service and project.",
    "ok": "Connected successfully.",
    "empty": "No open issues visible. Check the project and access.",
    "used": "Switch away from the selected show and detach screensaver rows before changing access. Remove dependent Widgets before deleting.",
    "storage": "Could not confirm the change. Reload to check saved settings before trying again.",
}


def selection_status(selection, stamp):
    count = selection["matches"]
    reason = selection["reason"]
    status = (
        f"Refreshing · {selection['requests']} requests"
        if selection["requests"] is not None
        else {
            "capacity": "Index full. Narrow the selection.",
            "incomplete": "Refresh limit reached. Try an album or individual picks.",
            "query": "Check album access or change the selection.",
            "ok": "Current" if count is not None else "Expired",
            "pending": "Waiting for first refresh",
        }.get(reason, MESSAGES.get(reason, "Check access and retry."))
    )
    lines = [status]
    if count is not None:
        lines.append(f"{count} matches" if count else "No matches")
    if selection["missing"]:
        missing = selection["missing"]
        lines.append(
            f"{missing} pick missing" if missing == 1 else f"{missing} picks missing"
        )
    if selection["stale"]:
        lines.append("Stale")
    lines.append("Last completed " + stamp(selection["last"]))
    if selection["retry"] is not None:
        lines.append(f"Next check in {selection['retry']} s")
    return " · ".join(lines)


def summary(data, zone):
    def stamp(value):
        return (
            datetime.fromtimestamp(value, zone).strftime("%d %b %Y %H:%M:%S %Z")
            if value
            else "Never"
        )

    if "selections" in data:
        return " / ".join(
            f"{i}. {selection_status(item, stamp)}"
            for i, item in enumerate(data["selections"], 1)
        )

    state = data["state"]
    value = (
        "No data available"
        if state == "unavailable"
        else (f"Latest open issue #{data['iid']}" if data["iid"] else MESSAGES["empty"])
    )
    if "content" in data:
        content = data["content"]
        if "titles" in content:
            value = (
                f"{len(content['titles'])} eligible headlines"
                if content["titles"]
                else "No eligible headlines. Check URL and age."
            )
        else:
            value = " · ".join(
                item.get("error", "Available") for item in content["values"].values()
            )
    if "members" in data:
        from postcardscene.connections.weather import NAMES

        b = data.get("weather")
        value = "No data available"
        if b:
            value = f"{b['place']} · {b['temperature']}°C · {b['condition'] or 'Conditions unknown'} · {NAMES[b['supplier']]}"
            if b["backup"]:
                value += " · Using backup"
            if b["humidity"] is None:
                value += " · Humidity missing"
            if not b["daily"]:
                value += (
                    " · Daily boundaries differ"
                    if b.get("zone_mismatch")
                    else " · No forecast"
                )
            else:
                from zoneinfo import ZoneInfo

                today = datetime.now(ZoneInfo(b["zone"])).date().isoformat()
                day = b["daily"].get(today, {})
                if not day.get("range"):
                    value += " · No high/low"
                if not day.get("condition"):
                    value += " · No daily condition"
        for k, m in data["members"].items():
            due = stamp(m["next"]) if m["next"] else "Retry or repair"
            value += f"\n{NAMES[k]} · {MESSAGES[m['reason']]} Eligible {due}"
    when = stamp(data["next"]) if data["next"] else "Paused until Retry or edit"
    if data["asleep"]:
        when = MESSAGES["sleep"]
    elif data["running"]:
        when = "Refreshing…"
    reason = "" if data["reason"] == "ok" else MESSAGES[data["reason"]]
    if data.get("age") is not None:
        value += f" · {int(data['age'])} s old"
    if data.get("overdue"):
        value += f" · {int(data['overdue'])} s overdue"
    return f"{state.title()} · {value}\nLast success {stamp(data['success'])} · Last attempt {stamp(data['attempt'])}\nNext refresh · {when}\n{reason}".strip()
