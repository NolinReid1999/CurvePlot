"""Test the installed dsh MCP client with a scripted, loopback-only model reply.

The real Harness executes both MCP calls. The loopback responder only chooses
those calls and sees the synthetic test fixture. No credentials or model quota
are required, and no public service is started.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from tailor.ai.client_probe import CREATE, INSPECT, rpc
from tailor.ai.client_setup import ConnectionError, SERVER


class ProbeModel:
    def __init__(self, source, destination):
        self.source = source
        self.destination = destination
        self.result = None

    @staticmethod
    def name(tool):
        return f"mcp__{SERVER}__{tool}"

    def response(self, payload):
        names = {item["name"] for item in payload.get("tools", [])}
        if not {self.name(INSPECT), self.name(CREATE)} <= names:
            raise ValueError("MCP tools unavailable")
        tool_results = {
            block.get("tool_use_id"): block
            for message in payload.get("messages", [])
            for block in message.get("content", [])
            if isinstance(block, dict) and block.get("type") == "tool_result"
        }

        def result(key):
            block = tool_results[key]
            if block.get("is_error"):
                raise ValueError("MCP tool failed")
            content = block["content"]
            candidates = [content] if isinstance(content, str) else [
                item["text"] for item in content if item.get("type") == "text"
            ]
            for candidate in candidates:
                try:
                    decoded = json.loads(candidate)
                except ValueError:
                    continue
                if isinstance(decoded, dict) and decoded.get("ok"):
                    return decoded
            raise ValueError("invalid MCP result")

        if "curve_create" in tool_results:
            self.result = result("curve_create")
            return {"type": "text", "text": "Curve MCP test completed."}
        if "curve_inspect" in tool_results:
            inspected = result("curve_inspect")
            if inspected.get("row_count") != 4:
                raise ValueError("Unexpected CSV summary")
            return {
                "type": "tool_use", "id": "curve_create", "name": self.name(CREATE),
                "input": {"request": {
                    "analysis_id": inspected["analysis_id"], "plot_type": "line", "open_result": False,
                    "output_path": str(self.destination),
                }},
            }
        return {
            "type": "tool_use", "id": "curve_inspect", "name": self.name(INSPECT),
            "input": {"file_path": str(self.source)},
        }


def event_stream(block, model):
    tool = block["type"] == "tool_use"
    delta = (
        {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        if tool else {"type": "text_delta", "text": block["text"]}
    )
    opening = {**block, **({"input": {}} if tool else {"text": ""})}
    reason = "tool_use" if tool else "end_turn"
    events = [
        {"type": "message_start", "message": {
            "id": "curve-probe", "model": model, "role": "assistant", "type": "message",
            "content": [], "usage": {"input_tokens": 1, "output_tokens": 0},
        }},
        {"type": "content_block_start", "index": 0, "content_block": opening},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


def probe_harness(client, source, destination, cwd, *, model_factory=ProbeModel):
    model = model_factory(source, destination)
    failures = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/messages":
                self.send_error(404)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 2_000_000:
                    raise ValueError("Invalid test request size")
                payload = json.loads(self.rfile.read(size))
                data = event_stream(model.response(payload), payload["model"])
            except (KeyError, TypeError, ValueError) as error:
                failures.append(str(error))
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    # Copy just the registered Curve block into an isolated Harness home so
    # unrelated configured plugins and account/session data are never loaded.
    from tailor.ai.client_setup import BLOCK

    managed = BLOCK.search(client.patch_bytes().decode("utf-8"))
    if not managed:
        raise ConnectionError("Harness 缺少 Curve MCP 注册。")
    home = cwd / "dsh"
    home.mkdir()
    (home / "cordis.patch.yml").write_text(
        managed[0] + "\n- id: session-log-deepseek\n  config:\n    enabled: false\n",
        encoding="utf-8",
    )
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        listener = threading.Thread(target=server.serve_forever, daemon=True)
        listener.start()
        env = dict(client.env, DSH_HOME=str(home), DSH_TELEMETRY_DISABLED="1",
                   DEEPSEEK_API_KEY="curve-local-probe",
                   DEEPSEEK_BASE_URL=f"http://127.0.0.1:{server.server_port}",
                   NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(key, None)
        try:
            with rpc([*client.command, "--profile", "sdk-minimal"], env, cwd) as send:
                send("initialize", {"cwd": str(cwd), "provider": "deepseek-official", "model": "deepseek-v4-flash"})
                session = "curve-connection-test"
                send("session/prompt", {"sessionId": session, "contentBlocks": [
                    {"type": "text", "text": "Run the two registered CurvePlot MCP tools on the synthetic test CSV."}
                ]})
                send("session/wait", {"sessionId": session}, timeout=90)
                send("shutdown", timeout=10)
        finally:
            server.shutdown()
            listener.join()
    if model.result is None:
        detail = "Harness 未发现 Curve 工具或工具执行失败。" if failures else "Harness 未完成绘图调用。"
        raise ConnectionError(detail + "请更新 Harness 后修复连接。")
    return model.result
