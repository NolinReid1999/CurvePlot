"""Frozen Windows bootstrap; application UI and project engine stay shared."""

import atexit
import ctypes
import multiprocessing
import os
import sys
from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("QT_API", "pyside6")


def main():
    from tailor.windows_package import MCP_ALIAS, has_ai_access, package_family

    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["--prepare-curve-project"]:
        from tailor.project_read import worker_main
        return worker_main(*sys.argv[2:])
    if sys.argv[1:2] == ["--curve-worker"]:
        if not has_ai_access():
            return 2
        from tailor.ai.project_worker import main as worker_main
        return worker_main()
    if Path(sys.executable).name.casefold() == MCP_ALIAS:
        if len(sys.argv) == 3 and sys.argv[1] == "--field-wave":
            from tailor.field_exchange import launch
            return launch(sys.argv[2])
        from tailor.ai.mcp_server import main as server_main
        return server_main()
    if not package_family():
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("local.physicsplot.desktop")
    # Inno Setup checks this mutex before replacing files. Multiple app
    # processes remain supported, including Explorer's Open With command.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateMutexW(None, False, "CurvePlot.Windows.Running")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    atexit.register(kernel.CloseHandle, handle)
    if os.environ.get('CURVE_RUNTIME_CHECK'):
        from tailor.windows_runtime_check import run
        return run(os.environ['CURVE_RUNTIME_CHECK'])
    from tailor.crash_diagnostics import install
    from tailor.physicsplot_desktop import main as desktop_main

    install()
    return desktop_main()


if __name__ == "__main__":
    raise SystemExit(main())
