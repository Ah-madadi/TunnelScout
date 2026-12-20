"""Thread-safe Qt Signal bridge connecting TestRunner / background workers to the UI thread."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Signal

from tunnelscout.core.runner import RunnerEvents


class RunnerSignalBridge(QObject, RunnerEvents):
    """Emits queued Qt signals from worker threads safely onto the GUI thread."""

    logEmitted = Signal(str, str)
    phaseChanged = Signal(int, str, object, object)
    testStarted = Signal(int, int, int, str, str, str, str)
    pingUpdated = Signal(object)
    resultAdded = Signal(object)
    toastRequested = Signal(str, str, int)
    jobFinished = Signal(object, object, int, int)
    connectFinished = Signal(object, bool, object)
    disconnectFinished = Signal(bool)
    watchdogEvent = Signal(str, object)

    def on_log(self, msg: str, tag: str = "INFO") -> None:
        self.logEmitted.emit(msg, tag)

    def on_phase(self, idx: int, state: str, secs: float | None = None, label: str | None = None) -> None:
        self.phaseChanged.emit(idx, state, secs, label)

    def on_begin_test(
        self, idx: int, total: int, executed: int, city: str, node: str, country: str, route: str
    ) -> None:
        self.testStarted.emit(idx, total, executed, city, node, country, route)

    def on_ping(self, result: dict[str, float] | None) -> None:
        self.pingUpdated.emit(result)

    def on_result(self, row: dict[str, Any]) -> None:
        self.resultAdded.emit(row)

    def on_toast(self, msg: str, kind: str = "info", ms: int = 4000) -> None:
        self.toastRequested.emit(msg, kind, ms)

    def on_job_finished(
        self, kept_connection: str | None, kept_route: dict[str, Any] | None, ok: int, fail: int
    ) -> None:
        self.jobFinished.emit(kept_connection, kept_route, ok, fail)

    def on_connect_finished(self, route: dict[str, Any], connected: bool, **kw: Any) -> None:
        self.connectFinished.emit(route, connected, kw)

    def on_disconnect_finished(self, ok: bool) -> None:
        self.disconnectFinished.emit(ok)

    def emit_watchdog(self, kind: str, payload: Any = None) -> None:
        self.watchdogEvent.emit(kind, payload)
