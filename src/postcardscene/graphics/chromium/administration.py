"""One private kiosk visit. No caller-supplied navigation or CDP commands."""

import base64
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from .. import local_input
from ._cdp import PageControl
from ._errors import ChromiumError, Deadline, Failure
from ._visit_profile import VisitProfile

# A fixed outer document stays in the only tab. Frame CSP and sandbox apply
# before navigation, including paths that never pass through the network.
_SHELL = """<!doctype html><title>Frame setup</title>
<style>body{margin:0;background:black}iframe{border:none;width:100vw;height:100vh;display:block}
#notice{position:fixed;top:0;width:100%;box-sizing:border-box;padding:5vh 5vw 1rem;
background:#402900;color:white;font:600 clamp(20px,2.4vh,42px)/1.35 sans-serif;
text-align:center;z-index:10;border-bottom:4px solid #ffc44d}
</style>
<div id="notice" hidden><span role="alert"></span><span aria-live="off"></span></div>
<iframe title="Frame administration" sandbox="allow-scripts allow-same-origin allow-forms"
 allowfullscreen src="/local/"></iframe>"""

# Chromium isolated world. No credentials, key values or DOM content cross
# the binding. Bound the age both at dispatch and on the runtime pipe.
_GUARD = """
(() => {
    const allowed = value => {
        const url = new URL(value, location.href);
        return url.origin === location.origin && !url.username && !url.password
            && url.protocol === location.protocol && url.pathname.startsWith('/local/');
    };
    const stop = event => {event.preventDefault(); event.stopImmediatePropagation();};
    const watch = (name, fn) => addEventListener(name, fn, true);
    for (const name of ['contextmenu','auxclick','dragstart','drop'])
        watch(name, stop);
    watch('click', event => {
        const link = event.target.closest?.('a,area');
        if (link && (event.ctrlKey || event.shiftKey || event.metaKey ||
            event.altKey || link.target || link.download || !allowed(link.href))) stop(event);
    });
    watch('submit', event => {
        if (event.target.target || !allowed(event.submitter?.formAction || event.target.action))
            stop(event);
    });
    if (window === top) return;
    navigation.addEventListener('navigate', event => {
        if (!allowed(event.destination.url)) stop(event);
    });
    // Revocation also applies when Chrome already buffered the entire file.
    // Destroy the media pipeline before waiting for a replacement document.
    async function checkLogin() {
        if (!document.body?.hasAttribute('data-local-login')) return;
        try {
            const response = await fetch('/local/.session', {
                method: 'HEAD', cache: 'no-store', redirect: 'error',
                signal: AbortSignal.timeout(3000)
            });
            if (response.status === 204) return setTimeout(checkLogin, 1000);
            if (response.status !== 401) throw new Error();
            for (const media of document.querySelectorAll('video')) {
                media.muted = true;
                media.pause();
                media.removeAttribute('src');
                media.load();
            }
            document.body.replaceChildren();
            location.replace('/local/login');
        } catch {
            frameInteraction('unavailable');
        }
    }
    watch('DOMContentLoaded', checkLogin);
    const activity = time => {
        if (!document.hidden && document.hasFocus() && performance.now() - time < 500)
            frameInteraction('active');
    };
    for (const name of ['keydown', 'pointerdown', 'wheel'])
        watch(name, event => {
            if (!event.isTrusted || event.repeat || document.hidden) return;
            // The first press reaches capture before Chrome focuses the iframe.
            if (name === 'pointerdown' && !document.hasFocus())
                setTimeout(activity, 0, event.timeStamp);
            else activity(event.timeStamp);
        });
})();
"""


def _require(condition):
    if not condition:
        raise ChromiumError(Failure.NAVIGATION_FAILED)


class _AdministrationPage(PageControl):
    def __init__(self, profile, origin, visit):
        super().__init__(profile.pipe, profile.process)
        self.origin = origin
        self.visit = visit
        self.shell = origin + "/local/.frame"
        self.initial = True
        self.pending = set()
        self._tag = 0
        self.last_poll = monotonic()

    def open(self, deadline):
        self.attach(deadline)

        def command(method, **params):
            return self._call(method, params, deadline, Failure.CDP_STARTUP)[0]

        self._call(
            "Target.setAutoAttach",
            {
                "autoAttach": True,
                "flatten": True,
                "waitForDebuggerOnStart": True,
                "filter": [{"type": "page"}],
            },
            deadline,
            Failure.CDP_STARTUP,
            browser=True,
        )
        command("Runtime.enable")

        command(
            "Runtime.addBinding", name="frameInteraction", executionContextName="frame"
        )
        command(
            "Page.addScriptToEvaluateOnNewDocument", source=_GUARD, worldName="frame"
        )
        command("Network.setBypassServiceWorker", bypass=True)
        command("Network.setCacheDisabled", cacheDisabled=True)
        command(
            "Fetch.enable",
            patterns=[
                {"urlPattern": "*"},
                {
                    "urlPattern": "*",
                    "resourceType": "Document",
                    "requestStage": "Response",
                },
            ],
        )
        self.check(deadline)
        _require(
            command("Network.setCookie", **self.visit.cookie(self.origin)).get(
                "success"
            )
        )
        self._check_cookie(deadline)
        _require(self.navigate(self.shell, deadline) == self.shell)
        self.inspect(deadline)

    def inspect(self, deadline):
        self.check(deadline)
        tree = self._call("Page.getFrameTree", {}, deadline, Failure.CDP_FAILED)[0][
            "frameTree"
        ]
        _require(tree["frame"]["url"] == self.shell)
        children = tree.get("childFrames", [])
        _require(len(children) == 1 and not children[0].get("childFrames"))
        child = children[0]["frame"]
        _require(not child.get("unreachableUrl") and self._local(child["url"]))
        if monotonic() >= self.check_cookie_at:
            self._check_cookie(deadline)
        self.last_poll = monotonic()

    def _check_cookie(self, deadline):
        result, _ = self._call(
            "Network.getCookies",
            {"urls": [self.origin + "/local/"]},
            deadline,
            Failure.CDP_FAILED,
        )
        expected = self.visit.cookie(self.origin)
        proofs = [
            item for item in result["cookies"] if item["name"] == expected["name"]
        ]
        _require(
            len(proofs) == 1
            and proofs[0]["session"]
            and all(
                proofs[0].get(key) == value
                for key, value in expected.items()
                if key != "url"
            )
        )
        self.check_cookie_at = monotonic() + 1

    def _local(self, url):
        return url.startswith(self.origin + "/local/") and url != self.shell

    def _request(self, event):
        url = event["request"]["url"]
        if self.initial:
            self.initial = False
            _require(url == self.shell and event["frameId"] == self._target)
            return "fulfillRequest", {
                "responseCode": 200,
                "responseHeaders": [
                    {"name": "Content-Type", "value": "text/html"},
                    {
                        "name": "Content-Security-Policy",
                        "value": f"default-src 'none'; style-src 'unsafe-inline'; frame-src {self.origin}/local/; base-uri 'none'",
                    },
                ],
                "body": base64.b64encode(_SHELL.encode()).decode(),
            }
        if event["resourceType"] == "Media" and not self.visit.allow_video:
            return "failRequest", {"errorReason": "BlockedByClient"}
        document = event["resourceType"] == "Document"
        if not document and url.startswith(self.origin + "/favicon.ico"):
            return "failRequest", {"errorReason": "BlockedByClient"}
        _require(
            self._local(url)
            or (not document and url.startswith(self.origin + "/static/"))
        )
        if document:
            _require(event["frameId"] != self._target)
        if "responseErrorReason" in event:
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        if "responseStatusCode" in event:
            headers = {h["name"].lower(): h["value"] for h in event["responseHeaders"]}
            if 300 <= event["responseStatusCode"] < 400:
                target = urljoin(url, headers["location"])
                _require(self._local(target) and not urlsplit(target).username)
            else:
                _require(headers.get("x-postcardscene-visit") == "local")
                _require(headers.get("content-type", "").startswith("text/html"))
                _require("content-disposition" not in headers)
        return "continueRequest", {}

    def _receive(self, deadline, failure):
        # Fetch must be answered while Page.navigate or a health call is
        # awaiting its own reply. Negative IDs cannot alias ordinary calls.
        while True:
            event = super()._receive(deadline, failure)
            if event.get("id") in self.pending:
                self.pending.remove(event["id"])
                _require(event.get("sessionId") == self._session and "result" in event)
                continue
            method = event.get("method")
            if method in (
                "Page.windowOpen",
                "Page.interstitialShown",
                "Page.javascriptDialogOpening",
            ):
                raise ChromiumError(Failure.NAVIGATION_FAILED)
            if method == "Target.attachedToTarget":
                _require(event["params"]["targetInfo"]["targetId"] == self._target)
            if method == "Runtime.bindingCalled":
                _require(event["params"]["payload"] != "unavailable")
                if (
                    event["sessionId"] == self._session
                    and event["params"]["name"] == "frameInteraction"
                    and event["params"]["payload"] == "active"
                    and monotonic() - self.last_poll < 1
                ):
                    self.visit.activity(monotonic())
                continue
            if method != "Fetch.requestPaused":
                return event
            _require(event["sessionId"] == self._session and len(self.pending) < 64)
            params = event["params"]
            operation, options = self._request(params)
            self._tag -= 1
            self.pending.add(self._tag)
            self.connection.send_command(
                json.dumps(
                    {
                        "id": self._tag,
                        "method": "Fetch." + operation,
                        "sessionId": self._session,
                        "params": {"requestId": params["requestId"], **options},
                    }
                ),
                deadline,
                failure,
            )


class AdministrationBrowser:
    """A fixed visit under the same Chromium group, profile and page owners."""

    def __init__(self, session, command, config):
        from postcardscene.web.local_origin import local_origin

        self.compositor_pid = None
        self.keyboard = local_input.setup_keyboard(local_input.EMITTER)
        self.origin = local_origin(config)
        self.profile = VisitProfile(session, command)
        self.authenticated = False
        self._page = None
        self._profile_lock = Lock()

    def recover(self):
        # The PAM runtime directory can be absent at boot without a seat.
        # Do not prevent unrelated runtime work or skip an existing profile.
        try:
            self.profile.parent.lstat()
        except FileNotFoundError:
            return
        self.profile.recover()

    def available(self):
        """Return the qualified peer for an offer, without changing a live pin."""
        try:
            with self._profile_lock:
                if self.profile.path is not None:
                    return None
                pid = self.profile.session._recorded_pid()
                self._check_keyboard(pid)
                # The seat or its private subtree may have appeared since boot.
                self.profile.recover()
                return pid
        except (ChromiumError, OSError, ValueError, ElementTree.ParseError):
            return None

    def _check_keyboard(self, pid):
        _require(os.access(local_input.EMITTER, os.X_OK))
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        directory = Path(argv[argv.index(b"-C") + 1].decode())
        _require(directory == self.profile.session.control_directory / "setup")
        root = ElementTree.parse(directory / "rc.xml")
        (actual,) = root.findall("keyboard")
        _require(ElementTree.tostring(actual) == ElementTree.tostring(self.keyboard))

    def _connected(self):
        return self.profile.session.inspect(
            compositor_pid=self.compositor_pid
        ).available

    def start(self, visit, cancelled):
        deadline = Deadline(10, cancelled)
        try:
            _require(self.profile.path is None and self._connected())
            self._check_keyboard(self.compositor_pid)
            deadline.check(Failure.CDP_STARTUP)
            with self._profile_lock:
                self.profile.launch()
            self._page = _AdministrationPage(self.profile, self.origin, visit)
            self._page.open(deadline)
        except (KeyError, TypeError, OSError, ValueError, ElementTree.ParseError):
            raise ChromiumError(Failure.CDP_STARTUP) from None

    def operating_policy(self, status, until, cancelled):
        """Keep a trusted warning outside the editor and acknowledge silence."""
        notice = countdown = ""
        if until:
            left = max(0, int(until - monotonic()))
            notice = "Maintenance ends automatically. Save before exit."
            countdown = f" {left // 60}:{left % 60:02} remaining."
        elif status.sleep_at:
            due = datetime.fromtimestamp(status.sleep_at, UTC)
            notice = f"Sleep at {due:%H:%M:%S} UTC. Save now. Unsaved changes will be lost. Continue cannot delay Sleep."
        elif status.state == "degraded":
            notice = "Sleep timing unavailable. Save unfinished work."
        elif status.desired_mode == "screensaver":
            notice = "Screensaver deferred · Video preview paused"
        policy = json.dumps([not self._page.visit.allow_video, notice, countdown])
        expression = (
            """(([blocked,warning,countdown])=>{
            const bar=document.getElementById('notice');
            const frame=document.querySelector('iframe');
            const doc=frame.contentDocument;
            if(!doc || !bar) return false;
            const [alert,timer]=bar.children;
            if(alert.textContent!==warning || timer.textContent!==countdown) {
                const previousHeight=frame.clientHeight;
                if(alert.textContent!==warning) alert.textContent=warning;
                timer.textContent=countdown;
                bar.hidden=!warning;
                frame.style.marginTop=bar.offsetHeight+'px';
                frame.style.height='calc(100vh - '+bar.offsetHeight+'px)';
                const active=doc.activeElement;
                if(frame.clientHeight<previousHeight && !document.fullscreenElement &&
                   active && active!==doc.body) {
                    active.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
                }
            }
            if(!doc.framePolicy){
                doc.framePolicy=true;
                doc.editorFocus=doc.activeElement;
                doc.addEventListener('focusin',event=>{
                    if(!doc.fullscreenElement) doc.editorFocus=event.target;
                },true);
                doc.exitPreview=()=>{
                    if(!doc.forceNotice || !document.fullscreenElement || doc.exiting) return;
                    doc.exiting=true;
                    const editor=doc.editorFocus;
                    document.exitFullscreen().then(()=>{
                        if(editor?.isConnected && doc.activeElement===doc.body) editor.focus();
                        if(editor && editor!==doc.body && doc.activeElement===editor)
                            editor.scrollIntoView({block:'nearest'});
                    }).catch(()=>{}).finally(()=>{doc.exiting=false;});
                };
                doc.addEventListener("fullscreenchange",doc.exitPreview);
                const stop=e=>{
                    if(doc.blocked && e.target instanceof frame.contentWindow.HTMLMediaElement){
                        e.target.pause();
                        e.target.muted=true;
                    }
                };
                for(const name of ['play','playing','volumechange']) doc.addEventListener(name,stop,true);
            }
            doc.blocked=blocked;
            const phase=doc.body?.hasAttribute("data-local-login") ? "setup" : "login";
            doc.forceNotice=blocked || Boolean(warning);
            doc.exitPreview();
            if(!blocked) return phase;
            return Array.from(doc.querySelectorAll('video,audio')).every(media=>{
                media.pause();
                media.muted=true;
                return media.paused && media.muted;
            }) ? phase : false;
        })("""
            + policy
            + ")"
        )
        phase = self._page.evaluate(
            expression, Deadline(1, cancelled), Failure.CDP_FAILED
        )
        _require(phase in ("setup", "login"))
        self.authenticated = phase == "setup"

    def poll(self, cancelled):
        try:
            _require(self._connected())
            self._page.inspect(Deadline(1, cancelled))
        except (KeyError, TypeError, OSError, ValueError):
            raise ChromiumError(Failure.CDP_FAILED) from None

    def stop(self):
        with self._profile_lock:
            self.profile.stop()
        self.authenticated = False
        self._page = None
