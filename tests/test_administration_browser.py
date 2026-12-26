"""Opt-in native Wayland exercise. Uses an isolated labwc virtual seat only."""

import os
import shutil
import socket
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import sleep

import pytest
from flask import request as flask_request
from test_canvas_video_browser import composition, wait_for
from test_panel_coordinator import Backend
from waitress.server import create_server

from postcardscene.graphics import WaylandSession
from postcardscene.graphics.cli import setup_directory
from postcardscene.power import Kind, State
from postcardscene.runtime import Lifecycle, RuntimeHost
from postcardscene.runtime.output import DisplayStatus
from postcardscene.runtime.panel_control import PanelControl
from postcardscene.settings import set_display_power_settings
from postcardscene.web.server import production_app


@pytest.fixture
def seat(monkeypatch):
    labwc = os.environ.get("POSTCARDSCENE_TEST_LABWC")
    if not labwc:
        pytest.skip("Set POSTCARDSCENE_TEST_LABWC for the private Wayland seat")
    with TemporaryDirectory() as root:
        path = Path(root)
        session = WaylandSession(path)
        emitter = path / "reveal"
        emitter.write_text(
            "#!/usr/bin/python3\nimport socket\n"
            "with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:\n"
            f"    sender.sendto(b'reveal', '{root}/postcardscene-input.sock')\n"
        )
        emitter.chmod(0o700)
        monkeypatch.setattr("postcardscene.graphics.local_input.EMITTER", emitter)
        directory = setup_directory(session, labwc)
        assert directory == path / "setup"
        env = dict(
            os.environ,
            **session.client_environment(),
            WLR_BACKENDS="headless",
            WLR_RENDERER="pixman",
            WLR_HEADLESS_OUTPUTS="1",
            WLR_LIBINPUT_NO_DEVICES="1",
        )
        with subprocess.Popen([labwc, "-C", str(directory)], env=env) as compositor:
            session.record_compositor(compositor.pid)
            try:
                wait_for(
                    lambda: session.inspect(compositor_pid=compositor.pid).available
                )

                def keys(*args):
                    subprocess.run(["wtype", *args], env=env, check=True, timeout=3)

                yield session, emitter, compositor.pid, keys
            finally:
                compositor.terminate()
                compositor.wait(timeout=4)


@pytest.fixture
def appliance(seat, sources_ui, catalog, monkeypatch, request):
    session, emitter, pid, keys = seat
    path = session.runtime_directory
    command = (shutil.which("google-chrome"),)
    initial = getattr(request, "param", "playing")
    if initial == "idle":
        db, _, _, policy = catalog
    else:
        db, policy, _ = composition(catalog)
    set_display_power_settings(db, "signal", 0, 1800)
    (path / "run").mkdir(mode=0o700)
    signal = Backend(Kind.SIGNAL, State.OFF)
    monkeypatch.setattr(WaylandSession, "managed", lambda: session)
    monkeypatch.setattr("postcardscene.runtime.SignalBackend", lambda *a, **k: signal)
    monkeypatch.setattr(
        "postcardscene.runtime.PanelControl",
        lambda panel, stop: PanelControl(panel, stop, path / "run/panel.sock"),
    )
    monkeypatch.setattr(
        "postcardscene.runtime.output.reconcile_display",
        lambda *a, **k: DisplayStatus(True, "ready", "ready"),
    )
    group = dict(
        command=command,
        overlay_python=os.getenv("POSTCARDSCENE_TEST_GTK_PYTHON", "/usr/bin/python3"),
    )
    for profile in ("trusted_profile", "web_profile"):
        (path / profile).mkdir(mode=0o700)
        group[profile] = path / profile
    monkeypatch.setattr(
        "postcardscene.web.server.VISIT_SOCKET", path / "run/visit.sock"
    )
    monkeypatch.setattr(
        "postcardscene.photo_client.SOCKET_PATH", str(path / "run/photos.sock")
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = dict(
        TRUSTED_HOSTS=["127.0.0.1"],
        DATABASE_PATH=db.path,
        WEB_BIND_PORT=port,
        MEDIA_ALLOWED_ROOTS=[str(catalog[2])],
        PLAYBACK_LAUNCH=group,
        PANEL_POWER_RUNTIME_ENABLED=True,
    )
    host = RuntimeHost(db, policy, config)
    app, options = production_app(config)
    server = create_server(app, **options)
    login_failed = Event()

    @app.after_request
    def observe(response):
        if (
            flask_request.method == "POST"
            and flask_request.path == "/login"
            and response.status_code != 302
        ):
            login_failed.set()
        return response

    local = host.local_setup
    assert local is not None
    web = Thread(target=server.run, daemon=True)
    owner = Thread(target=host.run)
    web.start()
    owner.start()
    try:
        wait_for(
            lambda: host.playback_worker.status.state == initial and local.offer(), 10
        )
        yield host, local, keys, login_failed
    finally:
        host.request_shutdown()
        owner.join(8)
        server.close()
        web.join(2)
        assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED


def confirm(appliance, action):
    host, local, keys, _ = appliance
    controls = host.controls
    wait_for(
        lambda: controls._painted_offer is local.offer() and controls._painted_offer
    )
    keys("-s", "150", "-k", "F12", "-s", "100")
    wait_for(
        lambda: (
            controls._sent
            and controls._sent.keyboard
            and controls._sent.trusted == action
        )
    )
    keys("-s", "100", "-k", "Return", "-s", "100")


def test_helper_replacement_revokes_queued_entry(appliance, monkeypatch):
    host, local, _, _ = appliance
    controls = host.controls
    schedule = host.schedule_worker
    decide = schedule.active_now
    checking, resume = Event(), Event()

    def delayed():
        checking.set()
        assert resume.wait(6)
        return decide()

    monkeypatch.setattr(schedule, "active_now", delayed)
    confirm(appliance, "setup")
    assert checking.wait(2)
    action, offer, scope = local.pending
    helper = controls.overlay._process
    try:
        helper.child.terminate()
        wait_for(lambda: not controls.status.available)
        wait_for(lambda: controls.status.available and controls._painted_offer)
        assert controls.overlay._process is not helper
        assert controls._painted_offer is not offer
        local.confirm(action, offer, scope)
        assert local.pending is None
    finally:
        resume.set()
    wait_for(lambda: host.playback_worker.status.video.position_seconds > 0)
    assert not local.held and not local.visit
    confirm(appliance, "setup")
    wait_for(lambda: local.browser.profile.process and local.visit.live)


def test_first_pointer_press_renews_warning(appliance, seat, monkeypatch):
    from postcardscene.graphics.chromium import Failure

    host, local, _, _ = appliance
    confirm(appliance, "setup")
    wait_for(
        lambda: local.browser.profile.process and not host.controls.covered.is_set()
    )
    page = local.browser._page
    inspect = page.inspect
    position = []

    def locate_username(deadline):
        inspect(deadline)
        if position:
            return
        expression = """(() => {
            const frame = document.querySelector('iframe').contentDocument;
            const field = frame.querySelector('input[name=username]');
            if (!field || frame.hasFocus()) return null;
            const r = field.getBoundingClientRect();
            return [Math.round(r.x + r.width/2), Math.round(r.y + r.height/2)];
        })()"""
        result, _ = page._call(
            "Runtime.evaluate",
            dict(expression=expression, returnByValue=True),
            deadline,
            Failure.CDP_FAILED,
        )
        position.extend(result["result"].get("value") or [])

    monkeypatch.setattr(page, "inspect", locate_username)
    visit = local.visit
    before = visit.deadline
    visit.deadline -= 871
    wait_for(lambda: host.controls._sent.warning and position)
    env = dict(os.environ, **seat[0].client_environment())
    for args in (("move", "-3000", "-3000"), ("move", *map(str, position)), ("click",)):
        subprocess.run(["wlrctl", "pointer", *args], env=env, check=True, timeout=3)
    wait_for(lambda: visit.deadline > before and not host.controls._sent.warning)


def test_native_entry_and_return(appliance):
    host, local, keys, login_failed = appliance
    controls = host.controls
    profile = local.browser.profile

    confirm(appliance, "setup")
    wait_for(lambda: profile.process and not controls.covered.is_set(), 10)
    visit = local.visit
    path = profile.path
    assert path.stat().st_mode & 0o777 == 0o700
    assert host.playback_worker.status.reason == "setup"
    assert not (path / "profile/DevToolsActivePort").exists()
    before = visit.deadline
    keys(*"-s 100 -M ctrl -k t -k n -k o -M shift -k i -m shift -m ctrl -s 100".split())
    sleep(0.4)
    assert visit.live and before == visit.deadline
    keys(
        *"-s 100 -k Tab -k Tab -k Tab -k Tab admin -k Tab wrong -k Return -s 100".split()
    )
    assert login_failed.wait(3)
    wait_for(lambda: visit.deadline > before)
    # Simulate the last 30 seconds. The actual controls own Continue.
    visit.deadline -= 871
    wait_for(lambda: controls._sent.warning)
    confirm(appliance, "return")
    wait_for(lambda: visit.deadline > before and not controls._sent.warning)
    assert visit.live
    confirm(appliance, "return")
    wait_for(lambda: host.playback_worker.status.state == "playing", 10)
    assert not visit.live and not path.exists()


def test_restart_refuses_live_or_unowned_profiles(tmp_path):
    from postcardscene.graphics.chromium import ChromiumError
    from postcardscene.graphics.chromium._visit_profile import VisitProfile

    session = WaylandSession(tmp_path)
    # Stand in for a launched package that outlives the previous controller.
    launcher = tmp_path / "launcher"
    launcher.write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    launcher.chmod(0o700)
    original = VisitProfile(session, (str(launcher),))
    replacement = VisitProfile(session, (str(launcher),))
    original.recover()
    original.launch()
    old = original.path
    try:
        wait_for(lambda: (old / ".group").is_file())
        with pytest.raises(ChromiumError, match="cleanup_failed"):
            replacement.recover()
        assert old.exists() and not original.process.exited()
    finally:
        original.process.stop()
        original.pipe.disconnect()
    replacement.recover()
    assert not old.exists()
    foreign = tmp_path / "foreign"
    foreign.mkdir(mode=0o700)
    old.symlink_to(foreign, target_is_directory=True)
    with pytest.raises(ChromiumError):
        replacement.recover()
    assert old.is_symlink() and foreign.exists()


def test_sleep_during_return_after_unavailable_video(appliance, catalog, monkeypatch):
    from postcardscene.operating_schedule import replace_operating_schedule
    from postcardscene.runtime.presentation import PresentationError

    host, local, _, _ = appliance
    confirm(appliance, "setup")
    wait_for(
        lambda: local.browser.profile.process and not host.controls.covered.is_set()
    )
    schedule = host.schedule_worker
    presenter = host.playback_worker._machine.presenter
    show = presenter.show
    play = presenter._video._play
    source = catalog[2] / "private-original.webm"
    missing = source.rename(source.with_suffix(".missing"))
    failed, committed, played = Event(), Event(), Event()

    def interrupt(*args, **kwargs):
        if not failed.is_set():
            try:
                return show(*args, **kwargs)
            except PresentationError:
                missing.rename(source)
                failed.set()
                raise
        if not committed.is_set():
            replace_operating_schedule(schedule.database, True, ())
            committed.set()
        return show(*args, **kwargs)

    def observe(*args, **kwargs):
        state = play(*args, **kwargs)
        played.set()
        return state

    monkeypatch.setattr(presenter, "show", interrupt)
    monkeypatch.setattr(presenter._video, "_play", observe)
    confirm(appliance, "return")
    assert committed.wait(5)
    assert not schedule.active_now()
    wait_for(lambda: played.is_set() or host.playback_worker.status.reason == "setup")
    assert local.held and not played.is_set()
    schedule._tick(lambda: 15)
    assert host.playback_worker.status.output_suppressed


def test_sleep_before_first_saver_reveal(appliance, monkeypatch):
    from postcardscene.graphics.chromium import ChromiumController
    from postcardscene.operating_schedule import replace_operating_schedule
    from postcardscene.runtime.presentation import Outcome

    host, local, _, _ = appliance
    player = host.playback_worker
    assert player.submit("pause").result(3) == Outcome.OK
    confirm(appliance, "setup")
    wait_for(
        lambda: local.browser.profile.process and not host.controls.covered.is_set()
    )
    player._machine.static.exposure.since -= 1801
    schedule = host.schedule_worker
    update = ChromiumController.update_utility
    committed, revealed = Event(), Event()

    def interrupt(*args, **kwargs):
        replace_operating_schedule(schedule.database, True, ())
        committed.set()
        update(*args, **kwargs)
        revealed.set()

    monkeypatch.setattr(ChromiumController, "update_utility", interrupt)
    confirm(appliance, "return")
    assert committed.wait(5)
    wait_for(lambda: player.status.reason == "setup")
    assert local.held and not revealed.is_set()
    schedule._tick(lambda: 15)
    assert player.status.output_suppressed
