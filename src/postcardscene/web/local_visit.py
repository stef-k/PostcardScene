"""Visit-scoped mount of the shared control application."""

import re
import secrets
import select
import socket
import struct
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from time import monotonic, time

from flask import current_app, has_request_context, request, session
from flask.sessions import SecureCookieSessionInterface
from flask_login import current_user
from werkzeug.exceptions import Forbidden, SecurityError, ServiceUnavailable
from werkzeug.wrappers import Request, Response
from werkzeug.wsgi import ClosingIterator

from postcardscene.accounts import Administrator
from postcardscene.persistence import Database
from postcardscene.photo_client import media_request
from postcardscene.web.local_origin import local_origin

PREFIX = "/local"
PROOF = "postcardscene_visit"
LOCAL = "postcardscene_local"
LEASE = "postcardscene.visit"


class VisitRequest:
    """A fresh connection pins all checks and replies to one runtime admission."""

    def __init__(self, peer, path, proof):
        self.binding = sha256(proof.encode()).digest()
        self.media = None
        self.streaming = False
        self.peer = peer
        peer.settimeout(0.5)
        peer.connect(str(path))
        _, uid, _ = struct.unpack(
            "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if not uid or uid != path.parent.lstat().st_uid:
            raise OSError
        peer.sendall(proof.encode())
        self.deadline = float(peer.recv(32))
        self.poll = select.poll()
        self.poll.register(peer, select.POLLIN)
        self.confirmed = False

    def check(self):
        # No round trip or sleep under BEGIN IMMEDIATE. Even a pending
        # unexpected packet invalidates this admission.
        if (
            self.peer.fileno() < 0
            or self.poll.poll(0)
            or not monotonic() < self.deadline
        ):
            raise Forbidden

    def check_media(self):
        if self.media is None:
            self.check()
            app = current_app
            self.database = app.extensions["postcardscene.database"].media
            self.login = current_user.get_id()
            serializer = app.session_interface.get_signing_serializer(app)
            _, issued = serializer.loads(request.cookies[LOCAL], return_timestamp=True)
            self.expiry = (
                issued.timestamp() + app.permanent_session_lifetime.total_seconds()
            )
            self.media = secrets.token_bytes(16)
            self.report(b"media" + self.media)
        # Runtime keeps the visit connection open across genuine activity.
        # The watchdog and the WSGI thread cannot share a poll instance.
        poll = select.poll()
        poll.register(self.peer, select.POLLIN)
        if poll.poll(0) or time() >= self.expiry:
            raise ConnectionAbortedError
        with self.database.transaction() as db:
            admin = db.get(Administrator, 1)
            if admin is None or admin.session_id != self.login:
                raise ConnectionAbortedError

    def report(self, packet):
        try:
            self.peer.sendall(packet)
            if self.peer.recv(3) != b"ok":
                raise OSError
        except OSError:
            raise ServiceUnavailable from None
        self.confirmed = packet == b"committed"


class VisitDatabase(Database):
    """Apply the same fence to every management writer, including retries."""

    def __init__(self, path, *, timeout=5.0):
        super().__init__(path, timeout=timeout)
        # Opening a WAL snapshot can contend with the last connection closing.
        # Bound the independent cancellation check below the retirement budget.
        self.media = Database(path, timeout=0.1)

    @contextmanager
    def transaction(self, *, write=False, nowait=False):
        visit = request.environ.get(LEASE) if has_request_context() else None
        if not write or visit is None:
            with super().transaction(write=write, nowait=nowait) as db:
                if visit is not None:
                    db.connection().exec_driver_sql("PRAGMA query_only=ON")
                yield db
            return
        show = (
            request.endpoint in ("presentations.review", "rich.show")
            and request.method == "POST"
        )
        visit.check()
        if show:
            visit.report(b"show")
        committing = False
        try:
            with super().transaction(write=True, nowait=nowait) as db:
                admin = db.get(Administrator, 1)
                if admin is None or admin.session_id != session.get("_user_id"):
                    raise Forbidden
                visit.check()
                yield db
                committing = True
        except Exception:
            # After handing off to COMMIT an exception may hide success.
            # EOF tells runtime the outcome is unknown. Never retry.
            if show:
                if committing:
                    visit.peer.close()
                else:
                    visit.report(b"rollback")
            raise
        if show:
            visit.report(b"committed")


class VisitSessions(SecureCookieSessionInterface):
    """Separate signing domain per visit, including the pre-login CSRF session."""

    def get_signing_serializer(self, app):
        serializer = super().get_signing_serializer(app)
        if serializer and has_request_context() and LEASE in request.environ:
            serializer.salt = b"local-visit:" + request.cookies[PROOF].encode()
        return serializer

    def get_cookie_name(self, app):
        if has_request_context() and LEASE in request.environ:
            return LOCAL
        return super().get_cookie_name(app)

    def get_cookie_path(self, app):
        if LEASE in request.environ:
            return PREFIX
        return super().get_cookie_path(app)

    def get_cookie_domain(self, app):
        if LEASE in request.environ:
            return None
        return super().get_cookie_domain(app)


def _proof(req, config, origin):
    cookies = req.cookies
    if (
        not req.environ.get("HTTP_HOST")
        or req.host_url != origin + "/"
        or config["SESSION_COOKIE_NAME"] in cookies
        or config.get("REMEMBER_COOKIE_NAME", "remember_token") in cookies
        or len(cookies.getlist(LOCAL)) > 1
        or len(cookies.getlist(PROOF)) != 1
        or not re.fullmatch("[0-9a-f]{64}", cookies[PROOF])
    ):
        raise Forbidden
    return cookies[PROOF]


def _deny(environ, start_response):
    return Response(
        "Local control unavailable.", 403, headers={"Cache-Control": "no-store"}
    )(environ, start_response)


def mount_local(app, path):
    """Resolve the trusted origin before registering any local behavior."""
    origin = local_origin(app.config)
    dispatch = app.wsgi_app
    app.session_interface = VisitSessions()
    app.extensions["postcardscene.database"] = VisitDatabase(
        app.config["DATABASE_PATH"]
    )

    @app.context_processor
    def visit_context():
        return {"local_setup": LEASE in request.environ}

    @app.before_request
    def login_state():
        # A buffered recording can outlive every media request.
        if (
            LEASE in request.environ
            and request.method == "HEAD"
            and request.path == "/.session"
        ):
            return "", 204 if current_user.is_authenticated else 401

    @app.after_request
    def check_response(response):
        visit = request.environ.get(LEASE)
        if visit and not visit.confirmed:
            try:
                visit.check()
            except Forbidden:
                response.close()
                session.modified = False
                return app.response_class("Local control unavailable.", 403)
        return response

    def local(environ, start_response):
        req = Request(environ)
        if not environ["PATH_INFO"].startswith(PREFIX + "/"):
            if PROOF in req.cookies or LOCAL in req.cookies:
                return _deny(environ, start_response)
            return dispatch(environ, start_response)
        with ExitStack() as resources:
            peer = resources.enter_context(
                socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            )
            try:
                proof = _proof(req, app.config, origin)
                visit = VisitRequest(peer, path, proof)
                visit.check()
            except (OSError, ValueError, Forbidden, SecurityError):
                return _deny(environ, start_response)
            environ[LEASE] = visit
            environ["SCRIPT_NAME"] = PREFIX
            environ["PATH_INFO"] = environ["PATH_INFO"][len(PREFIX) :]
            token = media_request.set(visit)
            try:
                result = dispatch(environ, start_response)
            finally:
                media_request.reset(token)
            if visit.streaming:
                return ClosingIterator(result, resources.pop_all().close)
            return result

    app.wsgi_app = local
