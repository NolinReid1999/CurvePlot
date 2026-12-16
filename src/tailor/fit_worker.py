"""Worker for an isolated PlotModel snapshot."""

from PySide6 import QtCore


class FitJob(QtCore.QThread):
    progress = QtCore.Signal(int)

    def __init__(self, snapshot, parent=None, *, replace_id=None):
        super().__init__(parent)
        self.snapshot = snapshot
        self.replace_id = replace_id
        self.result = None
        self.prepared = None
        self.checksum = None
        self.outcome = "pending"
        self.error = ""

    def run(self):
        if self.isInterruptionRequested():
            self.outcome = "cancelled"
            return

        def callback(params, iteration, residual, *args, **kwargs):
            if iteration >= 0 and iteration % 25 == 0:
                self.progress.emit(max(0, iteration))
            return self.isInterruptionRequested()

        try:
            self.snapshot.perform_fit(iter_cb=callback)
            if self.isInterruptionRequested():
                self.outcome = "cancelled"
            else:
                from tailor.fit_results import prepare_fit_output

                self.result = self.snapshot.best_fit
                self.prepared = prepare_fit_output(self.snapshot, self.result)
                self.checksum = self.snapshot._fit_data_checksum
                self.outcome = "success"
        except Exception as e:  # noqa: BLE001 - relay worker failure to GUI
            if self.isInterruptionRequested():
                self.outcome = "cancelled"
            else:
                self.outcome = "failed"
                self.error = str(e)
