"""Field-level editing of Curve's native project model."""

import copy
import gzip
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from typing import Literal

from tailor.ai.contracts import input_path
from tailor.ai.edit_fields import (
    ANNOTATION, AXIS, CURVE, ERROR, LEGEND, ROW, describe, number, validate,
)
from tailor.ai.inspection import InputError
from tailor.column_titles import letters

AXES = {"bottom": "x", "top": "top", "left": "y", "right": "right"}
POSITIONS = {"upper_right": None, "upper_left": [0.02, 0.02],
             "lower_left": [0.02, 0.75], "lower_right": [0.72, 0.75]}
LEGEND_DEFAULTS = dict(visible=True, position=None, columns=1, spacing=2, border=False, background=False)
ERROR_DEFAULTS = dict(x_visible=False, y_visible=False, cap=4.0, width=1.0, color="")
MARGINS = {side: number(0, 300) for side in AXES}


def abort(code, message):
    raise InputError(code, message)


def read_model(path, expected=None, *, editing=False, report_editability=False):
    from tailor.project_models import decode_project

    with path.open("rb") as file:
        version = hashlib.file_digest(file, "sha256").hexdigest()
        if expected and version != expected:
            abort("stale_project", "工程已改变，请重新检查工程。")
        file.seek(0)
        with gzip.GzipFile(fileobj=file) as archive:
            data = archive.read(256 * 1024 * 1024 + 1)
        if len(data) > 256 * 1024 * 1024:
            abort("project_too_large", "工程解压后超过 256 MiB。")
        file.seek(0)
        if hashlib.file_digest(file, "sha256").hexdigest() != version:
            abort("stale_project", "工程在读取期间发生变化，请重试。")
    try:
        source = data.decode("utf-8")
        model = decode_project(source).model_dump()
        edit_error = None
        if editing or report_editability:
            from packaging.version import Version

            try:
                raw = json.loads(source)
                if len(raw.get("sheets", [])) != len(model["sheets"]) or Version(raw["version"]).major < 2:
                    abort("migration_required", "请先在 Curve 中另存此旧工程，再使用 AI 编辑。")
                check_preserved(raw, model)
            except InputError as error:
                if not report_editability:
                    raise
                edit_error = error
        return (version, model, edit_error) if report_editability else (version, model)
    except InputError:
        raise
    except (ValueError, KeyError, TypeError) as error:
        abort("invalid_project", f"Curve 无法读取工程（{type(error).__name__}）。")


def check_preserved(raw, normalized):
    """Refuse to edit unknown serialized fields which the native decoder drops."""
    if isinstance(raw, dict) and isinstance(normalized, dict):
        if raw.keys() - normalized.keys():
            abort("unsupported_project_fields", "原生加载器不能保留此工程的部分字段，请先用 Curve 检查。")
        for key in raw:
            check_preserved(raw[key], normalized[key])
    elif isinstance(raw, list) and isinstance(normalized, (list, tuple)):
        if len(raw) != len(normalized):
            abort("migration_required", "请先在 Curve 中确认迁移结果并另存。")
        for item, saved in zip(raw, normalized, strict=True):
            check_preserved(item, saved)
    else:
        from math import isnan

        if isinstance(raw, float) and isinstance(normalized, float) and isnan(raw) and isnan(normalized):
            return
        if raw != normalized or (isinstance(raw, bool) != isinstance(normalized, bool)):
            abort("migration_required", "原生加载会转换此工程的既有字段，请先在 Curve 中检查并另存。")


def verify_source(path, version):
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != version:
            abort("stale_project", "保存前发现源工程已变化，请重新检查工程。")


def section(record):
    return record["graph_settings"]


def advanced(record):
    return bool(section(record).get("extra_settings", {}).get("advanced"))


def graph_list(model):
    plots = {f"plot_{p['id']}": p for p in model["plots"]}
    plots.update({f"multiplot_{p['id']}": p for p in model["multiplots"]})
    return {key: plots[key] for key in model["tab_order"] if key in plots}


def find_graph(model, query):
    graphs = graph_list(model)
    if query is None and len(graphs) == 1:
        key, record = next(iter(graphs.items()))
    elif query in graphs:
        key, record = query, graphs[query]
    else:
        matches = [(key, record) for key, record in graphs.items() if record["name"] == query]
        if len(matches) != 1:
            ids = ", ".join(key for key, _ in matches)
            abort("ambiguous_graph" if ids else "unknown_graph", f"请指定图形 ID。候选：{ids or '无'}。")
        key, record = matches[0]
    if advanced(record):
        abort("unsupported_graph", "柱状图、三维图和组图由 Curve 手动操作。")
    return key, record


def merge_prefix(target, key, changes, *, defaults=None):
    old = {**(defaults or {}), **target.get(key, {})}
    target[key] = {**old, **changes}


def split(changes):
    direct, groups = {}, {}
    for key, value in changes.items():
        prefix, sep, field = key.partition(".")
        if sep:
            groups.setdefault(prefix, {})[field] = value
        else:
            direct[key] = value
    return direct, groups


def font_defaults(record, key):
    style = record.get("curve_style", {})
    return {"family": style.get("font_family", "sans-serif"), "size": style.get("font_size", 14),
            **style.get("text_styles", {}).get(key, {})}


def set_font(record, key, changes):
    styles = record.setdefault("curve_style", {}).setdefault("text_styles", {})
    merge_prefix(styles, key, changes, defaults=font_defaults(record, key))


def plain_text(value):
    from html import escape

    return escape(value).replace("\n", "<br>") if any(c in value for c in "<>&\n") else value


@dataclass
class Target:
    kind: str
    name: str
    fields: dict
    values: dict
    apply: object
    refs: dict | None = None


class Graph:
    def __init__(self, model, key, record, *, identifier=lambda: uuid4().hex):
        self.identifier = identifier
        self.model, self.key, self.record = model, key, record
        self.settings = section(record)
        self.multi = "plots" in record
        self.sources = {p["id"]: p for p in model["plots"]}
        self.sheets = {s["id"]: s for s in model["sheets"]}
        self.targets = {}
        self.raw = []
        self.add_axes()
        self.add_curves()
        self.add_legend()
        self.add_annotations()
        if self.multi:
            self.targets["curve:new"] = Target("curve_create", "新增曲线",
                {"sheet_id": int, "y": str, "x": str,
                 "x_axis": Literal["bottom", "top"], "y_axis": Literal["left", "right"]},
                {}, self.new_curve)
        self.targets["margins"] = Target("margins", "图形边距", MARGINS, {
            **dict.fromkeys(AXES, 20), **self.settings.get("margins", {})},
            lambda changes: merge_prefix(self.settings, "margins", changes))

    def axis_config(self, side):
        from tailor.graph_presentation import axis_defaults

        return {**axis_defaults(), **self.settings.get("axes", {}).get(AXES[side], {})}

    def add_axes(self):
        for side, key in AXES.items():
            cfg = self.axis_config(side)
            holder = self.record if side in {"bottom", "left"} else self.settings
            title_key = key + "_label"
            fields = dict(AXIS, title_offset=ANNOTATION["offset"], factor_offset=ANNOTATION["offset"])
            if not self.multi:
                # Single plots link both horizontal axes to one view and likewise for Y.
                active = self.settings.get("single_sides", {}).get("x" if key in {"x", "top"} else "y",
                                                                  "bottom" if key in {"x", "top"} else "left")
                if side != active:
                    for field in ("min", "max", "log", "inverted"):
                        fields.pop(field)
            if not self.multi and side != active:
                fields.pop("axis_type")
            if cfg.get("break_enabled"):
                for field in ("axis_type", "date_format", "category_custom", "custom_ticks", "tick_text"):
                    fields.pop(field, None)
            if cfg.get("break_enabled") or cfg.get("axis_type", "numeric") != "numeric":
                for field in ("min", "max", "log", "major", "major_count", "minor_count"):
                    fields.pop(field, None)
            values = {**cfg, "min": holder.get(key + "_min"), "max": holder.get(key + "_max"),
                      "title": holder.get(title_key, ""), "line_visible": cfg["visible"] and cfg["line_visible"]}
            for part, offset_key in (("title", key), ("factor", key + "_factor")):
                values[part + "_offset"] = self.settings.get("text_offsets", {}).get(offset_key, [0, 0])
            values = {k: values[k] for k in fields if k in values}
            values.update({f"{scope}_font.{k}": v for scope, spec in (
                ("title", font_defaults(self.record, title_key)),
                ("ticks", font_defaults(self.record, key + "_ticks")),
                ("factor", cfg.get("factor_style", font_defaults(self.record, key + "_ticks"))),
            ) for k, v in spec.items() if f"{scope}_font.{k}" in fields})
            self.targets["axis:" + side] = Target("axis", side, fields, values,
                lambda changes, side=side: self.edit_axis(side, changes))

    def edit_axis(self, side, changes):
        from tailor.axis_display import hide_ticks
        from tailor.graph_presentation import GraphPresentation

        key = AXES[side]
        holder = self.record if side in {"bottom", "left"} else self.settings
        cfg = self.axis_config(side)
        direct, groups = split(changes)
        if direct.get("major") is not None and "major_count" in direct:
            abort("axis_conflict", "主刻度数量与自定义间隔互斥。")
        if "major_count" in direct:
            direct["major"] = None
        if "major" in direct or "major_count" in direct:
            cfg["precision_follow_interval"] = True
        if "minor_count" in direct:
            direct["minor"] = None
        for field in ("min", "max"):
            if field in direct:
                value = direct.pop(field)
                holder[key + "_" + field] = value
                if not self.multi:
                    main = "x" if side in {"bottom", "top"} else "y"
                    self.record[main + "_" + field] = value
                    alternate = "top" if main == "x" else "right"
                    self.settings[alternate + "_" + field] = value
        lo, hi = holder.get(key + "_min"), holder.get(key + "_max")
        log = direct.get("log", cfg["log"])
        if (lo is not None and hi is not None and lo >= hi) or (log and any(v is not None and v <= 0 for v in (lo, hi))):
            abort("invalid_axis_range", "轴范围须递增，对数轴手动边界必须大于零。")
        if "title" in direct:
            holder[key + "_label"] = plain_text(direct.pop("title"))
        offsets = {field: list(direct.pop(field)) for field in ("title_offset", "factor_offset") if field in direct}
        if "line_visible" in direct:
            cfg["visible"] = direct["line_visible"] or cfg["visible"]
        cfg.update(direct)
        if "axis_type" in direct and cfg["axis_type"] != "numeric" and cfg["log"]:
            abort("axis_conflict", "分类和日期坐标轴需要线性比例。")
        if "date_format" in direct and cfg.get("axis_type") != "datetime":
            abort("axis_conflict", "时间格式只适用于日期／时间坐标轴。")
        if "category_custom" in direct:
            if cfg.get("axis_type") != "category":
                abort("axis_conflict", "分类标签只适用于分类坐标轴。")
            cfg["category_custom"] = [plain_text(v) for v in cfg["category_custom"]]
        if "custom_ticks" in direct:
            pairs = cfg["custom_ticks"]
            from math import isfinite

            if (any(not isfinite(v) or (log and v <= 0) for v, _ in pairs)
                    or len({v for v, _ in pairs}) != len(pairs)):
                abort("invalid_ticks", "自定义刻度位置必须有限、互异，对数轴位置须为正数。")
            cfg["custom_ticks"] = [[v, plain_text(label)] for v, label in sorted(pairs)]
        if "tick_text" in direct:
            from math import isfinite
            from tailor.axis_text import token

            try:
                numbers = [float(v) for v in cfg["tick_text"]]
            except ValueError:
                abort("invalid_ticks", "刻度标签键必须是数值。")
            if not all(isfinite(v) and (not log or v > 0) for v in numbers):
                abort("invalid_ticks", "刻度标签位置不合法。")
            cfg["tick_text"] = {**self.axis_config(side).get("tick_text", {}), **{
                token(v): plain_text(label) for v, label in zip(numbers, cfg["tick_text"].values(), strict=True)
            }}
        line = cfg["visible"] and cfg["line_visible"]
        if not line or direct.get("ticks_visible") is False:
            if any(direct.get(k) is True for k in ("ticks_visible", "labels")):
                abort("axis_conflict", "开启刻度需要轴线，开启刻度文字还需要刻度。")
            if not line and direct.get("title_visible") is True:
                abort("axis_conflict", "开启标题需要轴线。")
            # Apply the UI cascade only when this request switches off a parent.
            if direct.get("line_visible") is False or direct.get("ticks_visible") is False:
                hide_ticks(cfg)
            if direct.get("line_visible") is False:
                cfg["title_visible"] = False
        if direct.get("ticks_visible") and not max(cfg["tick_length"], cfg["minor_length"]):
            if "tick_length" in direct or "minor_length" in direct:
                abort("axis_conflict", "显示刻度需要至少一种非零刻度长度。")
            cfg["tick_length"], cfg["minor_length"] = cfg.get("saved_tick_lengths", [5, 3])
        if direct.get("labels") and (not cfg["ticks_visible"] or not max(cfg["tick_length"], cfg["minor_length"])):
            abort("axis_conflict", "请先开启刻度，再开启刻度文字。")
        if any(k in direct for k in ("tick_length", "minor_length")) and not max(cfg["tick_length"], cfg["minor_length"]):
            cfg.update(ticks_visible=False, labels=False)
        elif line and any(k in direct for k in ("tick_length", "minor_length")) and "ticks_visible" not in direct:
            cfg["ticks_visible"] = True
        if "precision" in direct:
            cfg["precision_follow_interval"] = False
        if "tick_angle" in direct:
            cfg["tick_angle_enabled"] = bool(cfg["tick_angle"])
        if "factor_text" in direct:
            cfg["factor_text"] = plain_text(cfg["factor_text"])
        if "factor_side" in direct:
            self.settings.get("text_offsets", {}).pop(key + "_factor", None)
        for field, offset in offsets.items():
            self.settings.setdefault("text_offsets", {})[key if field == "title_offset" else key + "_factor"] = offset
        for group, font in groups.items():
            if group == "factor_font":
                merge_prefix(cfg, "factor_style", font, defaults=font_defaults(self.record, key + "_ticks"))
            else:
                set_font(self.record, key + ("_label" if group == "title_font" else "_ticks"), font)
        GraphPresentation.validate_axis(cfg)
        axes = self.settings.setdefault("axes", {})
        axes[key] = cfg
        if not self.multi and key in {"top", "right"}:
            for field in ("axis_type", "log"):
                if field in direct:
                    axes.setdefault("x" if key == "top" else "y", {})[field] = cfg[field]

    def add_curves(self):
        from tailor.curve_style import CurveStyle

        infos = self.record["plots"] if self.multi else [None]
        for info in infos:
            source = self.sources[info["plot_id"]] if info is not None else self.record
            sheet = self.sheets[source["data_sheet_id"]]
            key = f"plot:{source['id']}:data" if self.multi else "data"
            style = CurveStyle(**((info or {}).get("style") or source["curve_style"])).to_dict()
            if info is not None:
                style["color"] = info["color"]
            sides = {"x_axis": info["x_axis"], "y_axis": info["axis"]} if info else {
                "x_axis": self.settings.get("single_sides", {}).get("x", "bottom"),
                "y_axis": self.settings.get("single_sides", {}).get("y", "left"),
            }
            fields = dict(CURVE, visible=bool, action=Literal["remove"],
                          x_axis=Literal["bottom", "top"], y_axis=Literal["left", "right"])
            caption = sheet["col_names"].get(source["y_col"], source["y_col"])
            columns = list(sheet["data"])
            label = (letters(columns.index(source["y_col"])) + " · " + caption
                     if source["y_col"] in columns else caption)
            self.raw.append((key, source, info, label))
            refs = {"sheet_id": sheet["id"], "x": source["x_col"], "y": source["y_col"],
                    "x_error": source["x_err_col"], "y_error": source["y_err_col"]}
            vals = {k: style[k] for k in CURVE} | sides | {"visible": info["visible"] if info is not None else style["visible"]}
            self.targets["curve:" + key] = Target("curve", label, fields, vals,
                lambda changes, source=source, info=info: self.edit_curve(source, info, changes), refs)
            if source["x_err_col"] or source["y_err_col"]:
                errors = self.settings.get("errors", {}) if info is None else info["errors"]
                self.targets["error:" + key] = Target("error", label, ERROR, {**ERROR_DEFAULTS, **errors},
                    lambda changes, source=source, info=info: self.edit_errors(source, info, changes), refs)
            for fit in source["fit_records"]:
                fid = fit["id"]
                fkey = f"plot:{source['id']}:fit:{fid}" if self.multi else f"fit:{fid}"
                active = source["active_fit_id"] == fid
                if active:
                    fkey = f"plot:{source['id']}:fit" if self.multi else "fit"
                visibility = self.settings.get("extra_settings", {}).get("drawn_visibility", {})
                visible = not fit.get("hidden", False) and visibility.get(fkey) not in {"hidden", "deleted"}
                visible = visible and (info is None or info["visible"])
                values = {"visible": visible, **self.settings.get("curve_overrides", {}).get(fkey, {})}
                values = {k: v for k, v in values.items() if k in CURVE or k == "visible"}
                self.targets[f"fit:{source['id']}:{fid}"] = Target(
                    "fit", fit["name"], dict(CURVE, visible=bool), values,
                    lambda changes, fkey=fkey: self.edit_drawn(fkey, changes),
                    {"source": source["id"], "fit_id": fid, "export_id": f"{source['id']}:{fid}", "stale": fit.get("stale", False)},
                )

    def edit_drawn(self, key, changes):
        visible = changes.pop("visible", None)
        if visible is not None:
            extra = self.settings.setdefault("extra_settings", {})
            extra.setdefault("drawn_visibility", {})[key] = "visible" if visible else "hidden"
        if changes:
            merge_prefix(self.settings.setdefault("curve_overrides", {}), key, changes)

    def new_curve(self, changes):
        from tailor.curve_style import CurveStyle
        from tailor.project_models import Plot, MultiPlotInfo

        if "y" not in changes:
            abort("invalid_curve", "新增曲线需要 Y 列 ID。")
        selected_sheet = changes.get("sheet_id")
        if selected_sheet is None and len(self.sheets) == 1:
            selected_sheet = next(iter(self.sheets))
        sheet = self.sheets.get(selected_sheet)
        if not sheet:
            abort("invalid_curve", "请指定工作表 ID。")
        y = changes["y"]
        data = sheet["data"]
        if y not in data:
            abort("invalid_curve", "找不到 Y 列 ID。")
        existing = [src for _, src, _, _ in self.raw if src["data_sheet_id"] == selected_sheet]
        if any(src["y_col"] == y for src in existing):
            abort("invalid_curve", "此列已在当前图中，请使用恢复隐藏。")
        xs = {src["x_col"] for src in existing}
        x = changes.get("x")
        if x is None:
            if len(xs) != 1:
                abort("ambiguous_column", "请明确指定 X 列 ID。")
            x = next(iter(xs))
        if x not in data or x == y:
            abort("invalid_curve", "X 列必须存在且与 Y 列不同。")
        if any(src["data_sheet_id"] == selected_sheet and src["y_col"] == y and src["x_col"] != x
               for src in self.model["plots"]):
            abort("invalid_curve", "同一个 Y 列不能同时绑定不同 X 列。")
        from tailor.series_colors import PALETTE
        used = {info["color"].lower() for info in self.record["plots"]}
        color = next((c for c in PALETTE if c.lower() not in used), PALETTE[len(used) % len(PALETTE)])
        identifier = self.model["plot_num"] + 1
        base_style = self.raw[0][2].get("style") or self.raw[0][1]["curve_style"]
        style = CurveStyle(**{**base_style, "color": color, "visible": True}).to_dict()
        source = Plot(name=sheet["col_names"].get(y, y), id=identifier, data_sheet_id=selected_sheet,
                      x_col=x, y_col=y, x_err_col=None, y_err_col=None,
                      x_label=sheet["col_names"].get(x, x), y_label=sheet["col_names"].get(y, y),
                      x_min=None, x_max=None, y_min=None, y_max=None,
                      modelexpression="", parameters=[], fit_domain=(float("-inf"), float("inf")), use_fit_domain=False,
                      best_fit=False, show_initial_fit=False, draw_curve_option=1, curve_style=style)
        self.model["plot_num"] = identifier
        self.model["plots"].append(source.model_dump())
        self.record["plots"].append(MultiPlotInfo(
            plot_id=identifier, label=source.name, color=color, style=style,
            axis=changes.get("y_axis", "left"), x_axis=changes.get("x_axis", "bottom"),
        ).model_dump())
        return f"curve:plot:{identifier}:data"

    def edit_curve(self, source, info, changes):
        from tailor.curve_style import CurveStyle

        if changes.pop("action", None) == "remove":
            if changes:
                abort("curve_conflict", "仅从图内移除时请单独指定操作。")
            ids = self.settings.setdefault("extra_settings", {}).setdefault("deleted_curves", [])
            if source["id"] not in ids:
                ids.append(source["id"])
            changes["visible"] = False
        visible = changes.pop("visible", None)
        if visible and source["id"] in self.settings.get("extra_settings", {}).get("deleted_curves", []):
            abort("curve_conflict", "此曲线已从图内移除，不是隐藏项。")
        x_side, y_side = changes.pop("x_axis", None), changes.pop("y_axis", None)
        if changes:
            current = dict((info or {}).get("style") or source["curve_style"])
            if info is not None:
                current["color"] = info["color"]
            spec = CurveStyle(**{**current, **changes}).to_dict()
            if info is None:
                source["curve_style"] = spec
            else:
                info["style"] = spec
                if "color" in changes:
                    info["color"] = spec["color"]
        if info is not None:
            if visible is not None:
                info["visible"] = visible
            for field, side in (("x_axis", x_side), ("axis", y_side)):
                if side is not None:
                    info[field] = side
        else:
            if visible is not None:
                source["curve_style"]["visible"] = visible
            if x_side is not None or y_side is not None:
                sides = self.settings.setdefault("single_sides", {"x": "bottom", "y": "left"})
                for dimension, new in (("x", x_side), ("y", y_side)):
                    if new is not None:
                        sides[dimension] = new

    def edit_errors(self, source, info, changes):
        for key in ("x", "y"):
            if changes.get(key + "_visible") and not source[key + "_err_col"]:
                abort("missing_error_column", f"未绑定 {key.upper()} 误差列。")
        if info is None:
            merge_prefix(self.settings, "errors", changes)
        else:
            info["errors"].update(changes)

    def add_legend(self):
        stored = self.settings.get("legend", {})
        vals = {**LEGEND_DEFAULTS, **stored}
        vals.update({f"font.{k}": v for k, v in font_defaults(self.record, "legend").items()})
        for part in ("border", "background"):
            vals.update({f"{part}.{k}": v for k, v in stored.get(part + "_style", {}).items()})
        vals["visible"] = vals["visible"] and self.record.get("legend_visible", True)
        fields = dict(LEGEND, action=Literal["add_row"], row_text=ROW["text"], offset=ANNOTATION["offset"])
        self.targets["legend"] = Target("legend", "图例", fields,
            {k: v for k, v in vals.items() if k in LEGEND}, self.edit_legend)
        rows = {key: src["legend_label"] or self.sheets[src["data_sheet_id"]]["col_names"].get(src["y_col"], label)
                for key, src, _, label in self.raw}
        for _, source, _, _ in self.raw:
            for fit in source["fit_records"]:
                active = source["active_fit_id"] == fit["id"]
                key = (f"plot:{source['id']}:fit" if self.multi else "fit")
                if not active:
                    key += f":{fit['id']}"
                rows[key] = fit["name"]
        for key in ("entries", "samples", "matches"):
            rows.update({row: rows.get(row, row) for row in stored.get(key, {})})
        for key in ("hidden_entries", "deleted_entries", "entry_order"):
            rows.update({row: rows.get(row, row) for row in stored.get(key, []) if row})
        for record in stored.get("custom_entries", []):
            rows[record["key"]] = record["text"]
        for key, title in rows.items():
            entry = stored.get("entries", {}).get(key, {})
            text = entry.get("text", title)
            values = {"text": text, "visible": key not in stored.get("hidden_entries", []) and key not in stored.get("deleted_entries", []),
                      **{f"font.{k}": v for k, v in entry.get("style", {}).items() if f"font.{k}" in ROW},
                      **{f"sample.{k}": v for k, v in stored.get("samples", {}).get(key, {}).items() if f"sample.{k}" in ROW}}
            self.targets["legend-row:" + key] = Target("legend_row", text, ROW, values,
                lambda changes, key=key: self.edit_row(key, changes))

    def edit_legend(self, changes):
        legend = self.settings.setdefault("legend", {})
        direct, groups = split(changes)
        if direct.pop("action", None):
            key = "custom:" + self.identifier()
            legend.setdefault("custom_entries", []).append({"key": key, "text": plain_text(direct.pop("row_text", "新图例"))})
            legend.setdefault("entry_order", []).append(key)
        if "row_text" in direct:
            abort("legend_conflict", "row_text 需与 add_row 一起使用。")
        if "position" in direct:
            pos = direct["position"]
            direct["position"] = POSITIONS[pos] if isinstance(pos, str) else list(pos)
        if "offset" in direct:
            if "position" in direct:
                abort("legend_conflict", "position 与 offset 互斥。")
            direct["position"] = list(direct.pop("offset"))
        legend.update(direct)
        if "visible" in direct and not self.multi:
            self.record["legend_visible"] = direct["visible"]
        for key, value in groups.items():
            if key == "font":
                set_font(self.record, "legend", value)
            else:
                merge_prefix(legend, key + "_style", value)

    def edit_row(self, key, changes):
        legend = self.settings.setdefault("legend", {})
        direct, groups = split(changes)
        action = direct.pop("action", None)
        if action == "delete":
            if direct or groups:
                abort("legend_conflict", "删除图例行时请单独指定该操作。")
            if key.startswith("custom:"):
                legend["custom_entries"] = [r for r in legend.get("custom_entries", []) if r["key"] != key]
            else:
                deleted = legend.setdefault("deleted_entries", [])
                if key not in deleted:
                    deleted.append(key)
            return
        if action == "match":
            matched = direct.pop("match", None)
            if not key.startswith("custom:") or ("legend-row:" + str(matched)) not in self.targets or str(matched).startswith("custom:"):
                abort("legend_conflict", "请将自定义图例行匹配到当前图的数据或拟合曲线键。")
            legend.setdefault("matches", {})[key] = matched
            legend.get("entries", {}).get(key, {}).pop("text", None)
            legend.get("samples", {}).pop(key, None)
        if "match" in direct:
            abort("legend_conflict", "match 需与 action=match 一起使用。")
        if "visible" in direct:
            hidden = legend.setdefault("hidden_entries", [])
            if direct.pop("visible"):
                if key in hidden:
                    hidden.remove(key)
                if key in legend.get("deleted_entries", []):
                    abort("legend_conflict", "该图例行已删除，不能作为隐藏项恢复。")
            elif key not in hidden:
                hidden.append(key)
        if "order" in direct:
            order = legend.setdefault("entry_order", [])
            for target in self.targets:
                if target.startswith("legend-row:") and target[11:] not in order:
                    order.append(target[11:])
            order.remove(key)
            order.insert(direct.pop("order"), key)
        if direct or "font" in groups:
            entry = legend.setdefault("entries", {}).setdefault(key, {})
            if "text" in direct:
                entry["text"] = plain_text(direct["text"])
            if "font" in groups:
                merge_prefix(entry, "style", groups["font"])
        if "sample" in groups:
            merge_prefix(legend.setdefault("samples", {}), key, groups["sample"])

    def add_annotations(self):
        records = self.record["annotations"]
        creation = {**ANNOTATION, "kind": Literal["text", "line", "hline", "vline", "arrow", "double_arrow", "rectangle", "ellipse"]}
        for name in ("action", "order", "offset"):
            creation.pop(name)
        self.targets["annotation:new"] = Target("annotation_create", "新增标注", creation, {}, self.new_annotation)
        for record in records:
            fields = dict(ANNOTATION)
            if record["kind"] != "text":
                fields = {k: v for k, v in fields.items() if not k.startswith("font.") and k != "text"}
            if record["kind"] == "image":
                fields = {k: ANNOTATION[k] for k in ("anchor", "points", "visible", "locked")}
                fields["aspect_locked"] = bool
            fields.pop("offset", None)
            values = {k: v for k, v in record.items() if k in fields}
            self.targets["annotation:" + record["id"]] = Target(
                "annotation", record["kind"], fields, values,
                lambda changes, record=record: self.edit_annotation(record, changes))

    def new_annotation(self, changes):
        if not {"kind", "anchor", "points"} <= changes.keys():
            abort("invalid_annotation", "新增标注需指定 kind、anchor 和 points。")
        if len(self.record["annotations"]) >= 500:
            abort("invalid_annotation", "每图最多 500 个标注。")
        record = {"id": self.identifier(), "kind": changes.pop("kind"), "anchor": "left", "points": [0, 0, 0, 0],
                  "text": "文字", "color": "#202020", "fill": "", "width": 1.5, "size": 14,
                  "family": "sans-serif", "bold": False, "visible": True, "locked": False,
                  "rotation": 0, "linestyle": "solid"}
        self.record["annotations"].append(record)
        self.edit_annotation(record, changes)
        return "annotation:" + record["id"]

    def edit_annotation(self, record, changes):
        from tailor.annotation_validation import validate_annotation

        records = self.record["annotations"]
        direct, groups = split(changes)
        action = direct.pop("action", None)
        if record["locked"] and direct.get("locked", True) and (action or groups or set(direct) - {"visible", "locked"}):
            abort("locked_annotation", "请先解锁标注。")
        if action == "delete":
            if direct or groups:
                abort("invalid_annotation", "删除标注时请单独指定该操作。")
            records.remove(record)
            self.record.get("curve_style", {}).get("text_styles", {}).pop("annotation:" + record["id"], None)
            self.settings.get("curve_overrides", {}).pop("annotation:" + record["id"], None)
            return
        if action == "duplicate":
            if len(records) >= 500:
                abort("invalid_annotation", "每图最多 500 个标注。")
            old_key = "annotation:" + record["id"]
            record = {**copy.deepcopy(record), "id": self.identifier()}
            records.append(record)
            new_key = "annotation:" + record["id"]
            for styles in (self.record.get("curve_style", {}).get("text_styles", {}),
                           self.settings.get("curve_overrides", {})):
                if old_key in styles:
                    styles[new_key] = copy.deepcopy(styles[old_key])
        order = direct.pop("order", None)
        if "anchor" in direct and direct["anchor"] != record["anchor"] and "points" not in direct:
            abort("invalid_annotation", "更换锚点时请同时指定新坐标。")
        if "points" in direct:
            direct["points"] = list(direct["points"])
        if "text" in direct:
            direct["text"] = plain_text(direct["text"])
        if "font" in groups:
            if record["kind"] != "text":
                abort("invalid_annotation", "只有文字标注支持字体。")
            set_font(self.record, "annotation:" + record["id"], groups["font"])
            direct.update({k: v for k, v in groups["font"].items() if k in {"family","size","bold","color"}})
        record.update(direct)
        validate_annotation(record)
        if record["anchor"] != "canvas" and ({"points", "anchor"} & direct.keys()):
            if record["anchor"] == "right":
                present = (any(info["axis"] == "right" for info in self.record["plots"]) if self.multi
                           else self.settings.get("single_sides", {}).get("y") == "right")
                if not present:
                    abort("invalid_annotation", "当前图没有右轴曲线。")
            for index, side, ignored in ((0, "bottom", "hline"),
                    (1, "right" if record["anchor"] == "right" else "left", "vline")):
                if record["kind"] != ignored and self.axis_config(side)["log"] and any(
                    p <= 0 for p in record["points"][index::2]
                ):
                    abort("invalid_annotation", "对数轴上的标注坐标必须大于零。")
        if order is not None:
            records.remove(record)
            records.insert(order, record)
        if action == "duplicate":
            return "annotation:" + record["id"]

    def resolve(self, query):
        if query == "all_curves":
            return ["curve:" + key for key, *_ in self.raw]
        if query in self.targets:
            return [query]
        if query.startswith("curve#") and query[6:].isdigit():
            index = int(query[6:]) - 1
            if 0 <= index < len(self.raw):
                return ["curve:" + self.raw[index][0]]
        matches = [key for key, target in self.targets.items() if target.kind == "curve" and target.name == query]
        if len(matches) == 1:
            return matches
        abort("ambiguous_target" if matches else "unknown_target",
              f"请指定对象 ID。候选：{', '.join(matches) or '无'}。")

    def apply(self, patches):
        pending = {}
        additions = []
        for patch in patches:
            for query in patch.targets:
                for key in self.resolve(query):
                    fields = (dict(AXIS, title_offset=ANNOTATION["offset"], factor_offset=ANNOTATION["offset"])
                              if key.startswith("axis:") else self.targets[key].fields)
                    changes = validate(fields, patch.changes)
                    if key in {"annotation:new", "curve:new"} or (key == "legend" and changes.get("action") == "add_row"):
                        additions.append((key, changes))
                    else:
                        pending.setdefault(key, {}).update(changes)
        summary = []
        changeset = [*pending.items(), *additions]
        # Axis settings are validated against the final curve assignment.
        changeset.sort(key=lambda entry: 0 if entry[0].startswith("curve:") else 1)
        for key, changes in changeset:
            target = self.targets[key]
            if key.startswith("axis:"):
                self.add_axes()
                if changes.keys() - self.targets[key].fields.keys():
                    abort("axis_conflict", "该轴范围或比例跟随当前曲线所属轴，请编辑所属轴。")
            new_key = target.apply(dict(changes))
            summary.append({"id": new_key or key, "changes": {
                k: {"old": target.values.get(k), "requested": v} for k, v in changes.items()
            }})
        after = Graph(self.model, self.key, self.record)
        for entry in summary:
            current = after.targets.get(entry["id"])
            for field, delta in entry["changes"].items():
                if current and field in current.values:
                    delta["new"] = current.values[field]
        return summary


def inspect_model(model, version, graph, target, offset, limit):
    result = {"ok": True, "version": version}
    if graph is None:
        graphs = graph_list(model)
        result["graphs"] = [{"id": key, "name": p["name"], "editable": not advanced(p)}
                            for key, p in list(graphs.items())[offset:offset + limit]]
        result["graph_count"] = len(graphs)
        result["sheets"] = [{
            "id": s["id"], "name": s["name"], "column_count": len(s["data"]),
            "columns": [{"id": k, "letter": letters(i), "name": s["col_names"].get(k, k)}
                        for i, k in enumerate(s["data"]) if offset <= i < offset + limit]
        } for s in model["sheets"][:limit]]
        return result
    key, record = find_graph(model, graph)
    adapter = Graph(model, key, record)
    resolved = adapter.resolve(target) if target else list(adapter.targets)
    keys = resolved[offset:offset + limit]
    compact = {"visible", "x_axis", "y_axis", "color", "min", "max", "mode", "log"}
    result.update(graph=key, name=record["name"], object_count=len(adapter.targets),
                  has_inset=any(item.get("enabled") for item in
                                section(record).get("extra_settings", {}).get("insets", []))
                  or bool(section(record).get("extra_settings", {}).get("inset", {}).get("enabled")),
                  has_break=any(axis.get("break_enabled") for axis in section(record).get("axes", {}).values()),
                  objects=[{"id": k, "kind": adapter.targets[k].kind, "name": adapter.targets[k].name,
                            "references": adapter.targets[k].refs,
                            "values": {key: value for key, value in adapter.targets[k].values.items()
                                       if target or key in compact},
                            **({"fields": describe(adapter.targets[k].fields)} if target else {})} for k in keys])
    return result


def verify_axis_rendering(owner, graph_id, summary, *, document=None):
    import math

    import numpy as np

    from tailor.axis_tick_policy import available_tick_counts
    from tailor.multiplot_tab import MultiPlotTab
    from tailor.plot_tab import PlotTab

    kind, _, identifier = graph_id.partition("_")
    expected = MultiPlotTab if kind == "multiplot" else PlotTab
    tabs = owner.ui.tabWidget
    doc = document or next((tabs.widget(i) for i in range(tabs.count())
                if isinstance(tabs.widget(i), expected) and tabs.widget(i).id == int(identifier)), None)
    if doc is None or getattr(doc, "_inspector_error", None):
        abort("verify_failed", "Curve 无法重开已编辑的图形。")
    native = doc.presentation
    try:
        limits = doc.all_limits() if native.multi else native.single_limits()
    except ValueError as error:
        abort("invalid_axis_range", str(error))
    for entry in summary:
        if not entry["id"].startswith("axis:"):
            continue
        side = entry["id"].split(":")[1]
        key = AXES[side]
        cfg = native.axes[key]
        fields = entry["changes"]
        horizontal = key in {"x", "top"}
        if native.multi:
            low, high = limits[key]
            values = [doc.source_values(src)[0 if horizontal else 1]
                      for src, info in doc.model._plots.items() if info.visible
                      and (info.x_axis if horizontal else info.axis) == side]
        else:
            low, high = limits[:2] if horizontal else limits[2:]
            values = [doc.model.get_data()[0 if horizontal else 1]]
        if fields.get("log", {}).get("requested") is True and values and not any(
            np.any(np.isfinite(v) & (v > 0)) for v in values
        ):
            abort("invalid_axis_range", "该对数轴没有可显示的正数数据。")
        if "major_count" in fields and not cfg["log"] and cfg.get("major") is None:
            requested = fields["major_count"]["requested"]
            counts = available_tick_counts(low, high)
            if counts and requested not in counts:
                abort("unreachable_tick_count", f"当前轴范围可选的主刻度数量：{', '.join(map(str, counts))}。")
        if fields.get("major", {}).get("requested"):
            span = math.log10(high) - math.log10(low) if cfg["log"] else high - low
            if span / cfg["major"] > 500:
                abort("tick_density", "自定义主刻度间隔过小，超过现有刻度密度上限。")
        if "major_count" in fields or "major" in fields:
            axis = doc.ui.plot_widget.getPlotItem().getAxis(side)
            box = axis.linkedView() or doc.ui.plot_widget.getViewBox()
            bounds = box.viewRange()[0 if horizontal else 1]
            ticks = axis.tickValues(*bounds, axis.width() if horizontal else axis.height())
            entry["actual_major_count"] = len(ticks[0][1]) if ticks else 0


def work(payload, scratch, timings):
    from time import monotonic

    from tailor.ai.project_worker import prepare_application, wait_for_graphs

    source = input_path(payload["source"], None if payload["input_dirs"] is None else tuple(map(Path, payload["input_dirs"])),
                        formats={".cur"})
    action = payload["operation"]
    started = monotonic()
    version, model = read_model(source, payload.get("version"), editing=action != "export")
    timings["load_ms"] = (monotonic() - started) * 1000
    app = prepare_application(scratch, desktop_defaults=False)
    if action in {"fit", "process", "analysis_overlay"}:
        from tailor.ai.analysis_work import run

        return run(payload, scratch, source, version, model, app, timings)

    if action == "export":
        from tailor.ai.edit_export import export
        return export(model, source, app, {**payload, "source_version": version}, timings)

    if action == "preview":
        from tailor.ai.analysis_work import select_doc
        from tailor.ai.visual_audit import capture_preview
        from tailor.physicsplot_desktop import PhysicsPlotWindow
        from tailor.project_files import load_project_from_model
        from tailor.project_models import Project

        started = monotonic()
        owner = PhysicsPlotWindow()
        owner.clear_all(False)
        owner.host.resize(1100, 760)
        owner.host.show()
        load_project_from_model(owner, Project.model_validate(model))
        wait_for_graphs(app, owner)
        graph_key, _ = find_graph(model, payload.get("graph"))
        doc = select_doc(owner, graph_key)
        app.processEvents()
        app.processEvents()
        result = capture_preview(
            doc,
            version,
            preset=payload.get("preset", "standard"),
            max_width=payload.get("max_width"),
            max_height=payload.get("max_height"),
            include_image=payload.get("include_image", True),
        )
        timings["preview_ms"] = (monotonic() - started) * 1000
        return {"ok": True, **result}

    from tailor.physicsplot_desktop import PhysicsPlotWindow
    from tailor.project_files import load_project_from_model
    from tailor.project_models import Project

    started = monotonic()
    owner = PhysicsPlotWindow()
    owner.clear_all(False)
    owner.host.resize(1280, 850)
    owner.host.show()
    load_project_from_model(owner, Project.model_validate(model))
    wait_for_graphs(app, owner)
    for graph, changes in payload.get("axis_checks", {}).items():
        verify_axis_rendering(owner, graph, changes)
    timings["verify_ms"] = (monotonic() - started) * 1000
    return {"ok": True, "verified_reopen": True, "version": version}
