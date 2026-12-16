"""Single Curve release identity, shared by desktop and packaging (no GUI imports)."""
import sys
from pathlib import Path

VERSION = "2.5.0"
STORE_VERSION = VERSION
STORE_BUILD_MARKER = "curve-store-build"
IS_STORE_BUILD = (sys.platform == "win32" and hasattr(sys, "_MEIPASS")
                  and (Path(sys._MEIPASS) / STORE_BUILD_MARKER).is_file())
BUILD = None


def version_label(*, store=False):
    version = STORE_VERSION if store else VERSION
    return version if BUILD is None else f"{version} build{BUILD}"


def bundle_version():
    return VERSION if BUILD is None else str(BUILD)


def windows_version(*, store=False):
    version = STORE_VERSION if store else VERSION
    parts = tuple(int(v) for v in version.split('.'))
    if len(parts) not in (2, 3):
        raise ValueError("Curve VERSION must have two or three numeric components")
    major, minor, *patch = parts
    return major, minor, patch[0] if patch else 0, BUILD or 0
