"""Native drawing formats and scientific palettes shared by UI templates and AI tools."""

from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import json
from pathlib import Path
from uuid import uuid4

from PySide6 import QtCore

RESOURCES = Path(__file__).parent / "resources" / "drawing-templates"
LIMIT = 4
AXES = ("x", "y", "top", "right")
CURVE_FIELDS = ("color", "line_width", "line_style", "opacity", "cap", "join",
                "marker", "marker_size", "marker_fill", "fill_color")
AXIS_FIELDS = {
    "axes": ("color", "axis_width", "line_visible", "ticks_visible", "labels", "title_visible"),
    "ticks": ("direction", "tick_length", "minor_length"),
    "grid": ("grid", "minor_grid", "grid_color", "grid_width", "grid_style", "grid_opacity"),
}
LEGEND_FIELDS = ("columns", "spacing", "position", "border", "background",
                 "border_style", "background_style")
FONT_FIELDS = ("family", "size", "color", "bold", "italic", "underline")


@lru_cache(maxsize=1)
def builtins():
    return json.loads((RESOURCES / "presets.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def palettes():
    path = RESOURCES / "palettes.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def custom_store():
    return QtCore.QSettings("PhysicsPlot", "DrawingTemplates")


def custom_templates():
    try:
        entries = json.loads(custom_store().value("custom", "[]", type=str))
        if isinstance(entries, list):
            return [item for item in entries if isinstance(item, dict)
                    and {"id", "name", "curves", "fonts", "axes", "legend", "margins"} <= item.keys()][:LIMIT]
    except (TypeError, ValueError):
        pass
    return []


def templates():
    return [*builtins(), *custom_templates()]


def find_theme(identifier):
    """Resolve a built-in or custom theme by id, semantic key, or Chinese name."""
    if not identifier or not isinstance(identifier, str):
        return None
    needle = identifier.strip().casefold()
    for item in templates():
        candidates = (
            str(item.get("id", "")).casefold(),
            str(item.get("key", "")).casefold(),
            str(item.get("name", "")).casefold(),
        )
        if needle in candidates:
            return item
    return None


def find_palette(identifier):
    """Resolve a built-in scientific palette by id or name."""
    if not identifier or not isinstance(identifier, str):
        return None
    needle = identifier.strip().casefold()
    for item in palettes():
        if needle in (str(item.get("id", "")).casefold(), str(item.get("name", "")).casefold()):
            return item
    return None


def list_themes_catalog(*, include_palettes=True):
    """Return compact machine-readable metadata for MCP and ACP discovery."""
    themes = [
        {
            "id": item["id"],
            "key": item.get("key", item["id"]),
            "name": item["name"],
            "category": item.get("category", "custom" if str(item["id"]).startswith("custom-") else "builtin"),
            "background": item.get("background", "light"),
            "despine": bool(item.get("despine", False)),
            "palette": item.get("palette", ""),
            "description": item.get("description", ""),
            "colors": [c.get("color") for c in item.get("curves", [])[:6] if c.get("color")],
        }
        for item in templates()
    ]
    result = {"themes": themes}
    if include_palettes:
        result["palettes"] = [
            {
                "id": p["id"],
                "name": p["name"],
                "kind": p.get("kind", "categorical"),
                "description": p.get("description", ""),
                "colors": list(p.get("colors", [])),
            }
            for p in palettes()
        ]
    return result


def selected():
    from tailor.graph_defaults import settings

    key = settings().value("drawing_template", "", type=str)
    if key:
        choices = custom_templates() if key.startswith("custom-") else builtins()
        return next((item for item in choices if item["id"] == key or item.get("key") == key), None)
    return None


def subset(data, fields):
    return {key: deepcopy(data[key]) for key in fields if key in data}


def merge_fields(target, patch):
    for key, value in patch.items():
        if isinstance(value, dict):
            target[key] = {**target.get(key, {}), **deepcopy(value)}
        else:
            target[key] = deepcopy(value)


def curve_patch(template, index):
    curves = template["curves"]
    return subset(curves[index % len(curves)], CURVE_FIELDS) if curves else {}


def for_new_series(style, index, *, template=None):
    if template is None:
        template = selected()
    if template is not None and index and len(template["curves"]) > 1:
        return replace(style, **curve_patch(template, index))
    return style


def set_defaults(template):
    from tailor.graph_defaults import read, settings

    first = curve_patch(template, 0)
    existing_fonts = (read("fonts") or {}).get("text_styles", {})
    fonts = {key: {**existing_fonts.get(key, {}), **font}
             for key, font in template["fonts"].items()}
    changes = {
        "curve": first,
        "fonts": {"text_styles": fonts},
        "margins": template["margins"],
        "legend": subset(template["legend"], LEGEND_FIELDS),
    }
    for group, fields in AXIS_FIELDS.items():
        changes[group] = {key: subset(axis, fields) for key, axis in template["axes"].items()}
    for axis, values in (read("axes") or {}).items():
        lengths = values.get("saved_tick_lengths")
        if lengths is not None and axis in changes["ticks"]:
            ticks = changes["ticks"][axis]
            changes["axes"][axis]["saved_tick_lengths"] = [
                ticks.get(key, previous) for key, previous in zip(("tick_length", "minor_length"), lengths)
            ]
    store = settings()
    for group, patch in changes.items():
        values = read(group) or {}
        merge_fields(values, patch)
        store.setValue(group, json.dumps(values, ensure_ascii=False))
    store.setValue("drawing_template", template["id"])
    store.setValue("drawing_background", template.get("background") or "")
    store.sync()


def remove_custom(template):
    from tailor.graph_defaults import settings

    custom_store().setValue("custom", json.dumps(
        [item for item in custom_templates() if item["id"] != template["id"]], ensure_ascii=False))
    store = settings()
    if store.value("drawing_template") == template["id"]:
        store.remove("drawing_template")
        store.sync()


def capture_custom(name, doc):
    from tailor import graph_defaults as defaults
    from tailor.graph_presentation import axis_defaults

    entries = custom_templates()
    if len(entries) >= LIMIT:
        return
    if doc is None:
        style = defaults.new_style()
        curves = [subset(style.to_dict(), CURVE_FIELDS)]
        axes = {
            axis: {**axis_defaults(axis), **{key: val for group in AXIS_FIELDS
                   for key, val in (defaults.read(group) or {}).get(axis, {}).items()}}
            for axis in AXES
        }
        legend = defaults.read("legend") or {}
        margins = defaults.read("margins") or dict.fromkeys(("top", "right", "bottom", "left"), 20)
        background = defaults.settings().value("drawing_background", "", type=str)
        annotations = []
    else:
        style = doc.curve_style
        pres = doc.presentation
        curves = [subset(style.to_dict(), CURVE_FIELDS)]
        if pres.multi and doc.model._plots:
            curves = [subset({**(info.style or source.curve_style.to_dict()), "color": info.color}, CURVE_FIELDS)
                      for source, info in doc.model._plots.items()]
        axes, legend, margins = pres.axes, pres.legend, pres.margins
        background = pres.extra_settings.get("drawing_background", "")
        annotations = getattr(getattr(doc, "annotations", None), "records", [])
    if background not in {"light", "dark"}:
        from tailor.appearance import manager

        background = "dark" if manager().dark(True) else "light"
    keys = ["legend", "annotation:default", *(f"{axis}_{part}" for axis in AXES for part in ("label", "ticks"))]
    fonts = {key: {"family": style.font_family, "size": style.font_size,
                   **subset(style.text_styles.get(key, {}), FONT_FIELDS)} for key in keys}
    note = next((item for item in annotations if item["kind"] == "text"), None)
    if note is not None:
        fonts["annotation:default"].update(subset(note, FONT_FIELDS))
        fonts["annotation:default"].update(subset(style.text_styles.get("annotation:" + note["id"], {}), FONT_FIELDS))
        fonts["annotation:default"]["size"] = min(fonts["annotation:default"]["size"], 48)
    axes = {key: {**cfg, **(dict(zip(("tick_length", "minor_length"), cfg["saved_tick_lengths"]))
            if not cfg.get("ticks_visible") and "saved_tick_lengths" in cfg else {})}
            for key, cfg in axes.items()}
    record = {
        "id": "custom-" + uuid4().hex, "name": name, "description": "自定义模板",
        "curves": curves, "fonts": fonts, "margins": deepcopy(margins),
        "axes": {key: subset(cfg, sum(AXIS_FIELDS.values(), ())) for key, cfg in axes.items()},
        "legend": subset(legend, LEGEND_FIELDS), "background": background,
    }
    entries.append(record)
    custom_store().setValue("custom", json.dumps(entries, ensure_ascii=False))
    return record


def instruction(template):
    if template.get("prompt"):
        return template["prompt"]
    names = {"legend": "图例", "annotation:default": "已有标注",
             "x_label": "下 X 轴标题", "x_ticks": "下 X 刻度",
             "y_label": "左 Y 轴标题", "y_ticks": "左 Y 刻度",
             "right_label": "右 Y 轴标题", "right_ticks": "右 Y 刻度",
             "top_label": "上 X 轴标题", "top_ticks": "上 X 刻度"}
    fonts = "；".join(f'{names[key]}用 {font["family"]}、{font["size"]:g} pt'
                   f'、{font.get("color", "#202020")}、{"粗体" if font.get("bold") else "常规字重"}'
                   for key, font in template["fonts"].items())
    curves = "；".join(f'第 {index} 条用 {curve["color"]}、{curve["line_width"]:g} px'
                     f'、线型 {curve["line_style"]}' for index, curve in enumerate(template["curves"], 1))
    margins = template["margins"]
    grid = "、".join(key for key, cfg in template["axes"].items() if cfg.get("grid")) or "无"
    minor = "、".join(key for key, cfg in template["axes"].items() if cfg.get("minor_grid")) or "无"
    return (f'请用 Curve 应用「{template["name"]}」优化当前图。\n'
            f'{fonts}。\n{curves}。\n'
            f'边距按上、右、下、左设为 {", ".join(str(margins.get(k, 20)) for k in ("top","right","bottom","left"))} px。'
            f'主网格开启的轴为{grid}，次网格开启的轴为{minor}。图例用 {template["legend"].get("columns", 1)} 列。'
            '保留数据、绘制方式、轴范围、刻度位置、拟合结果和文字内容。只在我明确要求时保存或导出。')


def apply_theme_to_record(record, template, *, source_styles=None, drawn_keys=()):
    """Apply a theme record onto a serializable plot/multiplot dict (shared by Live & Headless)."""
    style = record.setdefault("curve_style", {})
    text_styles = style.setdefault("text_styles", {})
    settings = record.setdefault("graph_settings", {})
    extra = settings.setdefault("extra_settings", {})
    fonts = deepcopy(template["fonts"])
    note = fonts.get("annotation:default", {})
    for item in record.get("annotations", ()):
        if item.get("kind") == "text" and note:
            item.update(subset(note, ("family", "size", "color", "bold")))
            fonts["annotation:" + item["id"]] = note
        elif item.get("kind") in {"hline", "vline"} and template.get("guide"):
            item.update(template["guide"])
    base_family = style.get("font_family", "Helvetica Neue")
    base_size = style.get("font_size", 12)
    for key, font in fonts.items():
        text_styles[key] = {
            "family": base_family, "size": base_size,
            **text_styles.get(key, {}), **font,
        }
    deleted = set(extra.get("deleted_curves", ()))
    if "plots" in record:
        styles_by_id = source_styles or {}
        visible_idx = 0
        for info in record["plots"]:
            if info.get("plot_id") in deleted:
                continue
            patch = curve_patch(template, visible_idx)
            visible_idx += 1
            base = info.get("style") or styles_by_id.get(info.get("plot_id"), {})
            info["style"] = {**base, **patch}
            if "color" in info["style"]:
                info["color"] = info["style"]["color"]
    else:
        style.update(curve_patch(template, 0))
    overrides = settings.setdefault("curve_overrides", {})
    fit_keys = [
        key for key in dict.fromkeys([*overrides, *drawn_keys])
        if key.startswith(("fit", "trend:")) or ":fit" in key
    ]
    curve_offset = len(record.get("plots", [])) + 1
    for index, key in enumerate(fit_keys):
        patch = subset(
            curve_patch(template, index + curve_offset),
            ("color", "line_width", "line_style", "opacity", "cap", "join"),
        )
        if patch:
            overrides.setdefault(key, {}).update(patch)
    axes_cfg = settings.setdefault("axes", {})
    for axis, values in template["axes"].items():
        cfg = axes_cfg.setdefault(axis, {})
        patch = deepcopy(values)
        # Preserve explicitly disabled ticks lengths when ticks_visible stays False.
        target_ticks_visible = patch.get("ticks_visible", cfg.get("ticks_visible", True))
        if not target_ticks_visible:
            lengths = cfg.get("saved_tick_lengths", [cfg.get("tick_length", 5.0), cfg.get("minor_length", 3.0)])
            cfg["saved_tick_lengths"] = [
                patch.pop(name, old) for name, old in zip(("tick_length", "minor_length"), lengths)
            ]
        cfg.update(patch)
    settings.setdefault("margins", {}).update(template["margins"])
    legend = settings.setdefault("legend", {})
    merge_fields(legend, subset(template["legend"], LEGEND_FIELDS))
    for item in legend.get("entries", {}).values():
        if "style" in item:
            item["style"].update(fonts.get("legend", {}))
    extra["drawing_background"] = template.get("background") or ""
    extra["drawing_theme_key"] = template.get("key") or template.get("id") or ""
    return record


def apply_palette_to_record(record, palette, *, source_styles=None, focus_index=None):
    """Apply a scientific color palette to visible curves without altering typography or axes."""
    colors = list(palette.get("colors", ()))
    if not colors:
        return record
    settings = record.setdefault("graph_settings", {})
    extra = settings.setdefault("extra_settings", {})
    deleted = set(extra.get("deleted_curves", ()))

    def pick_color(idx, total):
        if focus_index is not None and 0 <= focus_index < total:
            if idx == focus_index:
                return colors[0]
            muted = colors[1:] or colors
            rank = idx if idx < focus_index else idx - 1
            return muted[rank % len(muted)]
        return colors[idx % len(colors)]

    if "plots" in record:
        styles_by_id = source_styles or {}
        active = [info for info in record["plots"] if info.get("plot_id") not in deleted]
        total = len(active)
        for idx, info in enumerate(active):
            color = pick_color(idx, total)
            base = info.get("style") or styles_by_id.get(info.get("plot_id"), {})
            info["style"] = {**base, "color": color}
            info["color"] = color
            if focus_index is not None and 0 <= focus_index < total:
                info["style"]["line_width"] = 2.8 if idx == focus_index else 1.4
    else:
        style = record.setdefault("curve_style", {})
        style["color"] = colors[0]
    extra["drawing_palette"] = palette.get("id", "")
    return record


def apply_to_graph(doc, template):
    """Change native style records, leaving sources, ranges and object state intact."""
    from tailor.ai.live_graph import projection, restyle
    from tailor.preference_pages import available_curves
    from tailor.quick_actions import _restore_view, _view_state
    from tailor.text_style_controls import record_view_edit

    _, record, _ = projection(doc)
    before = deepcopy({k: v for k, v in record.items() if k != "fit_records"})
    after = deepcopy(before)
    source_styles = (
        {source.id: source.curve_style.to_dict() for source in doc.model._plots}
        if doc.presentation.multi else {}
    )
    apply_theme_to_record(after, template, source_styles=source_styles, drawn_keys=available_curves(doc))
    if before == after:
        return

    def restore(plot, change):
        view = _view_state(plot)
        restyle(plot, change)
        if _view_state(plot) != view:
            _restore_view(plot, view)

    try:
        restore(doc, (after, before))
    except Exception:
        restore(doc, (before, after))
        raise
    record_view_edit(doc, f'应用主题「{template["name"]}」', (before, after), (after, before), restore)
    doc.main_window.mark_project_dirty()


def apply_palette_to_graph(doc, palette, *, focus_index=None):
    """Apply a palette to a live graph with full undo/redo support."""
    from tailor.ai.live_graph import projection, restyle
    from tailor.quick_actions import _restore_view, _view_state
    from tailor.text_style_controls import record_view_edit

    _, record, _ = projection(doc)
    before = deepcopy({k: v for k, v in record.items() if k != "fit_records"})
    after = deepcopy(before)
    source_styles = (
        {source.id: source.curve_style.to_dict() for source in doc.model._plots}
        if doc.presentation.multi else {}
    )
    apply_palette_to_record(after, palette, source_styles=source_styles, focus_index=focus_index)
    if before == after:
        return

    def restore(plot, change):
        view = _view_state(plot)
        restyle(plot, change)
        if _view_state(plot) != view:
            _restore_view(plot, view)

    try:
        restore(doc, (after, before))
    except Exception:
        restore(doc, (before, after))
        raise
    record_view_edit(doc, f'应用配色板「{palette["name"]}」', (before, after), (after, before), restore)
    doc.main_window.mark_project_dirty()


def choose(template, doc):
    if doc is not None:
        apply_to_graph(doc, template)
    set_defaults(template)
