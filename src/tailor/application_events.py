"""Route application-wide policies once, before invoking relevant handlers.

Windows sends large numbers of construction/layout events. Separate global
filters made each event cross the Qt/Python boundary for every policy and
project. Retain the policies and Qt's last-installed-first order, with one
typed dispatch and weak ownership of project controllers.
"""
import weakref

import shiboken6
from PySide6 import QtCore, QtWidgets
from tailor.crash_diagnostics import valid_event


class ApplicationEvents(QtCore.QObject):
    def __init__(self, app):
        super().__init__(app)
        self.handlers = {}

    def register(self, handler, kinds):
        for kind in kinds:
            refs = self.handlers.setdefault(kind, [])
            if not any(ref() is handler for ref in refs):
                refs.append(weakref.ref(handler))

    def unregister(self, handler, kinds):
        for kind in kinds:
            refs = self.handlers.get(kind, [])
            self.handlers[kind] = [ref for ref in refs if ref() is not None and ref() is not handler]

    def eventFilter(self, obj, event):
        if not valid_event(event, 'ApplicationEvents'):
            return True
        kind = event.type()
        refs = self.handlers.get(kind)
        if not refs:
            return False
        stale = False
        for ref in reversed(tuple(refs)):
            handler = ref()
            if handler is None or not shiboken6.isValid(handler):
                stale = True
                continue
            if handler.eventFilter(obj, event, kind):
                return True
        if stale:
            self.handlers[kind] = [r for r in refs if r() is not None and shiboken6.isValid(r())]
        return False


def install(handler, kinds):
    app = QtWidgets.QApplication.instance()
    router = getattr(app, '_curve_application_events', None)
    if router is None:
        router = app._curve_application_events = ApplicationEvents(app)
        app.installEventFilter(router)
    router.register(handler, kinds)


def uninstall(handler, kinds):
    router = getattr(QtWidgets.QApplication.instance(), '_curve_application_events', None)
    if router is not None:
        router.unregister(handler, kinds)
