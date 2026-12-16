"""Use the existing field adapters on native graph metadata, without loading a file."""

import base64
import copy
import json

from PySide6 import QtCore, QtGui

from tailor.ai.edit_project import Graph, abort, inspect_model, verify_axis_rendering
from tailor.curve_style import CurveStyle

GRAPH_FIELDS = ("x_label", "y_label", "x_min", "x_max", "y_min", "y_max")


def graph_id(doc):
    embedded = getattr(doc, "_inset_extras", None)
    if embedded:
        return "inset:" + embedded.cfg["inset"]["id"]
    return f"{'multiplot' if doc.presentation.multi else 'plot'}_{doc.id}"


def source_record(source):
    model = source.model
    return {
        "id": source.id, "name": source.name, "data_sheet_id": source.data_sheet.id,
        "x_col": model.x_col, "y_col": model.y_col, "x_err_col": model.x_err_col,
        "y_err_col": model.y_err_col, "legend_label": model.legend_label,
        "legend_visible": model.legend_visible, "curve_style": source.curve_style.to_dict(),
        "fit_records": source.fit_records, "active_fit_id": source.active_fit_id,
    }


def sheet_record(sheet):
    return {"id": sheet.id, "name": sheet.name,
            "col_names": sheet.model.data_model._col_names,
            "data": dict.fromkeys(sheet.model.columnLabels())}


def describe_project(owner, version, offset, limit):
    tabs = owner.ui.tabWidget
    model = {"sheets": [sheet_record(sheet) for sheet in owner.get_data_sheets()],
             "plots": [], "multiplots": [], "tab_order": []}
    for index in range(tabs.count()):
        doc = tabs.widget(index)
        if not hasattr(doc, "presentation"):
            continue
        kind = "multiplots" if doc.presentation.multi else "plots"
        model[kind].append({"id": doc.id, "name": doc.name,
                            "graph_settings": {"extra_settings": doc.presentation.extra_settings}})
        model["tab_order"].append(graph_id(doc))
    return inspect_model(model, version, None, None, offset, limit)


def projection(doc):
    multi = doc.presentation.multi
    sources = list(doc.model._plots) if multi else [doc]
    sheets = {source.data_sheet.id: source.data_sheet for source in sources}
    records = [source_record(source) for source in sources]
    current = {"id": doc.id, "name": doc.name, "curve_style": doc.curve_style.to_dict(),
               **{key: getattr(doc.model, key) for key in GRAPH_FIELDS},
               "graph_settings": doc.presentation.to_dict(),
               "annotations": copy.deepcopy(getattr(getattr(doc, "annotations", None), "records", []))}
    if multi:
        current["plots"] = [
            {"plot_id": source.id, **{key: copy.deepcopy(getattr(info, key))
             for key in ("label", "color", "axis", "x_axis", "visible", "style", "errors")}}
            for source, info in doc.model._plots.items()
        ]
    else:
        current = {**records[0], **current}
        records = [current]
    key = f"{'multiplot' if multi else 'plot'}_{doc.id}"
    model = {
        "plots": records, "multiplots": [current] if multi else [], "tab_order": [key],
        "sheets": [sheet_record(sheet) for sheet in sheets.values()],
    }
    return model, current, key


def restyle(doc, change):
    record, previous = change
    presentation = doc.presentation
    settings, old = record["graph_settings"], previous["graph_settings"]
    for key in GRAPH_FIELDS:
        if record[key] != previous[key]:
            setattr(doc.model, key, record[key])
    for key in ("curve_overrides", "text_offsets", "single_sides", "frame", "axes",
                "legend", "errors", "margins", "top_label", "top_min", "top_max",
                "right_label", "right_min", "right_max"):
        if settings.get(key) != old.get(key):
            setattr(presentation, key, copy.deepcopy(settings[key]))
    # Fit visibility uses a shared extras dictionary; preserve other controllers.
    if settings["extra_settings"] != old["extra_settings"]:
        presentation.extra_settings.update(copy.deepcopy(settings["extra_settings"]))
        for key in old["extra_settings"].keys() - settings["extra_settings"].keys():
            presentation.extra_settings.pop(key, None)
    if "plots" in record:
        for entry, old_entry, info in zip(record["plots"], previous["plots"], doc.model._plots.values(), strict=True):
            for key in ("label", "color", "axis", "x_axis", "visible", "style", "errors"):
                if entry[key] != old_entry[key]:
                    setattr(info, key, copy.deepcopy(entry[key]))
        if settings != old or record["plots"] != previous["plots"]:
            doc.draw_plot()
        if hasattr(doc, "curve_manager"):
            doc.curve_manager.refresh()
    else:
        if record["curve_style"] != previous["curve_style"]:
            doc.apply_curve_style(CurveStyle(**record["curve_style"]), dirty=False)
        doc.model.legend_visible = record["legend_visible"]
        doc.model._axis_modes = {key: presentation.axes[key].get("axis_type", "numeric") for key in ("x", "y")}
        doc.refresh_ui()
    if record["curve_style"] != previous["curve_style"] and "plots" in record:
        doc.apply_curve_style(CurveStyle(**record["curve_style"]), dirty=False)
    if record["annotations"] != previous["annotations"]:
        doc.annotations.load(record["annotations"])
    from tailor.text_style_controls import apply_text_styles

    doc.update_axis_settings_from_model()
    presentation.apply_axes()
    apply_text_styles(doc)
    presentation.apply_legend()
    for name in ("axis_controls", "legend_controls"):
        controls = getattr(doc, name, None)
        if controls is not None:
            controls.sync()


def append_curves(doc, request, model, record, key):
    """Validate the complete addition on native metadata before mounting any curve."""
    from tailor.curve_documents import create_source
    from tailor.text_style_controls import record_view_edit

    owner = doc.main_window
    sheets = {sheet.id: sheet for sheet in owner.get_data_sheets()}
    model["sheets"] = [sheet_record(sheet) for sheet in sheets.values()]
    model["plot_num"] = owner._plot_num
    start = len(record["plots"])
    if start == 0:
        abort("invalid_curve", "原图没有可作为样式基础的曲线。")
    summary = []
    for patch in request.patches:
        summary.extend(Graph(model, key, record).apply([patch]))

    before = dict(doc.model._plots)
    created = []
    old_serial = owner._plot_num

    def restore(plot, curves):
        plot.model._plots = dict(curves)
        plot.refresh_ui()
        plot.main_window.refresh_project_tree()

    try:
        for entry, spec in zip(record["plots"][start:], model["plots"][start:], strict=True):
            source = create_source(owner, sheets[spec["data_sheet_id"]], spec["x_col"], spec["y_col"])
            if source is None:
                abort("invalid_curve", "此 Y 列已经在工程中配对了其他 X 列。")
            created.append(source)
            source._fit_host = doc
            source.apply_curve_style(CurveStyle(**entry["style"]), dirty=False)
            doc.model.add_plot(source, entry["label"], entry["color"])
            info = doc.model.get_plot_info(source)
            info.style, info.x_axis, info.axis = entry["style"], entry["x_axis"], entry["axis"]
        after = dict(doc.model._plots)
        restore(doc, after)
    except Exception:
        owner._plot_num = old_serial
        for source in created:
            source.deleteLater()
        if before != doc.model._plots:
            restore(doc, before)
        raise
    record_view_edit(doc, "AI 添加曲线", before, after, restore)
    owner.mark_project_dirty()
    return {"changed": True, "changes": summary[:8],
            "change_count": sum(len(entry["changes"]) for entry in summary)}


def modify(doc, request):
    from tailor.text_style_controls import record_view_edit

    model, record, key = projection(doc)
    before = copy.deepcopy({k: v for k, v in record.items() if k != "fit_records"})
    adapter = Graph(model, key, record)
    if any("curve:new" in patch.targets for patch in request.patches):
        if not adapter.multi:
            abort("invalid_curve", "单曲线图请使用 placement=overlay 追加，保留原工程。")
        if any(patch.targets != ["curve:new"] for patch in request.patches):
            abort("invalid_curve", "请把 curve:new 单独成批提交，其他样式修改可随后执行。")
        return append_curves(doc, request, model, record, key)
    summary = adapter.apply(request.patches)
    after = {k: v for k, v in record.items() if k != "fit_records"}
    if before == after:
        return {"changed": False, "changes": [], "change_count": 0}
    try:
        restyle(doc, (after, before))
        if any(item["id"].startswith("axis:") for item in summary):
            verify_axis_rendering(doc.main_window, key, summary, document=doc)
    except Exception:
        restyle(doc, (before, after))
        raise
    record_view_edit(doc, "AI 批量排版", (before, after), (after, before), restyle)
    doc.main_window.mark_project_dirty()
    return {"changed": True, "changes": summary[:8],
            "change_count": sum(len(item["changes"]) for item in summary)}


def describe_graph(doc, version, target=None, offset=0, limit=40):
    model, _, key = projection(doc)
    from tailor.ai.live_insets import info
    return {**inspect_model(model, version, key, target, offset, limit),
            "graph": graph_id(doc), "insets": info(doc)}


def apply_theme(doc, theme_name):
    from tailor import drawing_templates as dt

    template = dt.find_theme(theme_name)
    if template is None:
        abort("unknown_theme", f"找不到主题「{theme_name}」，请先调用 curve_list_themes 查看可用主题。")
    dt.apply_to_graph(doc, template)
    return {
        "changed": True,
        "theme": {"id": template["id"], "key": template.get("key", template["id"]), "name": template["name"]},
    }


def apply_palette(doc, palette_name, *, focus_index=None):
    from tailor import drawing_templates as dt

    palette = dt.find_palette(palette_name)
    if palette is None:
        abort("unknown_palette", f"找不到配色板「{palette_name}」，请先调用 curve_list_themes 查看可用配色板。")
    dt.apply_palette_to_graph(doc, palette, focus_index=focus_index)
    return {
        "changed": True,
        "palette": {"id": palette["id"], "name": palette["name"], "colors": list(palette["colors"])},
        "focus_index": focus_index,
    }


def preview(doc, version, *, preset="standard", max_width=None, max_height=None, include_image=True):
    from tailor.ai.visual_audit import capture_preview

    return capture_preview(
        doc,
        version,
        preset=preset,
        max_width=max_width,
        max_height=max_height,
        include_image=include_image,
    )
