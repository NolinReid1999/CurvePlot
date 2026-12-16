"""Reuse Tailor project controllers in independent native windows."""

from pathlib import Path
import sys

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid


class ProjectHost(QtWidgets.QMainWindow):
    def __init__(self, session):
        super().__init__()
        self.session = session
        self.project = None
        self.stack = QtWidgets.QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.menuBar().setNativeMenuBar(sys.platform == 'darwin')
        self.menuBar().hide()
        self._geometry_settings = QtCore.QSettings("PhysicsPlot", "Window")
        self._geometry_timer = QtCore.QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.timeout.connect(self.save_window_geometry)
        self.resize(1100, 750)
        saved = self._geometry_settings.value("geometry")
        if isinstance(saved, QtCore.QByteArray):
            self.restoreGeometry(saved)
            self.setWindowState(self.windowState() & ~QtCore.Qt.WindowMinimized)
        screen = self.screen() or QtWidgets.QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            minimum = QtCore.QSize(1000, 650).boundedTo(available.size())
            if self.width() < minimum.width() or self.height() < minimum.height():
                size = self.size().expandedTo(minimum).boundedTo(available.size())
                rect = QtCore.QRect(QtCore.QPoint(), size)
                rect.moveCenter(available.center())
                self.setGeometry(rect)
        self._shown = False
        QtWidgets.QApplication.instance().aboutToQuit.connect(self.save_window_geometry)

    def save_window_geometry(self):
        self._geometry_timer.stop()
        if not self._shown:
            return
        self._geometry_settings.setValue("geometry", self.saveGeometry())
        self._geometry_settings.sync()

    def cascade_from(self, previous):
        screen = previous.screen()
        if screen is None:
            return
        self.setScreen(screen)
        self.setWindowState(QtCore.Qt.WindowNoState)
        area = screen.availableGeometry().adjusted(8, 8, -8, -8)
        offset = 24
        margins = previous.windowHandle().frameMargins() if previous.windowHandle() else QtCore.QMargins()
        chrome = QtCore.QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        if chrome.isEmpty():
            chrome = QtCore.QSize(12, 38)
        size = self.size().boundedTo(area.size() - chrome - QtCore.QSize(offset, offset))
        self.resize(size)
        top_left = previous.frameGeometry().topLeft()
        x = max(area.left(), top_left.x() + offset)
        y = max(area.top(), top_left.y() + offset)
        if x + size.width() + chrome.width() > area.right() + 1:
            x = area.left()
        if y + size.height() + chrome.height() > area.bottom() + 1:
            y = area.top()
        self.move(x, y)

    def showEvent(self, event):
        super().showEvent(event)
        self._shown = True

    def animate_startup(self):
        """Draw a brief accent on the open window without intercepting input."""
        if not self.isVisible() or self.isMinimized():
            return
        accent = QtWidgets.QWidget(self)
        accent.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        accent.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        accent.setFocusPolicy(QtCore.Qt.NoFocus)
        color = self.palette().highlight().color().name()
        accent.setStyleSheet(f"background:{color};")
        accent.setGeometry(0, 0, 1, 2)
        accent.show()
        accent.raise_()

        animation = QtCore.QVariantAnimation(accent)
        animation.setDuration(180)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        animation.valueChanged.connect(lambda fraction: accent.resize(max(1, int(self.width()*fraction)), 2))
        animation.finished.connect(accent.deleteLater)
        animation.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible():
            self._geometry_timer.start(300)

    def moveEvent(self, event):
        super().moveEvent(event)
        if self.isVisible():
            self._geometry_timer.start(300)

    def hideEvent(self, event):
        self.save_window_geometry()
        super().hideEvent(event)

    def event(self, event):
        if event.type() == QtCore.QEvent.WindowActivate and self.project is not None:
            self.session.set_active(self.project)
        return super().event(event)

    def closeEvent(self, event):
        if self.project is None or self.session.quitting:
            event.accept()
            return
        event.ignore()
        if sys.platform == 'win32':
            if self.project.close() and not self.session.windows:
                self.session.quit_all()
        else:
            self.hide()
            if self.session.active is self.project:
                for project in reversed(self.session.windows):
                    if project.host.isVisible():
                        self.session.set_active(project)
                        break


class ProjectSession(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self.windows = []
        self.serial = 0
        self.quitting = False
        self._quit_timer = QtCore.QTimer(self, singleShot=True, interval=100)
        self._quit_timer.timeout.connect(self.quit_all)
        self.active = None
        self.project_type = None
        self._project_readers = {}

    def next_name(self):
        self.serial += 1
        return f"项目{self.serial}"

    @property
    def host(self):
        project = self.active or (self.windows[-1] if self.windows else None)
        return project.host if project is not None else None

    def register(self, window):
        self.project_type = type(window)
        self.windows.append(window)
        host = window.host
        host.project = window
        window.menuBar().hide()
        host.stack.addWidget(window)
        host.setWindowTitle(window.windowTitle())
        host.setWindowIcon(window.windowIcon())
        window.windowTitleChanged.connect(host.setWindowTitle)
        for action in window.menuBar().actions():
            host.menuBar().addAction(action)
        host.menuBar().hide()
        for menu in window.menuBar().findChildren(QtWidgets.QMenu):
            window.addActions(menu.actions())
        self.refresh()

    def refresh(self):
        for window in self.windows:
            if hasattr(window, "tab_controls"):
                window.tab_controls.refresh_project_name()

    def set_active(self, window):
        if window not in self.windows or self.active is window or getattr(window, "_background_restore_active", False):
            return
        app = QtWidgets.QApplication.instance()
        from tailor.application_events import install, uninstall

        if self.active is not None and isValid(self.active.window_mode):
            uninstall(self.active.window_mode, self.active.window_mode.event_types)
        if isValid(window.window_mode):
            install(window.window_mode, window.window_mode.event_types)
        self.active = app.window = window

    def activate(self, window):
        if window not in self.windows or getattr(window, "_background_restore_active", False):
            return
        self.set_active(window)
        host = window.host
        if not host.isVisible():
            host.show()
        if host.isMinimized():
            host.showNormal()
        host.raise_()
        host.activateWindow()

    def reopen(self):
        if self.windows:
            self.activate(
                self.active if self.active in self.windows else self.windows[-1]
            )
        elif self.project_type is not None:
            self.activate(self.project_type(projects=self))

    def create(self, owner):
        window = type(owner)(projects=self)
        window.host.cascade_from(owner.host)
        self.activate(window)
        return window

    def open(self, owner, filename, *, background=False):
        path = Path(filename).resolve()
        for window in self.windows:
            if (
                window._project_filename
                and Path(window._project_filename).resolve() == path
            ):
                self.activate(window)
                return window
        if background or path in self._project_readers:
            self._start_read(owner, path)
            return None
        return self._open_window(owner, path)

    def _start_read(self, owner, path):
        if path in self._project_readers or self.quitting:
            return
        from tailor.project_read import ProjectReader

        idle = not self._project_readers
        reader = ProjectReader(owner, path, self)
        self._project_readers[path] = reader
        reader.finished.connect(self._project_read_finished)
        notice = getattr(owner, "_notice", None)
        if notice is not None:
            notice.begin(("read-project", path), "正在后台读取工程…")
        if idle:
            reader.start()

    @QtCore.Slot()
    def _project_read_finished(self):
        reader = self.sender()
        if self._finish_read(reader):
            return
        self._complete_read(reader)

    def _complete_read(self, reader):
        self._project_readers.pop(reader.path, None)
        reader.deleteLater()
        if self._project_readers and not self.quitting:
            next(iter(self._project_readers.values())).start()

    def _finish_read(self, reader):
        owner = reader.owner if reader.owner in self.windows else self.active
        if reader.owner in self.windows:
            notice = getattr(reader.owner, "_notice", None)
            if notice is not None:
                notice.finish(("read-project", reader.path))
        if self.quitting or owner not in self.windows or reader.isInterruptionRequested():
            return
        if reader.error:
            from tailor import dialogs

            dialogs.warning(owner, "工程打开失败，原工程已保留", reader.error)
        elif reader.prepared is not None:
            self._restore_background_window(owner, reader)
            return True

    def _restore_background_window(self, owner, reader):
        window = type(owner)(projects=self)
        window._background_restore_active = True
        steps = window.restore_project_steps(reader.path, prepared=reader.prepared)
        timer = QtCore.QTimer(window, interval=0)

        def finish(loaded):
            timer.stop()
            timer.deleteLater()
            window._background_restore_active = False
            try:
                if loaded and not self.quitting:
                    self.activate(window)
                elif not loaded:
                    window.mark_project_dirty(False)
                    window.close()
            finally:
                self._complete_read(reader)

        def restore_next():
            try:
                next(steps)
            except StopIteration as finished:
                finish(finished.value)
            except Exception as error:
                from tailor import dialogs

                finish(False)
                current = self.active
                if not self.quitting and current in self.windows:
                    dialogs.warning(current, "工程打开失败，原工程已保留", str(error))

        timer.timeout.connect(restore_next)
        timer.start()

    def _open_window(self, owner, path):
        # Opening a file never consumes the current project, even if it is an
        # untouched blank. load_project remains the low-level restore operation
        # and only runs on this new controller.
        previous = self.active
        window = type(owner)(projects=self)
        if window.load_project(path):
            self.activate(window)
            return window
        window.mark_project_dirty(False)
        window.close()
        if previous in self.windows:
            self.activate(previous)
        return None

    def closed(self, window):
        if (link := getattr(window, "_field_wave", None)) is not None:
            link.closed()
        was_active = self.active is window
        if was_active:
            app = QtWidgets.QApplication.instance()
            if isValid(window.window_mode):
                from tailor.application_events import uninstall
                uninstall(window.window_mode, window.window_mode.event_types)
            self.active = app.window = None
        if window in self.windows:
            self.windows.remove(window)
            window.host.project = None
            window.host.hide()
            window.host.deleteLater()
        if self.quitting:
            QtCore.QTimer.singleShot(0, self, self.quit_all)
        elif was_active and self.windows:
            self.activate(self.windows[-1])
        self.refresh()

    def quit_all(self):
        app = QtWidgets.QApplication.instance()
        self.windows[:] = [window for window in self.windows if isValid(window)]
        if self.active is not None and not isValid(self.active):
            self.active = None
        if self._project_readers:
            self.quitting = True
            current, *queued = self._project_readers.values()
            current.requestInterruption()
            for reader in queued:
                self._project_readers.pop(reader.path)
                self._finish_read(reader)
                reader.deleteLater()
            self._quit_timer.start()
            return
        if not self.windows:
            self._quit_timer.stop()
            app._allow_quit = True
            app.quit()
            return
        self.quitting = True
        window = self.active if self.active in self.windows else self.windows[-1]
        if window.data_operation_busy():
            if window.csv_import_busy():
                window.cancel_csv_import()
            window.statusBar().showMessage("等待后台任务安全结束后退出。")
            self._quit_timer.start()
            return
        self.activate(window)
        if not window.close() and not getattr(window, "_save_continuation", None):
            self.quitting = False
