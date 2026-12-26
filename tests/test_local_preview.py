"""Visit cancellation while stock Waitress is blocked writing a recording."""

import socket
from http.client import HTTPConnection
from threading import Event, Thread

import pytest
from test_local_visit import LOCAL, PREFIX, PROOF
from test_local_visit import local as local
from test_photo_setup import listener as listener
from test_presentations import field
from test_runtime_schedule import wait_for
from waitress.server import create_server

from postcardscene.accounts import set_password
from postcardscene.web.server import serving_options


def select(client, root, prefix):
    path = prefix + "/presentations"
    token = field(client.get(path), "csrf_token")
    page = client.post(
        path, data=dict(action="create", csrf_token=token), follow_redirects=True
    )
    data = dict(
        csrf_token=token,
        draft=page.request.path.split("/")[-1],
        kind="local_directory",
        path=str(root),
        name="clip.mp4",
    )
    result = client.post(prefix + "/setup/video", data=data)
    assert result.status_code == 200
    return result.json["url"]


class BrokenChannel:
    socket = None

    def disconnected(self):
        return False


def test_unsupported_local_delivery(local, listener, catalog):
    _, client, _, visit = local
    listener.visit = visit
    root = catalog[2]
    (root / "clip.mp4").write_bytes(b"test")
    url = select(client, root, PREFIX)
    for callback in (None, lambda: False, BrokenChannel().disconnected, str.lower):
        with client.get(
            url, environ_overrides={"waitress.client_disconnected": callback}
        ) as response:
            assert response.status_code == 503
    wait_for(lambda: not visit._media and not visit._readers)


@pytest.mark.parametrize("reason", ["return", "reset", "shutdown_failure", "reuse"])
def test_stalled_local_response(local, listener, catalog, reason, monkeypatch, capsys):
    app, client, remote, visit = local
    listener.visit = visit
    root = catalog[2]
    with (root / "clip.mp4").open("wb") as file:
        file.truncate(32 << 20)
    url = select(client, root, PREFIX)
    other = select(remote, root, "")
    assert remote.get(url.removeprefix(PREFIX)).status_code == 404
    assert client.get(PREFIX + other).status_code == 404
    options, _ = serving_options(app.config)
    server = create_server(app, **(options | dict(port=0)))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    cookie = "; ".join(
        name + "=" + client.get_cookie(name, path=PREFIX).value
        for name in (PROOF, LOCAL)
    )
    headers = {
        "Host": "localhost:8080",
        "Cookie": cookie,
        "User-Agent": client.environ_base["HTTP_USER_AGENT"],
    }
    channel = HTTPConnection("127.0.0.1", server.effective_port, timeout=5)
    try:
        channel.request("GET", url, headers=headers | {"Range": "bytes=222-233"})
        seek = channel.getresponse()
        assert seek.status == 206 and seek.read() == bytes(12)
        if reason == "reuse":
            connection = channel.sock
            name = "postcardscene_session"
            headers["Cookie"] = name + "=" + remote.get_cookie(name).value
            channel.request("GET", other, headers=headers)
            stream = channel.getresponse()
            assert stream.status == 200 and channel.sock is connection
            visit.retire()
            wait_for(visit.drained)
            assert stream.read() == bytes(32 << 20)
            return
        channel.request("GET", url, headers=headers)
        stalled = channel.getresponse()
        assert stalled.status == 200
        wait_for(
            lambda: any(
                c.total_outbufs_len > options["outbuf_high_watermark"]
                for c in list(server.active_channels.values())
            )
        )
        with remote.get(other, buffered=False) as independent:
            if reason == "shutdown_failure":
                failed = Event()
                (target,) = server.active_channels.values()
                shutdown = socket.socket.shutdown

                def fail(sock, how):
                    if sock is target.socket:
                        failed.set()
                        raise OSError
                    shutdown(sock, how)

                monkeypatch.setattr(socket.socket, "shutdown", fail)
                assert not visit.retire() and failed.wait(2)
                wait_for(lambda: not visit._readers)
                assert target.total_outbufs_len and not visit.drained()
                wait_for(lambda: "interruption failed" in capsys.readouterr().err)
                stalled.close()
                channel.close()
                wait_for(visit.drained)
            elif reason == "return":
                assert not visit.retire()
                wait_for(visit.drained)
                assert next(independent.response) == bytes(65536)
                assert next(independent.response) == bytes(65536)
            else:
                set_password(
                    visit.database, "admin", "replacement test password", initial=False
                )
                assert visit.live and client.head("/local/.session").status_code == 401
            wait_for(lambda: not visit._media and not visit._readers)
            assert not server.active_channels
        stalled.close()
    finally:
        channel.close()
        server.trigger.pull_trigger(server.close)
        server.task_dispatcher.shutdown()
        thread.join(3)
        assert not thread.is_alive()
