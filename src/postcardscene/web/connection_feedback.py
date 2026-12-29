"""Public feedback vocabulary. Never include requests, exceptions or server text."""

from datetime import datetime

MESSAGES = {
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
    "busy": "Another test is in progress. Try again shortly.",
    "pending": "Unverified. Waiting for the runtime.",
    "sleep": "Refresh paused. Try again when the frame is awake.",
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
    "auth": "Access refused. Check project permissions or replace the token.",
    "hidden": "Project missing or hidden. Check the number and access.",
    "redirect": "Redirect refused. Use the final HTTPS origin.",
    "tls": "Certificate verification failed. Ask the host administrator to repair HTTPS.",
    "limit": "Request limit reached. Wait before retrying.",
    "server": "Service unavailable. Try again later.",
    "type": "Expected JSON. Check the GitLab service address.",
    "size": "Response too large. Check the service.",
    "invalid": "Invalid response. Check the project and service.",
    "http": "Unexpected server status. Check the service and project.",
    "ok": "Connected successfully.",
    "empty": "No open issues visible. Check the project and access.",
    "used": "Switch away from the selected show and detach dependent Widgets before changing access or removing.",
    "storage": "Could not confirm the change. Reload to check saved settings before trying again.",
}


def summary(data, zone):
    def stamp(value):
        return (
            datetime.fromtimestamp(value, zone).strftime("%d %b %Y %H:%M:%S %Z")
            if value
            else "Never"
        )

    state = data["state"]
    value = (
        "No data available"
        if state == "unavailable"
        else (f"Latest open issue #{data['iid']}" if data["iid"] else MESSAGES["empty"])
    )
    when = stamp(data["next"]) if data["next"] else "Paused until Retry or edit"
    if data["asleep"]:
        when = MESSAGES["sleep"]
    elif data["running"]:
        when = "Refreshing…"
    reason = "" if data["reason"] == "ok" else MESSAGES[data["reason"]]
    return f"{state.title()} · {value}\nLast success {stamp(data['success'])} · Last attempt {stamp(data['attempt'])}\nNext refresh · {when}\n{reason}".strip()
