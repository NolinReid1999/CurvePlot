"""Local handoff from bundled MCP to Curve, with no GUI dependencies."""

import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4


def bundle():
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        return exe.with_name("Curve.exe")
    return next((p for p in exe.parents if p.suffix == ".app"), None) if getattr(sys, "frozen", False) else None


def endpoint(app):
    import hashlib
    if sys.platform == "win32":
        from tailor.windows_package import package_family

        family = package_family()
        if family:
            identity = hashlib.sha256(family.casefold().encode("utf-8")).hexdigest()[:24]
            return "CurvePlot-Store-" + identity
        identity = hashlib.sha256(os.fsencode(str(app).casefold())).hexdigest()[:24]
        return "CurvePlot-AI-" + identity
    identity = hashlib.sha256(os.fsencode(app)).hexdigest()[:16]
    root = Path("/tmp") / f"curve-ai-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise OSError("AI 交付目录的所有者或权限无效。")
    return root / (identity + ".sock")


class Delivery:
    def __init__(self, enabled):
        self.app = bundle() if enabled and sys.platform in {"darwin", "win32"} else None
        self.id = uuid4().hex
        self.writer = None
        self.reader = None

    async def __aenter__(self):
        if self.app:
            try:
                self.reader, self.writer = await asyncio.wait_for(self.connect(), 1)
                await self.send({"action": "start"})
                if await self.receive(3) != "started":
                    await self.close()
            except asyncio.CancelledError:
                await self.close()
                raise
            except (OSError, TimeoutError, ValueError):
                await self.close()
        return self

    async def connect(self):
        return await connect_local(endpoint(self.app), limit=MAX_MESSAGE)

    async def __aexit__(self, *args):
        # EOF releases an outstanding GUI job even after client cancellation.
        await self.close()

    async def send(self, message):
        self.writer.write((json.dumps({"id": self.id, **message}) + "\n").encode())
        await self.writer.drain()

    async def receive(self, timeout):
        line = await asyncio.wait_for(self.reader.readline(), timeout)
        if not line:
            return "disconnected"
        message = json.loads(line)
        if not isinstance(message, dict) or not isinstance(message.get("status"), str):
            raise ValueError("无效的 Curve 交付响应。")
        return message["status"]

    async def close(self):
        if self.writer:
            self.writer.close()
            self.writer = None

    async def complete(self, file):
        if self.app is None:
            return "not_requested"
        if self.writer:
            try:
                await self.send({"action": "open", "path": str(file)})
                status = await self.receive(75)
                if status != "disconnected":
                    return status
            except (OSError, TimeoutError, ValueError):
                return "open_unconfirmed"
        # The explicit app path avoids launching an older default .cur handler.
        try:
            if sys.platform == "win32":
                import subprocess
                subprocess.Popen([str(self.app), str(file)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.DETACHED_PROCESS)
                return "launch_requested"
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/open", "-a", str(self.app), str(file),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            return "launch_requested" if await asyncio.wait_for(process.wait(), 10) == 0 else "open_failed"
        except (OSError, TimeoutError):
            return "open_failed"


MAX_MESSAGE = 4 * 1024 * 1024


async def connect_local(address, *, limit):
    if sys.platform != "win32":
        return await asyncio.open_unix_connection(str(address), limit=limit)
    raw = str(address)
    pipe = raw if raw.lower().startswith("\\\\.\\pipe\\") else "\\\\.\\pipe\\" + raw
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=limit)
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await loop.create_pipe_connection(
        lambda: protocol, pipe
    )
    return reader, asyncio.StreamWriter(transport, protocol, reader, loop)


def live_available():
    return bool(os.environ.get("CURVE_LIVE_SOCKET") or bundle())


async def live_command(operation, request, *, cold_prepare=None, launch=True):
    """Connect to the existing GUI, or launch the application from this bundle."""
    from time import monotonic

    from tailor.ai.inspection import InputError

    override = os.environ.get("CURVE_LIVE_SOCKET")
    app = bundle()
    if not app and not override:
        raise InputError("live_unavailable", "当前 MCP 未连接可用的 Curve App。可明确选择无界面模式。")
    address = override or endpoint(app)

    async def connect():
        return await asyncio.wait_for(connect_local(address, limit=MAX_MESSAGE), 1)

    preparation = None
    try:
        reader, writer = await connect()
    except (OSError, TimeoutError):
        if not launch or app is None:
            raise InputError("live_unavailable", "无法连接 Curve 实时绘图窗口。") from None
        if cold_prepare is not None:
            preparation = asyncio.create_task(cold_prepare())
        try:
            if sys.platform == "win32":
                import subprocess
                from tailor.windows_package import package_family

                try:
                    env = dict(os.environ, CURVE_LIVE_SOCKET=str(address)) if package_family() else None
                    subprocess.Popen([str(app)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.DETACHED_PROCESS, env=env)
                except OSError:
                    raise InputError("live_unavailable", "Curve App 启动失败。") from None
            else:
                command = ["/usr/bin/open", "-a", str(app)]
                if os.environ.get("CURVE_LIVE_DIAGNOSTIC") == "1" and os.environ.get("CURVE_STARTUP_CHECK"):
                    for key in ("CURVE_LIVE_DIAGNOSTIC", "CURVE_STARTUP_CHECK", "CURVE_STARTUP_CHECK_DELAY_MS"):
                        if key in os.environ:
                            command.extend(("--env", f"{key}={os.environ[key]}"))
                process = await asyncio.create_subprocess_exec(
                    *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
                if await asyncio.wait_for(process.wait(), 10) != 0:
                    raise InputError("live_unavailable", "Curve App 启动失败。")
            until = monotonic() + 15
            while True:
                await asyncio.sleep(.035)
                try:
                    reader, writer = await connect()
                    break
                except (OSError, TimeoutError):
                    if monotonic() >= until:
                        raise InputError("live_unavailable", "Curve 已启动，但实时绘图连接未就绪。") from None
        except BaseException:
            if preparation is not None:
                preparation.cancel()
                await asyncio.gather(preparation, return_exceptions=True)
            raise
    try:
        if preparation is not None:
            request = {**request, **await preparation}
        payload = (json.dumps({"id": uuid4().hex, "action": "live", "operation": operation,
                               "request": request}, ensure_ascii=False) + "\n").encode()
        if len(payload) >= MAX_MESSAGE:
            raise InputError("request_too_large", "实时请求超过传输上限。")
        writer.write(payload)
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), 180)
        message = json.loads(line) if line else {}
        if message.get("status") != "live_result" or not isinstance(message.get("result"), dict):
            raise InputError("live_unavailable", "当前打开的 Curve App 可能需要更新并重新启动。")
        return message["result"]
    finally:
        writer.close()
