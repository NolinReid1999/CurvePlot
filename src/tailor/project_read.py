"""Prepare .cur data off the GUI thread, including large JSON parsing."""

import pickle
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from PySide6 import QtCore

LARGE_PROJECT = 16 * 1024 * 1024


def prepare(path):
    from tailor.project_files import prepare_sheet_frame, read_project_model

    model, baseline = read_project_model(path)
    frames = {}
    for sheet in model.sheets:
        frames[sheet.id] = prepare_sheet_frame(sheet)
        sheet.data = {}
    return model, frames, baseline


def worker_main(path, folder):
    folder = Path(folder)
    try:
        prepared = prepare(Path(path))
        # Only the helper's private output is read here. Project files
        # themselves always go through the JSON loader.
        with (folder / "prepared").open("xb") as stream:
            pickle.dump(prepared, stream, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as error:
        (folder / "error").write_text(str(error) or type(error).__name__, encoding="utf-8")
        return 1
    return 0


class ProjectReader(QtCore.QThread):
    def __init__(self, owner, path, parent):
        super().__init__(parent)
        self.owner = owner
        self.path = path
        self.prepared = self.error = None

    def run(self):
        try:
            if self.path.stat().st_size >= LARGE_PROJECT:
                self.prepared = self.read_in_process()
            elif not self.isInterruptionRequested():
                self.prepared = prepare(self.path)
        except Exception as error:
            self.error = str(error) or type(error).__name__

    def read_in_process(self):
        # CPython's JSON decoder can hold the GIL for large arrays.
        command = ([sys.executable, "--prepare-curve-project"] if getattr(sys, "frozen", False)
                   else [sys.executable, "-m", "tailor.project_read"])
        with TemporaryDirectory(prefix="curve-project-read-") as folder:
            worker = subprocess.Popen([*command, str(self.path), folder],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            try:
                while worker.poll() is None and not self.isInterruptionRequested():
                    sleep(.03)
                if self.isInterruptionRequested():
                    return None
                if worker.returncode:
                    error = Path(folder) / "error"
                    raise ValueError(error.read_text(encoding="utf-8") if error.is_file()
                                     else "工程读取进程未完成。")
                with (Path(folder) / "prepared").open("rb") as stream:
                    return pickle.load(stream)
            finally:
                if worker.poll() is None:
                    worker.terminate()
                worker.wait()


if __name__ == "__main__":
    raise SystemExit(worker_main(*sys.argv[1:]))
