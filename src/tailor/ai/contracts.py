"""Validated MCP inputs and local workspace boundaries."""

import stat
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from tailor.ai.inspection import FORMATS, InputError
from tailor.column_titles import letters

Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)
]
AxisTitle = Annotated[str, StringConstraints(max_length=256)]
Mode = Literal["line", "scatter", "line_scatter"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CurveOptions(Options):
    name: Label | None = None
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    line_style: (
        Literal[
            "solid", "dash", "dot", "dashdot", "dashdotdot", "longdash", "shortdash"
        ]
        | None
    ) = None
    line_width: Annotated[float, Field(ge=0.1, le=20)] | None = None
    marker: Literal["o", "s", "t", "d", "+", "x", "star"] | None = None
    marker_size: Annotated[float, Field(ge=1, le=30)] | None = None
    marker_fill: bool | None = None


class Pair(Options):
    x: Label
    y: Label
    style: CurveOptions | None = None


class Header(Options):
    mode: Literal["default", "file_row", "custom"]
    row: Annotated[int, Field(strict=True, ge=1)] | None = None
    names: Annotated[list[Label], Field(min_length=1, max_length=16384)] | None = None


class ProjectRequest(Options):
    file_path: str | None = None
    analysis_id: str | None = None
    sheet: Label | None = None
    header: Header | None = None
    x: Label | None = None
    y: Annotated[list[Label], Field(min_length=1)] | None = None
    pairs: Annotated[list[Pair], Field(min_length=1)] | None = None
    plot_type: Mode | None = None
    style: CurveOptions | None = None
    x_title: AxisTitle | None = None
    y_title: AxisTitle | None = None
    legend: bool | None = None
    output_path: str | None = None
    open_result: bool = True
    mode: Literal["auto", "live", "headless"] = "auto"
    placement: Literal["auto", "current", "new", "overlay"] = "auto"
    session_id: Label | None = None
    graph: Label | None = None
    theme: Label | None = None
    palette: Label | None = None
    return_preview: bool = False
    preview_preset: Literal["compact", "standard", "detail"] = "compact"

    @model_validator(mode="after")
    def check_sources(self):
        if self.placement in {"current", "overlay"} and self.mode == "headless":
            raise ValueError("在当前项目绘图或叠加需要实时模式。")
        if self.session_id and self.placement not in {"current", "overlay"}:
            raise ValueError("指定会话需要 placement=current 或 overlay。")
        if self.graph and self.placement != "overlay":
            raise ValueError("指定已有图形需要 placement=overlay。")
        if self.file_path is not None and self.analysis_id is not None:
            raise ValueError("文件路径与分析标识只能选一。")
        if self.mode == "headless" and not (self.file_path or self.analysis_id):
            raise ValueError("无界面绘图需提供源文件。")
        if not (self.file_path or self.analysis_id) and (self.header or self.sheet):
            raise ValueError("当前项目的数据无需指定文件表头或 Excel 工作表。")
        if self.analysis_id and self.sheet is not None:
            raise ValueError("使用分析标识时，工作表必须与分析结果一致。")
        if self.pairs is not None and (self.x is not None or self.y is not None):
            raise ValueError("pairs 与 x/y 不能同时指定。")
        return self


def resolve_pairs(inspection, names, request):
    import numpy as np
    import pandas as pd

    width = inspection.width
    numeric = inspection.numeric_columns
    ids = {letters(index): index for index in range(width)}

    def resolve(reference):
        # An exact original name has priority. Use col:<letter> to disambiguate.
        if reference.startswith("col:") and reference[4:].upper() in ids:
            return ids[reference[4:].upper()]
        matches = [index for index, name in enumerate(names) if name == reference]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise InputError("ambiguous_column", "列名重复，请使用 col:A 等列标识。")
        if reference.upper() in ids:
            return ids[reference.upper()]
        raise InputError("unknown_column", "指定的数据列不存在。")

    if request.pairs:
        pairs = [
            (resolve(pair.x), resolve(pair.y), pair.style) for pair in request.pairs
        ]
    else:
        x = (
            resolve(request.x)
            if request.x is not None
            else numeric[0]
            if len(numeric) > 1
            else None
        )
        ys = (
            [resolve(y) for y in request.y]
            if request.y is not None
            else [y for y in numeric if y != x]
        )
        pairs = [(x, y, None) for y in ys]
    if not pairs:
        raise InputError("no_y_column", "没有可绘制的 Y 列，请明确指定 X/Y。")

    used = {}
    finite_columns = {}

    def values(index, *, axis="y"):
        key = index, axis
        if key not in finite_columns:
            raw = inspection.frame[index]
            series = pd.to_numeric(raw, errors="coerce")
            valid = np.isfinite(series.to_numpy(dtype=float, na_value=np.nan))
            if axis == "x" and not valid.any():
                # Curve treats a wholly nonnumeric X as date/time or categories.
                dates = pd.to_datetime(raw, errors="coerce", utc=True, format="mixed")
                if dates.notna().sum() >= max(1, raw.notna().sum()) * 0.8:
                    valid = (
                        pd.to_datetime(raw, errors="coerce", utc=True)
                        .notna()
                        .to_numpy()
                    )
                else:
                    valid = raw.notna().to_numpy()
            finite_columns[key] = valid
        return finite_columns[key]

    roles_x = {x for x, _, _ in pairs if x is not None}
    for x, y, _ in pairs:
        if y == x or y in used:
            raise InputError(
                "column_conflict", "同一个 Y 列只能绘制一次，且 X 与 Y 必须是不同列。"
            )
        used[y] = x
        if not (
            values(y).any() if x is None else (values(x, axis="x") & values(y)).any()
        ):
            raise InputError(
                "no_valid_pairs", f"列 {letters(y)} 没有与指定 X 对应的有限数值。"
            )
    if roles_x.intersection(used):
        raise InputError("column_conflict", "同一列不能在本工程中同时设为 X 和 Y。")
    return pairs


def input_path(filename, roots, *, formats=FORMATS):
    try:
        path = Path(filename).expanduser().resolve(strict=True)
        mode = path.stat().st_mode
    except PermissionError:
        raise InputError("input_permission", "没有读取输入文件的权限。") from None
    except (OSError, RuntimeError, ValueError):
        raise InputError("input_unavailable", "输入文件不存在或无法读取。") from None
    if roots is not None and not any(path.is_relative_to(root) for root in roots):
        raise InputError("unauthorized_input", "输入文件不在配置的读取目录中。")
    if not stat.S_ISREG(mode):
        raise InputError("input_unavailable", "请选择普通文件。")
    if path.suffix.lower() not in formats:
        raise InputError("unsupported_format", "此工具支持的格式：" + "、".join(sorted(formats)))
    return path


def output_path(filename, directory, *, suffix=".cur"):
    if filename is None:
        return None
    try:
        requested = Path(filename).expanduser()
        candidate = requested if requested.is_absolute() else directory / requested
        parent = candidate.parent.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise InputError("invalid_output", "输出的父目录必须已存在。") from None
    if not parent.is_relative_to(directory) or candidate.suffix.lower() != suffix:
        raise InputError("invalid_output", f"输出必须是配置目录内的 {suffix} 文件。")
    path = parent / candidate.name
    if path.exists() or path.is_symlink():
        raise InputError("output_exists", "指定的工程文件已存在。")
    return path
