"""Exercise the registered MCP through the real client with synthetic data only."""

import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from uuid import uuid4

from tailor.ai.client_setup import ConnectionError, JSON_CLIENTS, SERVER, Status

INSPECT = "curve_inspect_file"
CREATE = "curve_create_project"


@contextmanager
def rpc(command, env, cwd):
    """A bounded newline-delimited JSON-RPC exchange on a worker thread."""
    messages = queue.Queue()
    process = subprocess.Popen(
        command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        start_new_session=sys.platform != "win32",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )

    def read():
        try:
            for line in process.stdout:
                try:
                    messages.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            messages.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    counter = 0

    def request(method, params=None, *, notification=False, timeout=45):
        nonlocal counter
        counter += 1
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            message["id"] = counter
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        if notification:
            return None
        deadline = monotonic() + timeout
        while True:
            try:
                response = messages.get(timeout=max(0, deadline - monotonic()))
            except queue.Empty:
                raise ConnectionError(f"客户端调用超时（{method}）。") from None
            if response is None:
                raise ConnectionError(f"客户端提前退出（{method}）。请检查客户端版本。")
            if isinstance(response, dict) and response.get("id") == counter and "method" not in response:
                if "error" in response:
                    error = response["error"]
                    raise ConnectionError(f"客户端调用失败（{method}，代码 {error.get('code', '?')}）。")
                return response.get("result")

    try:
        yield request
    finally:
        try:
            process.stdin.close()
            process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            try:
                if sys.platform == "win32":
                    process.kill()
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        reader.join(timeout=1)
        process.stdout.close()


def verify_result(result, destination):
    if (
        not isinstance(result, dict) or not result.get("ok") or not result.get("saved")
        or not result.get("verified_reopen") or result.get("curve_count") != 2
        or result.get("imported_rows") != 4
        or result.get("project_path") != str(destination) or not destination.is_file()
    ):
        raise ConnectionError("客户端未生成并重开预期的双曲线工程。请检查输出目录并修复连接。")


def probe_codex(client, source, destination, cwd):
    command = [str(client.executable), "app-server"]
    with rpc(command, client.env, cwd) as send:
        send("initialize", {"clientInfo": {"name": "curve-mcp-check", "version": "1"},
                            "capabilities": {"experimentalApi": True}})
        send("initialized", notification=True)
        thread = send("thread/start", {"ephemeral": True, "cwd": str(cwd)})["thread"]["id"]

        def call(tool, arguments):
            result = send("mcpServer/tool/call", {
                "threadId": thread, "server": SERVER, "tool": tool, "arguments": arguments,
            }, timeout=65)
            if result.get("isError"):
                raise ConnectionError(f"Codex 无法调用 {tool}。请修复连接后重试。")
            return result.get("structuredContent") or {}

        inspected = call(INSPECT, {"file_path": str(source)})
        if not inspected.get("ok") or inspected.get("row_count") != 4:
            raise ConnectionError("Codex 读取测试 CSV 失败。")
        return call(CREATE, {"request": {
            "analysis_id": inspected["analysis_id"], "plot_type": "line", "open_result": False,
            "output_path": str(destination),
        }})


def test_connection(client):
    status = client.status()
    if not status.current:
        raise ConnectionError("请先配置或修复连接，再执行测试。")
    with tempfile.TemporaryDirectory(prefix=".curve-connection-", dir=client.output) as directory:
        destination = Path(directory) / "连接测试.cur"
        with tempfile.TemporaryDirectory(prefix="curve-ai-probe-") as scratch:
            cwd = Path(scratch).resolve()
            source = cwd / "示例 数据 #1.csv"
            source.write_text("时间,信号一,信号二\n0,1,2\n1,3,1\n2,4,2\n3,2,5\n", encoding="utf-8")
            if client.name == "codex":
                result = probe_codex(client, source, destination, cwd)
            elif client.name in JSON_CLIENTS:
                result = probe_json_runtime(client, source, destination, cwd)
            else:
                from tailor.ai.harness_probe import probe_harness

                result = probe_harness(client, source, destination, cwd)
            verify_result(result, destination)
    return Status(True, True, True, True)


def probe_json_runtime(client, source, destination, cwd):
    """Exercise the configured local command without an online client session."""
    _, config = client.read_json_config()
    entry = config.get(client.json_root_key(), {}).get(SERVER)
    if not client.json_current(entry):
        raise ConnectionError("客户端配置已变化，请刷新后重新测试。")
    cmd = entry["command"] if isinstance(entry.get("command"), list) else [entry["command"], *entry["args"]]
    with rpc(cmd, client.env, cwd) as send:
        send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                            "clientInfo": {"name": f"curve-{client.name}-check", "version": "1"}})
        send("notifications/initialized", notification=True)
        listed = send("tools/list")
        if not {INSPECT, CREATE} <= {item["name"] for item in listed["tools"]}:
            raise ConnectionError("本地 Curve MCP 未提供绘图工具。")
        result = send("tools/call", {"name": INSPECT, "arguments": {"file_path": str(source)}})
        inspected = result.get("structuredContent") or {}
        if result.get("isError") or not inspected.get("ok") or inspected.get("row_count") != 4:
            raise ConnectionError("本地 Curve MCP 无法读取测试数据。")
        result = send("tools/call", {"name": CREATE, "arguments": {"request": {
            "analysis_id": inspected["analysis_id"], "plot_type": "line", "open_result": False,
            "output_path": str(destination),
        }}}, timeout=65)
        return result.get("structuredContent") if not result.get("isError") else None
