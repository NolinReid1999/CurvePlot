"""Exercise the Windows stdio executable with synthetic Chinese paths."""

import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from tailor.ai.client_probe import rpc, verify_result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    args = parser.parse_args()
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, "-m", "tailor.ai.mcp_server"]
    env = os.environ.copy()
    if args.exe:
        for key in list(env):
            if key.startswith(("PYTHON", "QT_", "CURVE_", "VIRTUAL_ENV")):
                del env[key]
        root = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join((str(root / "System32"), str(root)))
    with TemporaryDirectory(prefix="Curve 1.2 绘图 ") as directory:
        root = Path(directory)
        source = root / "测量 数据.csv"
        source.write_text("时间,信号一,信号二\n0,1,2\n1,3,1\n2,4,2\n3,2,5\n", encoding="utf-8")
        destination = root / "绘图 结果.cur"
        with rpc([*command, "--input-dir", str(root), "--output-dir", str(root)], env, root) as send:
            send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "curve-windows-check", "version": "1"}})
            send("notifications/initialized", notification=True)
            tools = send("tools/list")["tools"]
            names = {tool["name"] for tool in tools}
            assert len(names) == 13
            assert {"curve_edit_inset", "curve_insert_image", "curve_save_project", "curve_preview_project"} <= names
            inspected = send("tools/call", {"name": "curve_inspect_file", "arguments": {"file_path": str(source)}})
            assert not inspected.get("isError"), inspected
            data = inspected["structuredContent"]
            assert data["ok"] and data["row_count"] == 4, data
            created = send("tools/call", {"name": "curve_create_project", "arguments": {"request": {
                "analysis_id": data["analysis_id"], "plot_type": "line", "open_result": False,
                "output_path": str(destination),
            }}}, timeout=90)
            assert not created.get("isError"), created
            verify_result(created["structuredContent"], destination)
        print("13 stdio tools available; Chinese-path CSV saved and reopened as a two-curve project.")


if __name__ == "__main__":
    main()
