"""Agent Client Protocol (ACP) stdio JSON-RPC client and Qt application manager."""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PySide6 import QtCore, QtWidgets

from tailor.ai.acp_guides import ACP_AGENTS, ACP_BY_ID, AcpAgentSpec, discover_all_acp


class AcpError(RuntimeError):
    """Actionable ACP transport or protocol failure."""


class AcpStdioProcess:
    """Line-delimited JSON-RPC 2.0 ACP transport over stdio on a background reader thread."""

    def __init__(self, command: list[str], *, env: dict[str, str], cwd: Path, on_notification=None, on_request=None):
        self.command = command
        self.on_notification = on_notification
        self.on_request = on_request
        self._lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, queue.Queue] = {}
        self._closed = False
        self._last_activity = monotonic()
        self._stderr_lines: deque[str] = deque(maxlen=40)
        proc_env = dict(env)
        proc_env.setdefault("PYTHONIOENCODING", "utf-8")
        proc_env.setdefault("PYTHONUTF8", "1")
        popen_kwargs: dict = {
            "cwd": str(cwd),
            "env": proc_env,
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            popen_kwargs["start_new_session"] = True
        try:
            self.process = subprocess.Popen(command, **popen_kwargs)
        except OSError as exc:
            raise AcpError(f"无法启动 ACP 进程（{command[0]}）：{exc}") from exc
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_reader = threading.Thread(target=self._stderr_loop, daemon=True)
        self._stderr_reader.start()

    def _stderr_loop(self):
        try:
            if self.process.stderr is None:
                return
            for line in self.process.stderr:
                text = line.strip()
                if text:
                    self._stderr_lines.append(text)
        except OSError:
            pass

    def stderr_tail(self, limit: int = 4) -> str:
        lines = list(self._stderr_lines)[-limit:]
        return " | ".join(lines)

    @property
    def alive(self) -> bool:
        return not self._closed and self.process.poll() is None

    def _write_json(self, payload: dict):
        if self._closed or self.process.stdin is None:
            raise AcpError("ACP 连接已关闭。")
        raw = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._lock:
            try:
                self.process.stdin.write(raw)
                self.process.stdin.flush()
            except OSError as exc:
                raise AcpError(f"写入 ACP 通道失败：{exc}") from exc

    def _read_loop(self):
        try:
            assert self.process.stdout is not None
            for line in self.process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                self._last_activity = monotonic()
                if "id" in msg and "method" not in msg:
                    box = self._pending.pop(msg["id"], None)
                    if box is not None:
                        box.put(msg)
                elif "method" in msg and "id" in msg:
                    self._handle_incoming_request(msg)
                elif "method" in msg:
                    if self.on_notification:
                        self.on_notification(msg["method"], msg.get("params") or {})
        finally:
            self._closed = True
            for box in list(self._pending.values()):
                box.put(None)
            self._pending.clear()

    def _handle_incoming_request(self, msg: dict):
        req_id = msg["id"]
        method = msg.get("method", "")
        params = msg.get("params") or {}
        try:
            if self.on_request:
                result = self.on_request(method, params)
            else:
                result = self._default_request_reply(method, params)
            self._write_json({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as exc:
            self._write_json({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            })

    @staticmethod
    def _default_request_reply(method: str, params: dict) -> dict:
        if method == "session/request_permission":
            options = params.get("options") or []
            chosen = next((o.get("optionId") for o in options if o.get("kind") in {"allow_once", "allow_always"}), None)
            if chosen is None and options:
                chosen = options[0].get("optionId")
            return {"outcome": {"outcome": "selected", "optionId": chosen}} if chosen else {"outcome": {"outcome": "cancelled"}}
        return {}

    def request(
        self,
        method: str,
        params: dict | None = None,
        *,
        timeout: float = 45.0,
        idle_timeout: float | None = None,
    ) -> dict:
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            box: queue.Queue = queue.Queue(maxsize=1)
            self._pending[req_id] = box
        payload: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        started = monotonic()
        self._last_activity = started
        self._write_json(payload)
        reply = None
        if idle_timeout is None:
            try:
                reply = box.get(timeout=timeout)
            except queue.Empty:
                self._pending.pop(req_id, None)
                raise AcpError(f"ACP 请求超时（{method}）。") from None
        else:
            while True:
                now = monotonic()
                if now - started >= timeout:
                    self._pending.pop(req_id, None)
                    raise AcpError(f"ACP 请求总耗时超时（{method}，>{int(timeout)}s）。")
                if now - self._last_activity >= idle_timeout:
                    self._pending.pop(req_id, None)
                    raise AcpError(f"ACP 长时间无响应（{method}，静默 >{int(idle_timeout)}s）。")
                wait = min(1.0, max(0.05, min(timeout - (now - started), idle_timeout - (now - self._last_activity))))
                try:
                    reply = box.get(timeout=wait)
                    break
                except queue.Empty:
                    if self._closed:
                        self._pending.pop(req_id, None)
                        break
        if reply is None:
            tail = self.stderr_tail()
            suffix = f"：{tail}" if tail else "。"
            raise AcpError(f"ACP 进程在 {method} 期间提前退出{suffix}")
        if "error" in reply:
            err = reply["error"]
            detail = err.get("message") if isinstance(err, dict) else str(err)
            raise AcpError(f"ACP 错误（{method}）：{detail}")
        return reply.get("result") or {}

    def notify(self, method: str, params: dict | None = None):
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._write_json(payload)

    def close(self):
        self._closed = True
        try:
            if self.process.stdin:
                self.process.stdin.close()
            self.process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            try:
                if sys.platform == "win32":
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                else:
                    os.killpg(self.process.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        for stream in (self.process.stdout, self.process.stderr):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass


class AcpManager(QtCore.QObject):
    """Application-level ACP connection manager shared by the AI Mode panel and Settings."""

    stateChanged = QtCore.Signal()
    streamChunk = QtCore.Signal(str, str)        # session_id, text_delta
    thoughtChunk = QtCore.Signal(str, str)       # session_id, thought_delta
    toolEvent = QtCore.Signal(str, dict)         # session_id, tool_info
    promptFinished = QtCore.Signal(str, str, str)  # session_id, full_text, error_message
    permissionRequested = QtCore.Signal(str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._discovered: dict[str, tuple[Path | None, tuple[str, ...]]] = {}
        self._client: AcpStdioProcess | None = None
        self._active_agent_id: str | None = None
        self._active_model: str = ""
        self._available_models: list[str] = []
        self._model_entries: list[dict[str, str]] = []
        self._remote_session_id: str | None = None
        self._busy: bool = False
        self._status_error: str = ""
        self._live_socket_path: str | None = None
        self._active_stream_id: str = ""
        self._stream_buffer: list[str] = []
        self._thought_buffer: list[str] = []
        self._bootstrapped_sessions: set[str] = set()
        self.refresh_discovery()

    @property
    def active_agent_id(self) -> str | None:
        return self._active_agent_id if self.is_connected else None

    @property
    def active_agent(self) -> AcpAgentSpec | None:
        return ACP_BY_ID.get(self.active_agent_id) if self.active_agent_id else None

    @property
    def active_model(self) -> str:
        return self._active_model

    @property
    def available_models(self) -> list[str]:
        if self._available_models:
            return list(self._available_models)
        spec = self.active_agent or ACP_AGENTS[0]
        return list(spec.default_models)

    @property
    def available_model_entries(self) -> list[dict[str, str]]:
        if self._model_entries:
            return [dict(item) for item in self._model_entries]
        return [{"id": m, "name": m} for m in self.available_models]

    @property
    def active_model_label(self) -> str:
        target = self._active_model
        for item in self._model_entries:
            if item.get("id") == target:
                return item.get("name") or target
        return target

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.alive and self._active_agent_id is not None

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def last_error(self) -> str:
        return self._status_error

    def set_live_socket(self, socket_path: str | Path | None):
        self._live_socket_path = str(socket_path) if socket_path else None

    def refresh_discovery(self) -> dict[str, dict]:
        self._discovered = discover_all_acp()
        self.stateChanged.emit()
        return self.snapshot()

    def snapshot(self) -> dict[str, dict]:
        result = {}
        for spec in ACP_AGENTS:
            exe, args = self._discovered.get(spec.id, (None, spec.acp_args))
            connected = self.is_connected and self._active_agent_id == spec.id
            result[spec.id] = {
                "spec": spec,
                "found": exe is not None,
                "executable": str(exe) if exe else None,
                "args": list(args),
                "connected": connected,
                "status_text": "已连接" if connected else ("已找到" if exe else "未检测到"),
            }
        return result

    def set_model(self, model: str):
        if not model:
            return
        self._active_model = model
        if self.is_connected and self._remote_session_id and self._client:
            # Best-effort ACP session/set_model if supported by the connected agent.
            def _update():
                try:
                    self._client.request("session/set_model", {
                        "sessionId": self._remote_session_id,
                        "modelId": model,
                    }, timeout=8.0)
                except Exception:
                    pass
            threading.Thread(target=_update, daemon=True).start()
        self.stateChanged.emit()

    def _curve_mcp_server_spec(self) -> dict:
        from tailor.ai.client_setup import ConnectionError as SetupConnectionError, default_output, server_command
        from tailor.ai_access_page import OUTPUT_KEY
        from tailor.app_preferences import preferences

        output = Path(str(preferences().store.value(OUTPUT_KEY, str(default_output()))))
        output.mkdir(parents=True, exist_ok=True)
        try:
            cmd = server_command(output)
        except SetupConnectionError:
            if getattr(sys, "frozen", False) and sys.platform == "win32":
                sibling = Path(sys.executable).with_name("curveplot-mcp.exe")
                if sibling.is_file():
                    cmd = [str(sibling), "--allow-local-files", "--output-dir", str(output)]
                else:
                    raise
            else:
                raise
        env_list = []
        if sys.platform == "win32":
            env_list.append({"name": "PYTHONIOENCODING", "value": "utf-8"})
            env_list.append({"name": "PYTHONUTF8", "value": "1"})
        if self._live_socket_path:
            env_list.append({"name": "CURVE_LIVE_SOCKET", "value": self._live_socket_path})
        if not getattr(sys, "frozen", False):
            src_root = str(Path(__file__).resolve().parents[2])
            existing_pp = os.environ.get("PYTHONPATH", "")
            pp = os.pathsep.join([src_root, existing_pp]) if existing_pp else src_root
            env_list.append({"name": "PYTHONPATH", "value": pp})
        # Use a dedicated session-scoped name so it never collides with an older
        # globally configured "curveplot" server (e.g. Curve 2.2) in user config.
        return {
            "name": "curveplot_live",
            "command": cmd[0],
            "args": cmd[1:],
            "env": env_list,
        }

    def connect_agent(self, agent_id: str, *, resume_session_id: str | None = None, on_done=None):
        """Connect to an installed ACP agent asynchronously without blocking Qt."""
        spec = ACP_BY_ID.get(agent_id)
        if spec is None:
            self._status_error = f"未知的 ACP 客户端：{agent_id}"
            self.stateChanged.emit()
            if on_done:
                on_done(False, self._status_error)
            return
        exe, args = self._discovered.get(agent_id, (None, spec.acp_args))
        if exe is None:
            self._discovered = discover_all_acp()
            exe, args = self._discovered.get(agent_id, (None, spec.acp_args))
        if exe is None:
            self._status_error = f"本机未检测到 {spec.name} 的 ACP 可执行文件，请点击「连接指引」完成安装。"
            self.stateChanged.emit()
            if on_done:
                on_done(False, self._status_error)
            return

        self.disconnect_agent(silent=True)
        self._busy = True
        self._status_error = ""
        self.stateChanged.emit()

        def worker():
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            if sys.platform == "win32":
                env["PATH"] = os.pathsep.join([str(exe.parent), env.get("PATH", os.defpath)])
            else:
                env["PATH"] = os.pathsep.join([
                    str(exe.parent), "/opt/homebrew/bin", "/usr/local/bin", env.get("PATH", os.defpath)
                ])
            launch_cmd = [str(exe), *args]
            if sys.platform == "win32" and agent_id == "dsh":
                from tailor.ai.windows_clients import harness_command

                native = harness_command(exe)
                if native:
                    launch_cmd = [*native, *args]
                    env["ELECTRON_RUN_AS_NODE"] = "1"
            if self._live_socket_path:
                env["CURVE_LIVE_SOCKET"] = self._live_socket_path
            client = None
            try:
                client = AcpStdioProcess(
                    launch_cmd,
                    env=env,
                    cwd=Path.home(),
                    on_notification=self._on_notification,
                )
                from tailor.version import VERSION

                init_res = client.request("initialize", {
                    "protocolVersion": 1,
                    "clientCapabilities": {},
                    "clientInfo": {"name": "CurvePlot", "version": VERSION},
                }, timeout=20.0)
                mcp_servers = [self._curve_mcp_server_spec()]
                session_id = None
                models = list(spec.default_models)
                model_entries = [{"id": m, "name": m} for m in models]
                modes_info = {}
                if resume_session_id:
                    try:
                        loaded = client.request("session/load", {
                            "sessionId": resume_session_id,
                            "cwd": str(Path.home()),
                            "mcpServers": mcp_servers,
                        }, timeout=15.0)
                        session_id = loaded.get("sessionId") or resume_session_id
                        modes_info = loaded.get("modes") or {}
                    except AcpError:
                        session_id = None
                if not session_id:
                    created = client.request("session/new", {
                        "cwd": str(Path.home()),
                        "mcpServers": mcp_servers,
                    }, timeout=20.0)
                    session_id = created.get("sessionId") or uuid4().hex
                    modes_info = created.get("modes") or {}
                    model_info = created.get("models") or {}
                    available = model_info.get("availableModels") or []
                    if available:
                        extracted_entries = []
                        for m in available:
                            if not isinstance(m, dict):
                                continue
                            mid = str(m.get("modelId") or m.get("id") or m.get("name") or "").strip()
                            mname = str(m.get("name") or mid).strip()
                            if mid:
                                extracted_entries.append({"id": mid, "name": mname})
                        if extracted_entries:
                            model_entries = extracted_entries
                            models = [e["id"] for e in model_entries]
                    current_m = model_info.get("currentModelId")
                    if current_m:
                        if current_m not in models:
                            models.insert(0, current_m)
                            model_entries.insert(0, {"id": current_m, "name": current_m})
                        chosen_model = current_m
                    else:
                        chosen_model = models[0]
                else:
                    chosen_model = models[0]
                # Switch to "auto" mode when available so safe Curve MCP tool calls execute
                # smoothly without hanging on interactive permission prompts.
                avail_mode_ids = {
                    m.get("id") for m in (modes_info.get("availableModes") or []) if isinstance(m, dict)
                }
                if "auto" in avail_mode_ids and modes_info.get("currentModeId") != "auto":
                    try:
                        client.request("session/set_mode", {
                            "sessionId": session_id,
                            "modeId": "auto",
                        }, timeout=8.0)
                    except Exception:
                        pass
                self._client = client
                self._active_agent_id = agent_id
                self._remote_session_id = session_id
                self._available_models = models
                self._model_entries = model_entries
                self._active_model = chosen_model
                self._status_error = ""
                ok, err = True, ""
            except Exception as exc:
                if client is not None:
                    client.close()
                self._client = None
                self._active_agent_id = None
                self._remote_session_id = None
                self._status_error = str(exc)
                ok, err = False, str(exc)
            finally:
                self._busy = False
                QtCore.QTimer.singleShot(0, self, lambda: self._finish_connect(ok, err, on_done))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_connect(self, ok: bool, err: str, on_done):
        self.stateChanged.emit()
        if on_done:
            on_done(ok, err)

    def disconnect_agent(self, *, silent: bool = False):
        client = self._client
        self._client = None
        self._active_agent_id = None
        self._remote_session_id = None
        self._busy = False
        if client is not None:
            threading.Thread(target=client.close, daemon=True).start()
        if not silent:
            self.stateChanged.emit()

    @staticmethod
    def _extract_text(content) -> str:
        if isinstance(content, dict):
            return str(content.get("text") or "")
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict):
                    if item.get("text"):
                        parts.append(str(item["text"]))
                    elif isinstance(item.get("content"), dict) and item["content"].get("text"):
                        parts.append(str(item["content"]["text"]))
            return "\n".join(parts)
        return str(content or "")

    def _on_notification(self, method: str, params: dict):
        if method != "session/update":
            return
        update = params.get("update") or params
        kind = update.get("sessionUpdate") or update.get("type") or ""
        if kind in {"agent_message_chunk", "message_chunk"}:
            text = self._extract_text(update.get("content"))
            if text:
                self._stream_buffer.append(text)
                self.streamChunk.emit(self._active_stream_id, text)
        elif kind in {"agent_thought_chunk", "thought_chunk", "thought", "thinking"}:
            text = self._extract_text(update.get("content") or update.get("text"))
            if text:
                self._thought_buffer.append(text)
                self.thoughtChunk.emit(self._active_stream_id, text)
        elif kind in {"tool_call", "tool_call_update"}:
            detail_parts = []
            raw_in = update.get("rawInput")
            if raw_in:
                try:
                    detail_parts.append(json.dumps(raw_in, ensure_ascii=False)[:320])
                except TypeError:
                    detail_parts.append(str(raw_in)[:320])
            raw_out = update.get("rawOutput")
            if raw_out:
                try:
                    out_s = json.dumps(raw_out, ensure_ascii=False)
                except TypeError:
                    out_s = str(raw_out)
                detail_parts.append(out_s[:320])
            elif update.get("content"):
                c_text = self._extract_text(update.get("content")).strip()
                if c_text:
                    detail_parts.append(c_text[:320])
            self.toolEvent.emit(self._active_stream_id, {
                "id": str(update.get("toolCallId") or uuid4().hex[:8]),
                "title": str(update.get("title") or update.get("name") or "Curve MCP"),
                "status": str(update.get("status") or "in_progress"),
                "detail": "\n".join(detail_parts).strip(),
            })

    def send_prompt(self, local_session_id: str, prompt_text: str, *, context_prefix: str = ""):
        """Send a user prompt over ACP with automatic aesthetic guidelines injection on first turn."""
        if not self.is_connected or self._client is None or not self._remote_session_id:
            self.promptFinished.emit(local_session_id, "", "当前未连接 ACP Agent，请先在顶部选择通道连接。")
            return
        if self._busy:
            self.promptFinished.emit(local_session_id, "", "当前有正在执行的 AI 请求，请等待完成或取消。")
            return

        self._busy = True
        self._active_stream_id = local_session_id
        self._stream_buffer = []
        self._thought_buffer = []
        self.stateChanged.emit()

        blocks = []
        if local_session_id not in self._bootstrapped_sessions:
            from tailor.ai.mcp_server import AESTHETIC_GUIDELINES

            live_rules = (
                "Live Execution Rules (CRITICAL):\n"
                "- You are running INSIDE the live Curve desktop window. Always call the session's "
                "curveplot_live MCP tools directly with mode='live' so the user watches every change live.\n"
                "- Never write matplotlib/python plotting scripts or headless .cur files unless explicitly asked.\n"
                "- Do NOT call curve_list_themes unless the user asks to browse themes; pass theme/palette "
                "directly in curve_create_project / curve_apply_theme with return_preview=True, preview_preset='compact'.\n"
                "- Do NOT poll editable state after curve_create_project; call curve_modify_project / "
                "curve_apply_theme / curve_fit_project / curve_edit_inset directly and Curve waits automatically.\n"
                "- FAST FINISH: As soon as the chart is drawn/updated and visual_ok is true with no obvious "
                "overlap or clipping, STOP IMMEDIATELY and reply in 1-3 concise Chinese sentences. "
                "Never run extra unnecessary preview/modify loops."
            )
            bootstrap = f"[Curve Workspace Context]\n{live_rules}\n\n{AESTHETIC_GUIDELINES}\n"
            if context_prefix:
                bootstrap += f"\n{context_prefix}\n"
            blocks.append({"type": "text", "text": bootstrap})
            self._bootstrapped_sessions.add(local_session_id)
        elif context_prefix:
            blocks.append({"type": "text", "text": f"[Active Curve Context]\n{context_prefix}"})
        blocks.append({"type": "text", "text": prompt_text})

        def worker():
            err = ""
            final_text = ""
            try:
                reply = self._client.request("session/prompt", {
                    "sessionId": self._remote_session_id,
                    "prompt": blocks,
                }, timeout=600.0, idle_timeout=180.0)
                final_text = "".join(self._stream_buffer).strip()
                if not final_text and isinstance(reply, dict):
                    final_text = str(reply.get("text") or reply.get("output") or "").strip()
            except Exception as exc:
                err = str(exc)
            finally:
                self._busy = False
                QtCore.QTimer.singleShot(
                    0,
                    self,
                    lambda t=final_text, e=err, sid=local_session_id: self._finish_prompt(sid, t, e),
                )

        threading.Thread(target=worker, daemon=True).start()

    def _finish_prompt(self, local_session_id: str, full_text: str, error: str):
        self.stateChanged.emit()
        self.promptFinished.emit(local_session_id, full_text, error)

    def cancel_prompt(self):
        if self.is_connected and self._client and self._remote_session_id:
            try:
                self._client.notify("session/cancel", {"sessionId": self._remote_session_id})
            except Exception:
                pass


def acp_manager() -> AcpManager:
    app = QtWidgets.QApplication.instance()
    if app is None:
        return AcpManager()
    mgr = getattr(app, "_curve_acp_manager", None)
    if mgr is None:
        mgr = AcpManager(app)
        app._curve_acp_manager = mgr
    return mgr
