"""Offscreen worker that uses the same worksheet, plots and writer as Curve."""

import json
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep

from tailor.ai.contracts import ProjectRequest, input_path, resolve_pairs
from tailor.ai.inspection import InputError, inspect


def wait_for_graphs(app, owner):
    limit = monotonic() + 45
    while owner.graph_initialization_busy():
        if monotonic() >= limit:
            raise InputError("graph_timeout", "Curve 未能完成绘图初始化。")
        app.processEvents()
        sleep(0.005)
    app.processEvents()
    for plot in [owner.ui.tabWidget.currentWidget(), *owner.get_plots()]:
        if getattr(plot, "_inspector_error", None):
            raise InputError("graph_error", "Curve 绘图组件初始化失败。")


def prepare_application(scratch, *, desktop_defaults=True):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["CURVE_STARTUP_CHECK"] = str(scratch)
    from PySide6 import QtCore, QtWidgets

    from tailor import config, recovery

    config.get_config_path = lambda: scratch / "config.toml"
    recovery.folder = lambda: scratch / "Recovery"
    native_settings = QtCore.QSettings

    class IsolatedSettings(native_settings):
        def __init__(self, *args, **kwargs):
            # The worker consumes desktop drawing defaults without changing them.
            if (
                desktop_defaults and len(args) >= 2
                and args[0] == "PhysicsPlot"
                and args[1] in {"GraphDefaults", "AxisDefaults"}
            ):
                super().__init__(*args, **kwargs)
            elif len(args) >= 2 and all(isinstance(arg, str) for arg in args[:2]):
                path = scratch / args[0] / (args[1] + ".ini")
                path.parent.mkdir(parents=True, exist_ok=True)
                super().__init__(
                    str(path), native_settings.IniFormat, *args[2:], **kwargs
                )
            else:
                super().__init__(*args, **kwargs)

    QtCore.QSettings = IsolatedSettings
    return QtWidgets.QApplication(["CurvePlot MCP"])


def apply_styles(graph, sources, pairs, request):
    from tailor.text_style_controls import apply_text_styles

    for source, (_, _, options) in zip(sources, pairs, strict=True):
        style = {}
        for spec in (request.style, options):
            if spec is not None:
                style.update(spec.model_dump(exclude_none=True))
        label = style.pop("name", None)
        if label is not None:
            source.model.legend_label = label
            if len(sources) == 1:
                source._curve_own_name = label
                source.name = label
                source.presentation.extra_settings["document_name"] = label
        if style:
            source.apply_curve_style(replace(source.curve_style, **style), dirty=False)
        if graph is not source:
            info = graph.model.get_plot_info(source)
            if info.style and style:
                info.style = {**info.style, **style}
            if "color" in style:
                info.color = style["color"]
    for axis, value in (("x", request.x_title), ("y", request.y_title)):
        if value is not None:
            setattr(graph.model, axis + "_label", value)
    if request.legend is not None:
        graph.presentation.legend["visible"] = request.legend
    graph.update_axis_settings_from_model()
    apply_text_styles(graph)
    if graph.presentation.multi:
        graph.draw_plot()
    else:
        graph.refresh_legend()
    graph.presentation.apply_legend()


def prepare_data(payload):
    """Parse and validate once away from the GUI thread."""
    request = ProjectRequest.model_validate(payload["request"])
    roots = payload["input_dirs"]
    source = input_path(payload["source"], None if roots is None else tuple(map(Path, roots)))
    if payload.get("inspected"):
        from tailor.ai.inspection import read_cached_inspection

        analysis = read_cached_inspection(source, Path(payload["inspected"]), payload["digest"])
    else:
        analysis = inspect(source, payload["sheet"], expected_digest=payload["digest"])
    header = request.header
    names = analysis.column_names(
        header.mode if header else None,
        header.row if header else None,
        header.names if header else None,
    )
    pairs = resolve_pairs(analysis, names, request)
    from tailor.single_sheet import from_dataframe

    frame = analysis.frame
    frame.columns = names
    return request, from_dataframe(frame), pairs, analysis.path.name, analysis.sheet


def install_plot(owner, prepared, name, *, append=False, overlay=None, fresh=False):
    """Populate a fresh native project without saving or reopening it."""
    import numpy as np

    from tailor.single_sheet import append_import, overwrite_import

    request, data, pairs, filename, worksheet = prepared
    sheet = owner.get_data_sheets()[0]
    if not append:
        owner.project_name = name
        sheet.name = name
    if fresh:
        sheet.model.beginResetModel()
        try:
            sheet.model.data_model = data
            sheet.model._metadata = {key: {"comment": data.get_column_name(key), "format": "numeric"}
                                     for key in data.get_column_labels()}
            imported_keys = list(data.get_column_labels())
        finally:
            sheet.model.endResetModel()
    else:
        imported_keys = append_import(sheet, data, filename) if append else overwrite_import(sheet, data, filename)
    generated = any(x is None for x, _, _ in pairs)
    model = sheet.model
    if not append and model.columnCount() > len(imported_keys) and not model.removeColumns(
        len(imported_keys), model.columnCount() - len(imported_keys)
    ):
        raise InputError("column_setup_failed", "无法移除空白占位列。")
    if not append and model.rowCount() > data.num_rows() and not model.removeRows(
        data.num_rows(), model.rowCount() - data.num_rows()
    ):
        raise InputError("column_setup_failed", "无法移除空白占位行。")
    x_key = None
    if generated:
        at = list(model.columnLabels()).index(imported_keys[0]) if append else 0
        values = np.arange(data.num_rows(), dtype=float)
        if len(values) < model.rowCount():
            values = np.pad(values, (0, model.rowCount() - len(values)), constant_values=np.nan)
        if not model.insert_filled_column(at, values, name="Row", role="X", source="生成行号"):
            raise InputError("insert_x_failed", "无法为单列数据插入行号列。")
        x_key = list(model.columnLabels())[at]
    keys = list(model.columnLabels())
    actual = [(x_key if x is None else imported_keys[x], imported_keys[y]) for x, y, _ in pairs]
    roles_x = {x for x, _ in actual}
    binding = {y: x for x, y in actual}
    for column, key in enumerate(keys):
        if key not in imported_keys and key != x_key:
            continue
        role = "X" if key in roles_x else "Y" if key in binding else "none"
        source = (
            json.dumps(
                {"import": filename, "result_x": binding[key]},
                ensure_ascii=False,
            )
            if key in binding
            else filename
            if key in imported_keys
            else "生成行号"
        )
        if not model.set_column_metadata(
            column, role=role, source=source, _record_edit=False
        ):
            raise InputError("column_setup_failed", "设置 Curve 列属性失败。")
    graph, sources = draw_pairs(owner, sheet, actual, pairs, request, overlay=overlay)
    from tailor.column_titles import letters

    info = {
        "file_name": filename, "sheet": worksheet,
        "imported_rows": data.num_rows(), "imported_columns": data.num_columns(), "generated_x": generated,
        "curve_count": len(actual), "plot_type": sources[0].curve_style.mode,
        "pairs": [{"x": letters(keys.index(x)), "y": letters(keys.index(y))} for x, y in actual],
    }
    return graph, sources, actual, info


def draw_pairs(owner, sheet, actual, pairs, request, *, overlay=None):
    from tailor.curve_documents import create_group, create_source

    owner._drawing_mode = request.plot_type
    if overlay is not None:
        from tailor.curve_documents import add_column
        from tailor.graph_defaults import new_style

        graph = overlay
        sources = []
        for (x, y), (_, _, options) in zip(actual, pairs, strict=True):
            defaults = {}
            for spec in (request.style, options):
                if spec:
                    defaults.update(spec.model_dump(exclude_none=True, exclude={"name"}))
            if request.plot_type:
                defaults["mode"] = request.plot_type
            axes = None if graph.presentation.multi else (
                graph.presentation.single_sides["y"], graph.presentation.single_sides["x"],
            )
            base = new_style(len(graph.model._plots) if graph.presentation.multi else 1)
            graph = add_column(graph, sheet, y, x, initial_style=replace(base, **defaults), initial_axes=axes)
            if graph is None:
                break
            source = next((item for item in graph.model._plots if item.model.y_col == y), None) if graph.presentation.multi else graph
            if source is None:
                graph = None
                break
            sources.append(source)
    elif len(actual) == 1:
        graph = owner.create_plot_tab(sheet, *actual[0])
        if graph is not None and getattr(owner, "_live_ai_building", False):
            from tailor.curve_documents import stage_inspectors

            stage_inspectors(graph, [], message="AI 曲线已显示，正在准备编辑控件…")
        sources = [graph]
    else:
        sources = [create_source(owner, sheet, x, y) for x, y in actual]
        graph = (
            None
            if any(source is None for source in sources)
            else create_group(owner, sources)
        )
    if graph is None:
        raise InputError("graph_error", "Curve 未能创建图形。")
    owner._drawing_mode = None
    if overlay is None:
        if request.theme:
            from tailor import drawing_templates as dt

            template = dt.find_theme(request.theme)
            if template is None:
                raise InputError("unknown_theme", f"找不到主题「{request.theme}」，请先调用 curve_list_themes 查看可用主题。")
            dt.apply_to_graph(graph, template)
        if request.palette:
            from tailor import drawing_templates as dt

            palette = dt.find_palette(request.palette)
            if palette is None:
                raise InputError("unknown_palette", f"找不到配色板「{request.palette}」，请先调用 curve_list_themes 查看可用配色板。")
            dt.apply_palette_to_graph(graph, palette)
        apply_styles(graph, sources, pairs, request)
    else:
        # Existing plot titles and legend settings are independent of appended series.
        apply_styles(graph, sources, pairs, request.model_copy(update={"x_title": None, "y_title": None, "legend": None}))
    return graph, sources


def make_project(payload, staged, scratch, timings):
    started = monotonic()
    prepared = prepare_data(payload)
    timings["load_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    app = prepare_application(scratch)
    from tailor import project_files
    from tailor.physicsplot_desktop import PhysicsPlotWindow
    from tailor.project_writer import write_snapshot

    owner = PhysicsPlotWindow()
    owner.host.resize(1100, 760)
    owner.host.show()
    graph, sources, actual, info = install_plot(owner, prepared, payload["project_name"])
    wait_for_graphs(app, owner)
    app.processEvents()
    preview_data = None
    if prepared[0].return_preview:
        from tailor.ai.visual_audit import capture_preview

        preview_data = capture_preview(graph, "", preset=prepared[0].preview_preset, include_image=True)
    model = owner.get_data_sheets()[0].model
    snapshot = project_files.capture_project_snapshot(owner)
    timings["modify_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    write_snapshot(snapshot, staged)
    timings["save_ms"] = (monotonic() - started) * 1000
    started = monotonic()

    restored = PhysicsPlotWindow()
    restored.clear_all(False)
    project_files.load_project_from_path(restored, staged)
    wait_for_graphs(app, restored)
    reopened = restored.get_data_sheets()
    loaded = restored.get_plots()
    if len(reopened) != 1 or not reopened[0].model.data_model._data.equals(
        model.data_model._data
    ):
        # pandas may reconstruct a different dtype for the same serialized cells.
        from pandas.testing import assert_frame_equal

        if len(reopened) != 1:
            raise InputError("verify_failed", "重开工程后工作表数量不一致。")
        try:
            assert_frame_equal(
                reopened[0].model.data_model._data,
                model.data_model._data,
                check_dtype=False,
                check_exact=True,
            )
        except AssertionError as error:
            raise InputError("verify_failed", "重开工程后表格数据不一致。") from error
    if sorted((plot.model.x_col, plot.model.y_col) for plot in loaded) != sorted(
        actual
    ):
        raise InputError("verify_failed", "重开工程后 X/Y 绑定不一致。")
    visible = restored.ui.tabWidget.currentWidget()
    if getattr(visible, "presentation", None) is None or visible.presentation.multi != (
        len(actual) > 1
    ):
        raise InputError("verify_failed", "重开工程后图形类型不一致。")
    if (
        reopened[0].model.data_model._col_names != model.data_model._col_names
        or reopened[0].model._metadata != model._metadata
    ):
        raise InputError("verify_failed", "重开工程后列名称或列属性不一致。")
    if {plot.id: (plot.curve_style, plot.model.legend_label) for plot in loaded} != {
        plot.id: (plot.curve_style, plot.model.legend_label) for plot in sources
    }:
        raise InputError("verify_failed", "重开工程后曲线样式或图例名称不一致。")
    if (
        visible.model.x_label,
        visible.model.y_label,
        visible.presentation.legend["visible"],
    ) != (
        graph.model.x_label,
        graph.model.y_label,
        graph.presentation.legend["visible"],
    ):
        raise InputError("verify_failed", "重开工程后轴标题或图例设置不一致。")
    if graph.presentation.multi and [
        (source.id, info.color, info.label, info.style)
        for source, info in visible.model._plots.items()
    ] != [
        (source.id, info.color, info.label, info.style)
        for source, info in graph.model._plots.items()
    ]:
        raise InputError("verify_failed", "重开工程后叠加曲线颜色、顺序或样式不一致。")
    timings["verify_ms"] = (monotonic() - started) * 1000
    extra = {}
    if preview_data is not None:
        for key in ("png", "image_px", "image_bytes", "layout_meta", "layout_warnings", "visual_ok", "graph"):
            if key in preview_data:
                extra[key] = preview_data[key]
    return {**info, **extra, "verified_reopen": True}


def main():
    timings = {}
    response = None
    try:
        payload = json.loads(sys.stdin.buffer.read())
        with tempfile.TemporaryDirectory(prefix="curve-ai-qt-") as directory:
            if payload.get("operation"):
                from tailor.ai.edit_project import work

                response = work(payload, Path(directory), timings)
            else:
                response = {
                    "ok": True,
                    **make_project(payload, Path(payload["staged"]), Path(directory), timings),
                }
    except InputError as error:
        response = {"ok": False, "error": {"code": error.code, "message": str(error)}}
    except Exception as error:  # noqa: BLE001 - isolate Qt worker failures
        # No raw rows, file contents or Qt debug prints enter the MCP response.
        response = {
            "ok": False,
            "error": {
                "code": "project_failed",
                "message": f"Curve 创建或校验工程失败（{type(error).__name__}）。",
            },
        }
    # Qt and some native libraries emit diagnostics. Reserve stdout for one
    # framed response, and avoid native widget teardown after offscreen work.
    sys.stdout.buffer.write(("CURVE_AI_RESULT " + json.dumps({**response, "_timings": timings}, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    os._exit(0 if response["ok"] else 1)


if __name__ == "__main__":
    main()
