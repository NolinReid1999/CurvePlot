"""Microsoft Store updates for the packaged Windows desktop application."""

import math
import time
from dataclasses import dataclass

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid

from tailor.dialogs import CurveDialog, message_dialog


CHECK_INTERVAL = 24 * 60 * 60
REMIND_INTERVAL = 7 * CHECK_INTERVAL
NO_CATALOG = "微软商店暂未向此安装提供更新信息。请从商店或测试分发安装后再试。"


class StoreUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class StoreOffer:
    current: str
    latest: str | None
    key: str
    packages: tuple
    page: str
    notes: str | None = None


def version_tuple(version):
    return version.major, version.minor, version.build, version.revision


def display_version(version):
    return ".".join(map(str, version))


def error_message(error=None, *, code=None):
    if code is None:
        code = getattr(error, "winerror", None)
    reasons = {
        0x803F6107: NO_CATALOG,
        0x80070578: "微软商店无法关联到当前窗口。请从 Curve 的主窗口重试。",
        0x80072EE2: "连接微软商店超时。请稍后重试。",
        0x80072EE7: "无法找到微软商店服务。请检查网络连接。",
        0x80072EFD: "无法连接微软商店。请检查网络连接。",
        0x80070422: "微软商店所需的 Windows 服务已禁用。",
    }
    if isinstance(error, StoreUnavailable):
        return str(error)
    if isinstance(code, int):
        code &= 0xFFFFFFFF
        return reasons.get(code, f"微软商店返回错误 0x{code:08X}。请打开 Microsoft Store 后重试。")
    return str(error) if error else "微软商店未返回结果，请稍后重试。"


class StoreBackend:
    """A StoreContext owned by the Qt GUI thread for the lifetime of a request."""

    def __init__(self):
        self.context = None
        self.apartment = False

    def check(self, hwnd):
        from winrt import runtime
        from winrt.runtime.interop import initialize_with_window
        from winrt.windows.applicationmodel import Package, PackageSignatureKind
        # Load the projections for the async operations and vector views.
        import winrt.windows.foundation
        import winrt.windows.foundation.collections
        from winrt.windows.services.store import StoreContext
        from tailor.windows_package import package_family

        if not package_family():
            raise StoreUnavailable(NO_CATALOG)
        if not self.apartment:
            runtime.init_apartment(runtime.ApartmentType.SINGLE_THREADED)
            self.apartment = True
        package = Package.current
        if package.signature_kind != PackageSignatureKind.STORE:
            raise StoreUnavailable(NO_CATALOG)
        current_id = package.id
        current = version_tuple(current_id.version)
        self.context = StoreContext.get_default()
        initialize_with_window(self.context, hwnd)
        result = yield self.context.get_app_and_optional_store_package_updates_async()
        updates = tuple(result)
        if not updates:
            catalog = yield self.context.get_store_product_for_current_app_async()
            if code := catalog.extended_error.value:
                raise StoreUnavailable(error_message(code=code))
            if catalog.product is None:
                raise StoreUnavailable(NO_CATALOG)
            return None

        identities = [update.package.id for update in updates]
        candidate = max((version_tuple(item.version) for item in identities
                         if item.name == current_id.name), default=current)
        return StoreOffer(
            current=display_version(current),
            latest=display_version(candidate) if candidate > current else None,
            key="|".join(sorted(item.full_name for item in identities)),
            packages=updates,
            page=f"ms-windows-store://pdp/?PFN={current_id.family_name}",
        )

    def install(self, offer):
        from winrt.windows.services.store import StorePackageUpdateState

        result = yield self.context.request_download_and_install_store_package_updates_async(offer.packages)
        state = result.overall_state
        if state == StorePackageUpdateState.COMPLETED:
            return "微软商店已完成更新。重新打开 Curve 后可查看版本。"
        if state == StorePackageUpdateState.CANCELED:
            return "已取消微软商店更新。"
        raise StoreUnavailable({
            StorePackageUpdateState.ERROR_LOW_BATTERY: "电量不足，微软商店未安装更新。",
            StorePackageUpdateState.ERROR_WI_FI_RECOMMENDED: "微软商店建议连接 Wi‑Fi 后重试。",
            StorePackageUpdateState.ERROR_WI_FI_REQUIRED: "微软商店需要 Wi‑Fi 才能安装此更新。",
        }.get(state, f"微软商店未完成更新（{state.name}）。请在 Microsoft Store 中查看。"))

    def close(self):
        self.context = None
        if self.apartment:
            from winrt.runtime import uninit_apartment

            uninit_apartment()
            self.apartment = False


class StoreUpdater(QtCore.QObject):
    status_changed = QtCore.Signal(str)
    busy_changed = QtCore.Signal(bool)
    completed = QtCore.Signal(str)

    def __init__(self, parent, *, backend=None, settings=None, clock=time.time):
        super().__init__(parent)
        self.backend = backend if backend is not None else StoreBackend()
        self.settings = settings if settings is not None else QtCore.QSettings("PhysicsPlot", "StoreUpdates")
        self.clock = clock
        self.operation = None
        self.request = None
        self.phase = None
        self.manual = False
        self.owner = None
        self.offer_dialog = None
        self.message = None
        self.timer = QtCore.QTimer(self, interval=75)
        self.timer.timeout.connect(self.poll)
        parent.aboutToQuit.connect(self.close)

    def bind_button(self, button):
        button.clicked.connect(lambda: self.check(manual=True, owner=button.window()))
        self.busy_changed.connect(button.setDisabled)
        self.status_changed.connect(button.setToolTip)
        self.status_changed.connect(button.setAccessibleName)
        if isinstance(button, QtWidgets.QPushButton):
            self.status_changed.connect(button.setText)
        if self.phase:
            button.setDisabled(True)
            button.setToolTip(self.label)
            button.setAccessibleName(self.label)
            if isinstance(button, QtWidgets.QPushButton):
                button.setText(self.label)

    def number_setting(self, key):
        try:
            value = float(self.settings.value(key, 0))
            return value if math.isfinite(value) else 0
        except (ValueError, TypeError, OverflowError):
            return 0

    def check(self, manual=False, owner=None):
        if self.phase:
            if self.phase == "check":
                self.manual |= manual
            return False
        if self.offer_dialog is not None and isValid(self.offer_dialog):
            if manual:
                self.offer_dialog.raise_()
                self.offer_dialog.activateWindow()
            return False
        now = self.clock()
        last = self.number_setting("last_attempt")
        if not manual and last and 0 <= now - last < CHECK_INTERVAL:
            return False
        self.owner = owner or QtWidgets.QApplication.activeWindow()
        if self.owner is None or not isValid(self.owner):
            return False
        self.manual = manual
        self.settings.setValue("last_attempt", now)
        self.settings.sync()
        self.start("check", "检查更新中…", self.backend.check(int(self.owner.winId())), timeout=10000)
        return True

    def start(self, phase, label, request, *, timeout=None):
        self.phase = phase
        self.label = label
        self.request = request
        self.deadline = QtCore.QDeadlineTimer(timeout) if timeout is not None else None
        self.status_changed.emit(label)
        self.busy_changed.emit(True)
        self.advance()
        if self.operation is not None:
            self.timer.start()

    def advance(self, value=None):
        try:
            self.operation = self.request.send(value)
        except StopIteration as done:
            phase = self.reset()
            if phase == "install":
                self.show_message(done.value)
                self.completed.emit("install-result")
            else:
                self.show_result(done.value)
        except (OSError, RuntimeError, ImportError, ValueError) as error:
            self.fail(error_message(error))

    def poll(self):
        operation = self.operation
        if operation is None:
            return
        try:
            if int(operation.status) == 0:  # Windows.Foundation.AsyncStatus.Started
                if self.deadline is not None and self.deadline.hasExpired():
                    self.cancel_operation()
                    self.fail("等待微软商店响应超时，请稍后重试。")
                return
            result = operation.get_results()
        except (OSError, RuntimeError, ValueError) as error:
            self.fail(error_message(error))
            return
        self.advance(result)

    def reset(self):
        phase, self.phase = self.phase, None
        self.operation = self.request = None
        self.timer.stop()
        self.label = "检查更新"
        self.status_changed.emit(self.label)
        self.busy_changed.emit(False)
        return phase

    def cancel_operation(self):
        if self.operation is not None:
            try:
                self.operation.cancel()
            except (OSError, RuntimeError):
                pass

    def close(self):
        if self.phase == "check":
            self.cancel_operation()
        self.reset()
        self.backend.close()

    def fail(self, text):
        phase = self.reset()
        if self.manual or phase == "install":
            self.show_message(text)
        self.completed.emit("error")

    def show_result(self, offer):
        if offer is None:
            if self.manual:
                self.show_message("当前已是最新版本。")
            self.completed.emit("current")
            return
        if (not self.manual and self.settings.value("postponed_update") == offer.key
                and self.clock() < self.number_setting("remind_after")):
            self.completed.emit("postponed")
            return
        dlg = CurveDialog(self.dialog_owner(), "发现商店更新", caption="软件更新", minimum_width=480)
        dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        form = QtWidgets.QFormLayout()
        form.addRow("当前版本", QtWidgets.QLabel(offer.current))
        form.addRow("最新版本", QtWidgets.QLabel(offer.latest or "微软商店未提供版本号"))
        dlg.body.addLayout(form)
        dlg.add_text("更新说明")
        notes = QtWidgets.QPlainTextEdit(offer.notes or "可在微软商店的商品页面查看更新说明。")
        notes.setReadOnly(True)
        notes.setMinimumHeight(90)
        dlg.body.addWidget(notes)
        dlg.add_text("更新由微软商店安装，应用可能重新启动。请先保存工程。")
        dlg.add_action("打开微软商店", lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(offer.page)))
        dlg.add_action("稍后提醒", dlg.reject, default=True)
        def install():
            dlg.accept()
            self.start("install", "等待微软商店更新…", self.backend.install(offer))
        dlg.add_action("立即更新", install, primary=True)
        dlg.rejected.connect(lambda: self.postpone(offer))
        dlg.finished.connect(self.clear_offer)
        self.offer_dialog = dlg
        dlg.show()
        self.completed.emit("available")

    def postpone(self, offer):
        self.settings.setValue("postponed_update", offer.key)
        self.settings.setValue("remind_after", self.clock() + REMIND_INTERVAL)
        self.settings.sync()

    def clear_offer(self):
        self.offer_dialog = None

    def dialog_owner(self):
        return self.owner if self.owner is not None and isValid(self.owner) else QtWidgets.QApplication.activeWindow()

    def show_message(self, text):
        if self.message is not None and isValid(self.message):
            self.message.close()
        dlg = message_dialog(self.dialog_owner(), "检查更新", text, caption="微软商店")
        dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dlg.add_action("确定", dlg.accept, primary=True, default=True)
        self.message = dlg
        dlg.open()
