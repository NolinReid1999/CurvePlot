"""Private, local Field waveform handoff. No settings or project state are shared."""

import asyncio
import json
import os
from pathlib import Path
import re
import sys


AXES = {"s": "时间 (s)", "ms": "时间 (ms)", "us": "时间 (µs)", "ns": "时间 (ns)",
        "mhz": "频率 (MHz)", "point": "样本序号"}
TOOLS = {
    "edit": None,
    "lowpass": ("信号分析", "lowpass"), "highpass": ("信号分析", "highpass"),
    "bandpass": ("信号分析", "bandpass"), "bandstop": ("信号分析", "bandstop"),
    "smooth": ("平滑与校正", "savgol"), "baseline": ("平滑与校正", "baseline_linear"),
    "envelope": ("包络", "envelope_hilbert"),
}


def read_message(path):
    with path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("Field 交接信息过大。")
    return json.loads(data)


def write_message(path, data):
    stage = path.with_suffix(".tmp")
    stage.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(stage, path)


def read_request(path):
    root = path.parent
    if (not path.is_absolute() or path.name != "request.json" or root.parent.name != "Field-Curve"
            or not re.fullmatch("[0-9a-f]{32}", root.name)
            or root.is_symlink() or path.is_symlink()):
        raise ValueError("Field 交接路径无效。")
    request = read_message(path)
    if (request.get("version") != 1 or request.get("token") != root.name
            or request.get("tool") not in TOOLS or request.get("axis") not in AXES
            or type(request.get("can_overwrite")) is not bool
            or not all(isinstance(request.get(key), str) and 0 < len(request[key]) <= 256
                       for key in ("name", "page"))):
        raise ValueError("Field 交接信息无效，请更新 Field 和 Curve。")
    source = root / "source.csv"
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 2_500_000_000:
        raise ValueError("Field 波形文件无效或超出处理上限。")
    return request


def launch(path):
    from tailor.ai.delivery import live_command

    try:
        request_file = Path(path)
        read_request(request_file)
        result = asyncio.run(live_command("field_wave", {"request_file": str(request_file)}))
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        result = {"ok": False, "error": {"message": str(error)}}
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0 if result.get("ok") else 1
