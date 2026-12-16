"""Coalesce initial estimates and keep large-array work off the Qt thread."""

from copy import copy, deepcopy
import json

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

LARGE_FIT_ROWS = 50_000


def preview_pool():
    app = QtWidgets.QApplication.instance()
    if not hasattr(app, "_curve_fit_preview_pool"):
        pool = QtCore.QThreadPool(app)
        pool.setMaxThreadCount(1)
        app._curve_fit_preview_pool = pool
    return app._curve_fit_preview_pool


def source_snapshot(model, *, include_weights=False):
    """Detach just the arrays used by this operation, without parsing them."""
    from tailor.data_model import ROW_NUMBER_COLUMN

    snapshot = copy(model)
    snapshot.fit_options = deepcopy(model.fit_options)
    snapshot.fit_solver = dict(model.fit_solver)
    snapshot._parameters = deepcopy(model._parameters)
    data = snapshot.data_model = copy(model.data_model)
    labels = [model.x_col, model.y_col, model.x_err_col, model.y_err_col]
    if include_weights:
        labels.append(model.fit_options.get("weight_column"))
    keys = list(dict.fromkeys(key for key in labels if key not in (None, ROW_NUMBER_COLUMN)))
    data._data = model.data_model._data[keys].copy(deep=True)
    data._col_names = {key: model.data_model._col_names[key] for key in keys}
    data._excluded = {key: model.data_model._excluded[key].copy() for key in keys
                      if key in model.data_model._excluded}
    return snapshot


class SeedSignals(QtCore.QObject):
    finished = QtCore.Signal(object)


class SeedJob(QtCore.QRunnable):
    def __init__(self, model, request):
        super().__init__()
        self.model = model
        self.request = request
        self.signals = SeedSignals()
        self.seeds = self.error = None

    def run(self):
        from tailor.fit_presets import guess_parameters

        try:
            x, y, *_ = self.model.get_data_in_fit_domain()
            self.seeds = guess_parameters(self.model.fit_preset_key, x, y)
        except Exception as error:
            self.error = str(error)
        if isValid(self.signals):
            self.signals.finished.emit(self)


class InitialEstimate(QtCore.QObject):
    def __init__(self, control):
        super().__init__(control)
        self.control = control
        self.request = self.job = self.edit_state = self.continue_fit = None
        self.timer = QtCore.QTimer(self, interval=90, singleShot=True)
        self.timer.timeout.connect(self.start)

    @property
    def plot(self):
        return self.control.plot

    def signature(self):
        from tailor.fit_results import settings

        return (getattr(self.plot, "_fit_source_revision", 0),
                json.dumps(settings(self.plot.model), sort_keys=True))

    def clear(self):
        self.timer.stop()
        self.request = self.edit_state = self.continue_fit = None
        self.control.guess_button.setText("重新估计初值")

    def queue(self, reset_bounds, *, preview=False):
        self.clear()
        self.request = object(), self.signature(), reset_bounds, preview
        self.control.guess_button.setText("正在估计初值…")
        self.timer.start()

    def remember_model_edit(self, state):
        if self.request is not None and self.request[2]:
            self.edit_state = state
            state["guess_pending"] = True

    def defer_fit(self, callback):
        if self.request is None:
            return False
        if self.request[1] != self.signature():
            self.clear()
            return False
        self.continue_fit = callback
        self.timer.start(0)
        self.plot.main_window.statusBar().showMessage("正在后台估计初值，完成后执行拟合。", 4000)
        return True

    def start(self):
        if self.job is not None or self.request is None:
            return
        if self.request[1] != self.signature():
            self.clear()
            return
        try:
            job = SeedJob(source_snapshot(self.plot.model), self.request)
        except (KeyError, ValueError, TypeError) as error:
            self.clear()
            self.plot.main_window.statusBar().showMessage(f"未能估计初值：{error}", 5000)
            return
        self.job = job
        job.signals.finished.connect(self.finish, QtCore.Qt.QueuedConnection)
        preview_pool().start(job)

    @QtCore.Slot(object)
    def finish(self, job):
        self.job = None
        if getattr(self.plot, "_graph_disposed", False):
            self.clear()
            return
        if job.request is not self.request:
            if self.request is not None:
                self.timer.start()
            return
        valid = job.request[1] == self.signature()
        edit_state, callback = self.edit_state, self.continue_fit
        self.clear()
        if not valid:
            return
        if job.error is not None:
            self.plot.main_window.statusBar().showMessage(f"未能估计初值：{job.error}", 5000)
            return
        self.control.apply_initial(job.seeds, job.request[2])
        if edit_state is not None:
            edit_state.update(parameters=deepcopy(self.plot.model._parameters), guess_pending=False)
        if callback is not None:
            callback()
        elif job.request[3]:
            self.control.live_fit.request()
