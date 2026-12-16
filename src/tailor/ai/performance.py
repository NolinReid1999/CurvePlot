"""Opt-in path override, bounded local timings, and no data in diagnostics."""

import json
import os
import sys
from contextvars import ContextVar
from functools import wraps
from logging import INFO, Formatter, Logger
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic, time

STARTED = monotonic()
TIMINGS = ContextVar("curve_mcp_timings", default=None)
LOG = Logger("curve.mcp.performance")
LOG.propagate = False


def start_logging():
    try:
        from tailor.crash_diagnostics import log_folder

        default = log_folder() if sys.platform == "darwin" else Path(
            os.environ.get("LOCALAPPDATA") or Path.home() / ".local/state"
        ) / "Curve"
        path = Path(os.environ.get("CURVE_MCP_LOG", default / "mcp-performance.jsonl"))
        path.parent.mkdir(parents=True, exist_ok=True)
        # Each process writes one short JSON line per operation. Rotation is
        # bounded and logging failures must not block a document operation.
        handler = RotatingFileHandler(path, maxBytes=512_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(Formatter("%(message)s"))
        LOG.addHandler(handler)
    except OSError:
        return
    record("startup", {"startup_ms": (monotonic() - STARTED) * 1000})


def record(tool, metrics, outcome="ok"):
    if LOG.handlers:
        LOG.log(INFO, json.dumps({
            "pid": os.getpid(), "unix_time": time(), "tool": tool,
            "outcome": outcome, **{key: round(value, 3) for key, value in metrics.items()},
        }, separators=(",", ":")))


def timings():
    current = TIMINGS.get()
    return {} if current is None else current


def elapsed(name, start):
    values = timings()
    values[name] = values.get(name, 0) + (monotonic() - start) * 1000


def measured(function):
    @wraps(function)
    async def call(*args, **kwargs):
        values = dict.fromkeys(("load_ms", "modify_ms", "save_ms", "verify_ms"), 0.0)
        token = TIMINGS.set(values)
        start = monotonic()
        outcome = "interrupted"
        try:
            result = await function(*args, **kwargs)
            payload = result if isinstance(result, dict) else (getattr(result, "structuredContent", None) or {})
            outcome = "ok" if payload.get("ok") else (payload.get("error") or {}).get("code", "error")
            return result
        finally:
            elapsed("total_ms", start)
            record(function.__name__, values, outcome)
            TIMINGS.reset(token)
    return call
