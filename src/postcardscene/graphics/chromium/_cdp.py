"""Private, bounded CDP subset for one browser and one flattened page session."""

import json
import logging
import re
import select
import socket
import struct
import time
from contextlib import suppress

from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect

from ._errors import ChromiumError, Deadline, Failure
from ._launch import BLACK_PAGE, OwnedProcess, Profile

MESSAGE_LIMIT = 256 * 1024
_LOGGER = logging.Logger("postcardscene.private_cdp")
_LOGGER.addHandler(logging.NullHandler())
_LOGGER.propagate = False


class _CDPConnection(ClientConnection):
    """Use the sync reader, but own the deadline of each CDP frame write."""

    def send_command(self, wire, deadline, failure):
        # Connection.send() acquires this mutex without a timeout. Wait
        # in deadline-bounded slices and recheck cancellation on acquisition.
        while not self.protocol_mutex.acquire(timeout=deadline.check(failure)):
            pass
        try:
            while True:
                deadline.check(failure)
                if callable(wire):
                    if not select.select(
                        [], [self.socket], [], deadline.check(failure)
                    )[1]:
                        continue
                    deadline.check(failure)
                    payload = wire().encode()
                else:
                    payload = wire.encode()
                self.protocol.send_text(payload)
                frames = self.protocol.data_to_send()
                if len(frames) != 1 or not frames[0]:
                    raise OSError("expected a single CDP frame")
                (frame,) = frames
                if not callable(wire):
                    deadline.check(failure)
                try:
                    written = self.socket.send(frame, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    # No bytes committed and compression is disabled. Readmit the
                    # entire update after the next writable notification.
                    if callable(wire):
                        continue
                    raise
                if written != len(frame):
                    raise OSError("incomplete CDP frame")
                break
        except OSError:
            # A partial frame cannot be followed by another command.
            with suppress(OSError):
                self.disconnect()
            raise
        finally:
            self.protocol_mutex.release()

    def disconnect(self):
        # Retirement kills and verifies the owned browser separately. A close
        # handshake would queue on the same mutex we may just have timed out on.
        with suppress(OSError):
            self.socket.shutdown(socket.SHUT_RDWR)
        try:
            self.socket.close()
        finally:
            self.recv_messages.close()  # Wake a reader paused at the queue limit.


def connect_browser(profile: Profile, process: OwnedProcess, deadline: Deadline):
    """Read only fresh browser-owned metadata; never discover via a public URL."""
    started = time.monotonic()
    diagnostic = ["metadata", 0]
    try:
        return _connect_browser(profile, process, deadline, diagnostic)
    except ChromiumError as error:
        if error.reason == Failure.CDP_STARTUP:
            logging.getLogger(__name__).warning(
                "Chromium startup failed at %s after %.3fs (%d timeouts)",
                diagnostic[0],
                time.monotonic() - started,
                diagnostic[1],
            )
        raise


def _connect_browser(profile, process, deadline, diagnostic):
    while True:
        pause = deadline.check(Failure.CDP_STARTUP)
        if process.exited():
            raise ChromiumError(Failure.BROWSER_EXITED)
        try:
            data, identity = profile.read_metadata()
            raw = data.decode("ascii")
        except FileNotFoundError:
            time.sleep(pause)
            continue
        except (OSError, ValueError, ChromiumError):
            raise ChromiumError(Failure.CDP_STARTUP) from None
        match = re.fullmatch(
            r"([0-9]{1,5})\n(/devtools/browser/[a-zA-Z0-9-]{1,128})\n?", raw
        )
        if match is None or not 1 <= int(match[1]) <= 65535:
            # Chromium creates then writes this file; never accept a partial
            # record, but allow it to complete within the startup deadline.
            time.sleep(pause)
            continue
        # Construct, rather than trust, endpoint host/scheme. No HTTP discovery,
        # redirect, DNS, proxy or inherited proxy environment participates.
        endpoint = f"ws://127.0.0.1:{match[1]}{match[2]}"
        transport = None
        connection = None
        try:
            pause = deadline.check(Failure.CDP_STARTUP, interval=0.25)
            diagnostic[0] = "tcp"
            transport = socket.create_connection(
                ("127.0.0.1", int(match[1])), timeout=pause
            )
            # The library still uses sendall for handshake and automatic
            # control traffic. Bound those writes without disrupting its reader.
            transport.setsockopt(
                socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 0, 50000)
            )
            transport.settimeout(None)  # The library owns receive deadlines.
            diagnostic[0] = "handshake"
            connection = connect(
                endpoint,
                sock=transport,
                proxy=None,
                open_timeout=deadline.check(Failure.CDP_STARTUP, interval=0.25),
                close_timeout=0.1,
                compression=None,
                ping_interval=None,
                max_size=MESSAGE_LIMIT,
                max_queue=8,
                logger=_LOGGER,
                create_connection=_CDPConnection,
            )
            profile.connected_metadata = identity
            return connection
        except TimeoutError:
            # The installed browser can publish metadata and accept TCP
            # before its WebSocket handler responds. Stay inside the same
            # deadline and recheck cancellation and process ownership.
            diagnostic[1] += 1
        except (OSError, WebSocketException):
            raise ChromiumError(Failure.CDP_STARTUP) from None
        finally:
            if transport is not None and connection is None:
                transport.close()
        time.sleep(deadline.check(Failure.CDP_STARTUP))


def _identifier(value) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= 256:
        raise ChromiumError(Failure.CDP_FAILED)
    return value


class PageControl:
    def __init__(self, connection, process: OwnedProcess):
        self.connection = connection
        self.process = process
        self._sequence = 0
        self._session = None
        self._target = None
        self._frame_document = None
        self._abandoned = {}

    def attach(self, deadline: Deadline):
        version, _ = self._call("Browser.getVersion", {}, deadline, Failure.CDP_STARTUP)
        _identifier(version.get("product"))
        while True:
            pages = self._pages(deadline, Failure.CDP_STARTUP)
            if len(pages) == 1 and pages[0].get("url") == BLACK_PAGE:
                break
            if len(pages) > 1:
                raise ChromiumError(Failure.CDP_FAILED)
            time.sleep(deadline.check(Failure.CDP_STARTUP))
        self._target = _identifier(pages[0].get("targetId"))
        result, _ = self._call(
            "Target.attachToTarget",
            {"targetId": self._target, "flatten": True},
            deadline,
            Failure.CDP_STARTUP,
        )
        self._session = _identifier(result.get("sessionId"))
        self._call("Page.enable", {}, deadline, Failure.CDP_STARTUP)
        self._call(
            "Page.setLifecycleEventsEnabled",
            {"enabled": True},
            deadline,
            Failure.CDP_STARTUP,
        )
        # Browser policy, not arbitrary caller CDP: downloads must not become
        # invisible filesystem writes when a requested navigation is an attachment.
        self._call(
            "Browser.setDownloadBehavior",
            {"behavior": "deny"},
            deadline,
            Failure.CDP_STARTUP,
            browser=True,
        )

    def _pages(self, deadline, failure):
        result, _ = self._call("Target.getTargets", {}, deadline, failure, browser=True)
        targets = result.get("targetInfos")
        if (
            not isinstance(targets, list)
            or len(targets) > 64
            or any(not isinstance(target, dict) for target in targets)
        ):
            raise ChromiumError(Failure.CDP_FAILED)
        return [target for target in targets if target.get("type") == "page"]

    def check(self, deadline, failure=Failure.CDP_FAILED):
        pages = self._pages(deadline, failure)
        if len(pages) != 1 or pages[0].get("targetId") != self._target:
            raise ChromiumError(Failure.CDP_FAILED)

    def check_frame(self, url, deadline, failure=Failure.CDP_FAILED):
        self.check(deadline, failure)
        # Target metadata can outlive a crashed renderer. Require a reply
        # from the attached main frame and verify that it is still current.
        current = self._main_frame(deadline, failure)
        identity = current.get("id"), current.get("loaderId")
        if self._frame_url(current) != url or identity != self._frame_document:
            raise ChromiumError(Failure.NAVIGATION_FAILED)

    def video(self, url, expression, deadline, *, user_gesture, authorize=None):
        failure = Failure.VIDEO_TIMEOUT
        status = self.evaluate_frame(
            url, expression, deadline, failure, user_gesture, authorize=authorize
        )
        if not isinstance(status, dict):
            raise ChromiumError(Failure.CDP_FAILED)
        return status

    def evaluate_frame(
        self, url, expression, deadline, failure, user_gesture=False, *, authorize=None
    ):
        self.check_frame(url, deadline, failure)
        # Revalidate after the target and loader round trips, before reveal/play.
        if authorize is not None:
            authorize()
        value = self.evaluate(expression, deadline, failure, user_gesture)
        self.check_frame(url, deadline, failure)
        return value

    def evaluate(self, expression, deadline, failure, user_gesture=False):
        result, _ = self._call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "userGesture": user_gesture,
            },
            deadline,
            failure,
        )
        remote = result.get("result")
        if "exceptionDetails" in result or not isinstance(remote, dict):
            raise ChromiumError(Failure.CDP_FAILED)
        return remote.get("value")

    def _check(self, deadline: Deadline, failure: Failure) -> float:
        if self.process.exited():
            raise ChromiumError(Failure.BROWSER_EXITED)
        return deadline.check(failure)

    def _receive(self, deadline: Deadline, failure: Failure) -> dict:
        while True:
            pause = self._check(deadline, failure)
            try:
                raw = self.connection.recv(timeout=pause)
            except TimeoutError:
                continue
            except (OSError, WebSocketException):
                self._check(deadline, failure)
                raise ChromiumError(Failure.CDP_FAILED) from None
            try:
                if not isinstance(raw, str) or len(raw) > MESSAGE_LIMIT:
                    raise ValueError
                message = json.loads(raw)
                if not isinstance(message, dict):
                    raise ValueError
                if "id" not in message and (
                    not isinstance(message.get("method"), str)
                    or not isinstance(message.get("params", {}), dict)
                ):
                    raise ValueError
            except (ValueError, TypeError, RecursionError):
                raise ChromiumError(Failure.CDP_FAILED) from None
            method = message.get("method")
            if method in (
                "Inspector.targetCrashed",
                "Inspector.detached",
                "Target.detachedFromTarget",
            ):
                raise ChromiumError(Failure.CDP_FAILED)
            reply_id = message.get("id")
            if type(reply_id) is int and reply_id in self._abandoned:
                if message.get("sessionId") != self._abandoned.pop(reply_id):
                    raise ChromiumError(Failure.CDP_FAILED)
                continue
            return message

    def _call(self, method, params, deadline, failure, *, browser=False):
        self._check(deadline, failure)
        self._sequence += 1
        message = {"id": self._sequence, "method": method, "params": params}
        session = None if browser else self._session
        if session is not None:
            message["sessionId"] = session
        expression = params.get("expression")

        def admitted():
            return json.dumps(
                message | dict(params=params | dict(expression=expression()))
            )

        wire = admitted if callable(expression) else json.dumps(message)
        try:
            self.connection.send_command(wire, deadline, failure)
        except (OSError, WebSocketException):
            self._check(deadline, failure)
            raise ChromiumError(Failure.CDP_FAILED) from None
        events = []
        while True:
            try:
                reply = self._receive(deadline, failure)
            except ChromiumError as error:
                # Only a read-only video poll can keep this connection after
                # interruption. Match and discard only that call's late reply.
                if failure == Failure.VIDEO_TIMEOUT and error.reason in (
                    Failure.CANCELLED,
                    Failure.VIDEO_TIMEOUT,
                ):
                    if len(self._abandoned) >= 32:
                        raise ChromiumError(Failure.CDP_FAILED) from None
                    self._abandoned[self._sequence] = session
                raise
            if "id" in reply:
                if (
                    type(reply["id"]) is not int
                    or reply["id"] != self._sequence
                    or reply.get("sessionId") != session
                ):
                    raise ChromiumError(Failure.CDP_FAILED)
                if "error" in reply or not isinstance(reply.get("result"), dict):
                    raise ChromiumError(Failure.CDP_FAILED)
                return reply["result"], events
            if reply.get("sessionId") == self._session:
                if len(events) >= 128:
                    raise ChromiumError(Failure.CDP_FAILED)
                events.append(reply)

    def navigate(self, url: str, deadline: Deadline, *, milestone="load") -> str:
        self._frame_document = None
        failure = Failure.NAVIGATION_TIMEOUT
        result, events = self._call("Page.navigate", {"url": url}, deadline, failure)
        if result.get("errorText") or result.get("isDownload"):
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        frame = _identifier(result.get("frameId"))
        loader = result.get("loaderId")
        if loader is not None:
            _identifier(loader)
        while True:
            self._check(deadline, failure)
            event = events.pop(0) if events else self._receive(deadline, failure)
            if "id" in event:
                raise ChromiumError(Failure.CDP_FAILED)
            if event.get("sessionId") != self._session:
                continue
            params = event.get("params", {})
            if self._loaded(event.get("method"), params, frame, loader, url, milestone):
                break
        # Verify that load belongs to the still-active main document; browser
        # error pages and a later competing navigation aren't successful content.
        current = self._main_frame(deadline, failure)
        if current.get("id") != frame:
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        if loader is not None and current.get("loaderId") != loader:
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        final_url = self._frame_url(current)
        if (loader is None and final_url != url) or (
            url == BLACK_PAGE and final_url != BLACK_PAGE
        ):
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        self.check(deadline, failure)
        if milestone == "DOMContentLoaded":
            # A reload of the same URL is not the document the helper decoded.
            if loader is None:
                raise ChromiumError(Failure.NAVIGATION_FAILED)
            self._frame_document = frame, loader
        return final_url

    def _main_frame(self, deadline, failure):
        result, _ = self._call("Page.getFrameTree", {}, deadline, failure)
        tree = result.get("frameTree")
        frame = tree.get("frame") if isinstance(tree, dict) else None
        if not isinstance(frame, dict) or frame.get("unreachableUrl"):
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        return frame

    @staticmethod
    def _frame_url(frame):
        url = frame.get("url")
        fragment = frame.get("urlFragment", "")
        if not isinstance(url, str) or not isinstance(fragment, str):
            raise ChromiumError(Failure.CDP_FAILED)
        return url + fragment

    @staticmethod
    def _loaded(method, params, frame, loader, url, milestone):
        if method in ("Page.javascriptDialogOpening", "Page.interstitialShown"):
            raise ChromiumError(Failure.NAVIGATION_FAILED)
        if method == "Page.lifecycleEvent":
            return (
                loader is not None
                and params.get("name") == milestone
                and params.get("frameId") == frame
                and params.get("loaderId") == loader
            )
        if method == "Page.navigatedWithinDocument":
            return (
                loader is None
                and params.get("frameId") == frame
                and params.get("url") == url
            )
        return False

    def close(self):
        try:
            self.connection.disconnect()
        except (OSError, WebSocketException):
            raise ChromiumError(Failure.CLEANUP_FAILED) from None
