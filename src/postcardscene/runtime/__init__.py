"""Transport-independent runtime lifecycle; no web or hardware initialization."""

import logging
from dataclasses import dataclass
from enum import StrEnum

from postcardscene.graphics import WaylandSession
from postcardscene.graphics.mutation import DisplayMutationGuard
from postcardscene.power import CecBackend, DdcBackend, SignalBackend
from postcardscene.runtime.catalog_refresh import CatalogRefreshWorker
from postcardscene.runtime.connections import Connections
from postcardscene.runtime.controls import ControlsCleanupError
from postcardscene.runtime.launch import playback_components
from postcardscene.runtime.local_setup import LocalSetup
from postcardscene.runtime.operating_target import ScheduleOperatingTarget
from postcardscene.runtime.output import OutputMonitor
from postcardscene.runtime.panel import PanelCoordinator
from postcardscene.runtime.panel_control import PanelControl, panel_status
from postcardscene.runtime.photo_listener import PhotoListener
from postcardscene.runtime.playback import RuntimeStop
from postcardscene.runtime.playback_listener import PlaybackListener
from postcardscene.runtime.schedule import ScheduleWorker


class Lifecycle(StrEnum):
    STARTING = "starting"
    RUNNING = "running"
    DEGRADED = "degraded"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


_SUMMARIES = {
    Lifecycle.STARTING: "Runtime is starting.",
    Lifecycle.RUNNING: "Runtime is running.",
    Lifecycle.DEGRADED: "Runtime is running with an optional responsibility impaired.",
    Lifecycle.STOPPING: "Runtime is stopping.",
    Lifecycle.STOPPED: "Runtime has stopped.",
    Lifecycle.ERROR: "Runtime failed and cannot continue.",
}


@dataclass(frozen=True)
class RuntimeStatus:
    state: Lifecycle
    summary: str


class RuntimeHost:
    """One host per process, run once on the owning thread.

    Control callers may read status and request shutdown. Lifecycle changes and
    optional-failure reporting belong to the owning thread. Future components
    observe stop_event (never clear it) and must bound work and cleanup.
    Panel intent is separate from this lifecycle; shutdown never requests power.
    """

    def __init__(self, database=None, policy=None, config=None):
        self.stop_event = RuntimeStop()
        self._shutdown_requested = False
        self._status = RuntimeStatus(Lifecycle.STARTING, _SUMMARIES[Lifecycle.STARTING])
        self._has_run = False
        if (database is None) != (policy is None):
            raise ValueError("Supply both Database and PathPolicy.")
        self.catalog_worker = (
            CatalogRefreshWorker(database, policy, self.stop_event)
            if database is not None
            else None
        )

        self.output_monitor = None
        self.local_setup = None
        mutation_guard = DisplayMutationGuard()
        session = WaylandSession.managed() if config is not None else None
        self.playback_worker, self.controls, self.cache_cleanup = playback_components(
            (config or {}).get("PLAYBACK_LAUNCH", False),
            session,
            database,
            policy,
            self.stop_event,
            audio_output=(config or {}).get("VIDEO_HDMI_OUTPUT"),
        )
        self.panel_coordinator = None
        self.panel_control = None
        self.schedule_worker = None
        if config is not None and config.get("PANEL_POWER_RUNTIME_ENABLED", False):
            if database is None:
                raise ValueError("Panel runtime requires Database.")
            self.panel_coordinator = PanelCoordinator(
                database,
                self.stop_event,
                cec=CecBackend(
                    config.get("CEC_DEVICE"),
                    managed_connector=(
                        config.get("DISPLAY_CONNECTOR")
                        if config.get("CEC_PROVISION_PLAYBACK")
                        else None
                    ),
                ),
                ddc=DdcBackend(config.get("DDC_DISPLAY")),
                signal=SignalBackend(
                    session,
                    connector_override=config.get("DISPLAY_CONNECTOR"),
                    mutation_guard=mutation_guard,
                    stop_event=self.stop_event,
                ),
                wait_for_operating=self.playback_worker is not None,
                controls=self.controls,
            )
            self.panel_control = PanelControl(self.panel_coordinator, self.stop_event)
            if self.playback_worker is not None:
                self.schedule_worker = ScheduleWorker(
                    database,
                    ScheduleOperatingTarget(
                        self.playback_worker,
                        self.panel_coordinator,
                        self.stop_event,
                        initially_suppressed=True,
                    ),
                    self.stop_event,
                )

        self.playback_listener = (
            PlaybackListener(
                self.playback_worker, self.schedule_worker, self.panel_control
            )
            if self.schedule_worker
            else None
        )
        self.photos = (
            PhotoListener(policy, self.stop_event, self.panel_control)
            if config is not None and policy and policy.allowed_roots
            else None
        )
        if config is not None:
            self.output_monitor = OutputMonitor(
                session,
                self.stop_event,
                mutation_guard,
                connector_override=config.get("DISPLAY_CONNECTOR"),
                panel_coordinator=self.panel_coordinator,
                on_sample=(
                    self.playback_worker.request_static_owner_check
                    if self.playback_worker is not None
                    else None
                ),
            )

        self.connections = (
            Connections(
                database,
                self.stop_event,
                self.schedule_worker,
                self.panel_control or self.photos,
                policy=policy,
            )
            if database is not None
            else None
        )
        if self.playback_worker and self.connections:
            self.playback_worker.bind_connections(self.connections)
        if self.schedule_worker and self.photos and "TRUSTED_HOSTS" in config:
            self._configure_setup(session, config)

        if self.schedule_worker and self.local_setup is None:
            # Publication must be guarded even without an administration origin.
            LocalSetup(self, None)

    def _configure_setup(self, session, config):
        from postcardscene.graphics.chromium._managed import LAUNCHER
        from postcardscene.graphics.chromium.administration import AdministrationBrowser

        launch = config["PLAYBACK_LAUNCH"]
        command = (str(LAUNCHER),) if launch == "managed" else launch["command"]
        try:
            browser = AdministrationBrowser(session, command, config)
        except ValueError:
            logging.getLogger(__name__).warning(
                "Local setup unavailable. Check WEB_LOCAL_ORIGIN."
            )
            return

        def available():
            return self.photos.thread.is_alive() and browser.available()

        LocalSetup(self, browser, available=available)

    @property
    def display_status(self):
        return self.output_monitor.status.display if self.output_monitor else None

    @property
    def output_monitor_status(self):
        return self.output_monitor.status if self.output_monitor else None

    @property
    def panel_status(self):
        return panel_status(self.panel_coordinator)

    @property
    def schedule_status(self):
        return self.schedule_worker.status if self.schedule_worker else None

    @property
    def status(self) -> RuntimeStatus:
        return self._status

    def request_shutdown(self) -> None:
        """Idempotently wake the host and request cooperative cleanup."""
        self.stop_event.set()

    def latch_shutdown(self) -> None:
        """Record a signal request without entering host synchronization."""
        self._shutdown_requested = True

    def _shutdown_pending(self):
        if self._shutdown_requested:
            self.request_shutdown()
        return self.stop_event.is_set()

    def mark_degraded(self) -> None:
        """Report optional impairment on the host thread without stopping it."""
        if self.status.state == Lifecycle.RUNNING:
            self._set_state(Lifecycle.DEGRADED)

    def _set_state(self, state: Lifecycle) -> None:
        self._status = RuntimeStatus(state, _SUMMARIES[state])

    def run(self) -> None:
        """Wait for cancellation; fatal failures retain error status and propagate."""
        if self._has_run:
            raise RuntimeError("Runtime host can only run once.")
        self._has_run = True
        started = []
        try:
            try:
                self._start_components(started)
                if not self._shutdown_pending():
                    self._set_state(Lifecycle.RUNNING)
                    logging.getLogger("postcardscene.runtime.lifecycle").info(
                        "Runtime entering normal service operation."
                    )
                    self._wait_for_shutdown()
            except BaseException as error:
                try:
                    self._stop_components(started)
                except BaseException:
                    error.add_note("Runtime component cleanup also failed.")
                raise
            else:
                self._stop_components(started)
            self._set_state(Lifecycle.STOPPED)
        except BaseException:
            self._set_state(Lifecycle.ERROR)
            self.request_shutdown()
            raise

    def _start_components(self, started):
        if self.local_setup:
            self.local_setup.recover()
        # Reserve the local panel endpoint before any hardware work can run.
        for component in (
            self.catalog_worker,
            self.panel_control,
            self.photos,
            self.panel_coordinator,
            self.output_monitor,
            self.playback_worker,
            self.controls,
            self.schedule_worker,
            self.cache_cleanup,
            self.playback_listener,
            self.connections,
        ):
            if self._shutdown_pending():
                break
            if component is None:
                continue
            if component is self.playback_worker and self.schedule_worker is not None:
                component.start(initially_suppressed=True)
            else:
                component.start()
            if component is not self.panel_control:
                started.append(component)

    def _wait_for_shutdown(self):
        while not self._shutdown_pending():
            self.stop_event.wait(0.05)

    def _stop_components(self, started):
        self.request_shutdown()
        self._set_state(Lifecycle.STOPPING)
        logging.getLogger("postcardscene.runtime.lifecycle").info(
            "Runtime shutdown beginning."
        )
        failure = None
        # Controls can signal a fatal failure before teardown begins. A later
        # join (including playback, joined first for silence) must not mask it.
        controls_failed = self.controls in started and self.controls.failure is not None
        # Always attempt remaining cleanup, preserving the first failure.
        cleanup = []
        if self.schedule_worker is not None and self.schedule_worker in started:
            # Shared cancellation closes both command seams before this join.
            cleanup.append(self.schedule_worker.join)
            started.remove(self.schedule_worker)
        if self.playback_worker is not None and self.playback_worker in started:
            # Wake and retire media before waiting on the other owners.
            cleanup.append(self.playback_worker.join)
            started.remove(self.playback_worker)
        if self.panel_control is not None:
            cleanup.append(self.panel_control.stop)
        cleanup.extend(component.join for component in reversed(started))
        for stop in cleanup:
            try:
                stop()
            except BaseException as error:
                is_controls_failure = isinstance(error, ControlsCleanupError)
                if is_controls_failure:
                    logging.getLogger("postcardscene.runtime.lifecycle").error(
                        "%s", error
                    )
                if controls_failed and is_controls_failure and failure is not None:
                    error.add_note("Another runtime component cleanup failed.")
                    failure = error
                elif failure is None:
                    failure = error
                else:
                    failure.add_note("Another runtime component cleanup failed.")
        if failure is not None:
            raise failure
        if self.catalog_worker is not None and self.catalog_worker.failure is not None:
            raise RuntimeError(
                "Catalog worker failed."
            ) from self.catalog_worker.failure
