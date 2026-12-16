"""Windows package identity, distribution features and update channels."""

import sys
from functools import lru_cache
from pathlib import Path


MCP_ALIAS = "curveplot-mcp.exe"


@lru_cache(maxsize=1)
def package_family():
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    query = ctypes.windll.kernel32.GetCurrentPackageFamilyName
    query.argtypes = (ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR)
    query.restype = wintypes.LONG
    size = wintypes.UINT()
    if query(ctypes.byref(size), None) != 122:  # ERROR_INSUFFICIENT_BUFFER
        return None
    name = ctypes.create_unicode_buffer(size.value)
    return name.value if query(ctypes.byref(size), name) == 0 else None


def has_ai_access():
    return not package_family() or Path(sys.executable).with_name(MCP_ALIAS).is_file()


def store_updater():
    from PySide6.QtWidgets import QApplication
    from tailor.version import IS_STORE_BUILD

    app = QApplication.instance()
    updater = getattr(app, "_curve_store_updater", None)
    if updater is None and IS_STORE_BUILD:
        from tailor.store_update import StoreUpdater

        updater = app._curve_store_updater = StoreUpdater(app)
    return updater


def application_updater():
    from PySide6.QtWidgets import QApplication
    from tailor.version import IS_STORE_BUILD

    app = QApplication.instance()
    if app is None:
        return None
    if IS_STORE_BUILD or (not getattr(sys, "frozen", False) and getattr(app, "_curve_store_updater", None) is not None):
        return store_updater()
    if sys.platform == "win32":
        from tailor.update_check import for_application

        return for_application()
    return None
