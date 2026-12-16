"""Debounced, bounded model previews with no project writes."""

import threading

import numpy as np
from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

from tailor.fit_initial import preview_pool, source_snapshot

PREVIEW_POINTS = 12_000


class Finished(QtCore.QObject):
    result = QtCore.Signal(object)


class PreviewJob(QtCore.QRunnable):
    def __init__(self, model, token, generation, spline):
        super().__init__()
        self.model, self.token, self.generation, self.spline = model, token, generation, spline
        self.stop = threading.Event()
        self.done = Finished()
        self.fit, self.error = None, ""

    def run(self):
        try:
            if self.stop.is_set():
                return
            if self.spline:
                from tailor.smoothing_fit import fit_spline
                fit = fit_spline(self.model, preview=True)
            else:
                snapshot = self.model.fit_snapshot()
                count = len(snapshot._fit_input[0])
                if count > PREVIEW_POINTS:
                    sample = np.linspace(0, count - 1, PREVIEW_POINTS, dtype=int)
                    snapshot._fit_input = tuple(values[sample] for values in snapshot._fit_input)
                    if hasattr(snapshot, "_fit_weight_input"):
                        snapshot._fit_weight_input = snapshot._fit_weight_input[sample]
                snapshot.perform_fit(iter_cb=lambda *args, **kwargs: self.stop.is_set())
                fit = snapshot.best_fit
            if not self.stop.is_set():
                self.fit = fit
                self.fit.iter_cb = None
        except Exception as error:
            if not self.stop.is_set():
                self.error = str(error)
        finally:
            if isValid(self.done):
                self.done.result.emit(self)


class LiveFit(QtCore.QObject):
    def __init__(self, control):
        super().__init__(control)
        self.control, self.plot = control, control.plot
        self.job = self.ready_token = self.pending_token = self.spline_preview = None
        self.generation = 0
        self.pending = False
        self.timer = QtCore.QTimer(self, interval=110, singleShot=True)
        self.timer.timeout.connect(self.start)
        self._cancelled = [None]

        def cancel(*args, state=self._cancelled):
            if state[0] is not None:
                state[0].set()

        self.destroyed.connect(cancel)
        QtWidgets.QApplication.instance().aboutToQuit.connect(cancel)

    def signature(self):
        return self.control.initial.signature()

    def clear(self):
        self.generation += 1
        self.pending = False
        self.timer.stop()
        if self.job is not None:
            self.job.stop.set()
        self.plot._variant_fit_result = None
        self.ready_token = self.pending_token = self.spline_preview = None

    def invalidate_if_changed(self):
        if self.ready_token is not None and self.ready_token != self.signature():
            self.clear()

    def request(self):
        self.clear()
        self.pending = True
        self.pending_token = self.signature()
        self.timer.start()

    def spline_result(self):
        token = self.signature()
        if self.ready_token == token:
            return self.spline_preview
        if self.pending_token != token:
            self.request()
        return None

    def start(self):
        if self.job is not None or not self.pending:
            return
        self.pending = False
        if (getattr(self.plot, "_graph_disposed", False) or self.plot._fit_job is not None or
                not self.plot.model.is_model_valid() or self.pending_token != self.signature()):
            self.pending_token = None
            return
        try:
            spline = (self.plot.model.fit_preset_key or "").startswith("smoothing_spline_")
            job = PreviewJob(source_snapshot(self.plot.model, include_weights=True),
                             self.pending_token, self.generation, spline)
        except (ValueError, TypeError, KeyError):
            self.pending_token = None
            return
        self.job = job
        self._cancelled[0] = job.stop
        job.done.result.connect(self.finish, QtCore.Qt.QueuedConnection)
        preview_pool().start(job)

    @QtCore.Slot(object)
    def finish(self, job):
        self.job = None
        self._cancelled[0] = None
        plot = self.plot
        if getattr(plot, "_graph_disposed", False):
            return
        if job.generation == self.generation and not job.stop.is_set():
            if job.token == self.signature() and plot._fit_job is None:
                self.ready_token = job.token
                if job.fit is not None:
                    if job.spline:
                        self.spline_preview = job.fit
                        plot.plot_initial_model()
                    else:
                        plot._variant_fit_result = job.fit
                        plot.plot_best_fit()
                        plot.refresh_legend()
                        host = getattr(plot, "_fit_host", None)
                        if host is not None and not getattr(host, "_graph_disposed", False):
                            host.update_fit_items()
                elif job.error:
                    plot.main_window.statusBar().showMessage("拟合预览未完成：" + job.error, 4000)
        if self.pending and not self.timer.isActive():
            self.timer.start()
