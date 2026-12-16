"""Run the Store update UI with local fixtures. This tool is not packaged."""

import argparse
import sys
import tempfile
import time
from pathlib import Path

from PySide6 import QtCore, QtWidgets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tailor.store_update import NO_CATALOG, StoreOffer, StoreUnavailable, StoreUpdater


class PreviewOperation:
    def __init__(self, result, *, delay):
        self.result = result
        self.ready = time.monotonic() + delay

    @property
    def status(self):
        return int(time.monotonic() >= self.ready)

    def get_results(self):
        return self.result

    def cancel(self):
        pass


class PreviewBackend:
    def __init__(self, scenario, *, delay=0.45):
        self.scenario = scenario
        self.delay = delay

    def check(self, hwnd):
        yield PreviewOperation(None, delay=self.delay)
        if self.scenario == "available":
            return StoreOffer("2.2.5.0", "2.2.6.0", "preview-next", (), "",
                              "模拟更新说明。此预览不会下载或安装任何软件。")
        if self.scenario == "error":
            raise StoreUnavailable("模拟商店连接失败。请检查网络后重试。")
        if self.scenario == "unavailable":
            raise StoreUnavailable(NO_CATALOG)

    def install(self, offer):
        yield PreviewOperation(None, delay=self.delay)
        return "开发预览已结束。没有下载或安装更新。"

    def close(self):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, choices=("available", "current", "error", "unavailable"))
    args = parser.parse_args()
    app = QtWidgets.QApplication(sys.argv[:1])
    with tempfile.TemporaryDirectory(prefix="curve-store-preview-") as folder:
        settings = QtCore.QSettings(str(Path(folder) / "update.ini"), QtCore.QSettings.IniFormat)
        updater = StoreUpdater(app, backend=PreviewBackend(args.state), settings=settings)
        window = QtWidgets.QWidget()
        window.setWindowTitle("Curve · 商店更新开发预览")
        window.resize(420, 130)
        layout = QtWidgets.QVBoxLayout(window)
        layout.addWidget(QtWidgets.QLabel("开发预览。本窗口只显示模拟状态。"))
        button = QtWidgets.QPushButton("检查更新")
        updater.bind_button(button)
        layout.addWidget(button)
        window.show()
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
