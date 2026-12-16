"""Offscreen adapter for the same export routines used by Curve's inspector."""

from pathlib import Path
from time import monotonic

from tailor.ai.edit_contracts import ExportRequest
from tailor.ai.edit_project import abort, find_graph, verify_axis_rendering, verify_source
from tailor.ai.project_worker import wait_for_graphs


def export(model, source, app, payload, timings):
    started = monotonic()
    from tailor.physicsplot_desktop import PhysicsPlotWindow
    from tailor.project_writer import write_csv_snapshot
    from tailor.app_preferences import preferences

    request = ExportRequest.model_validate(payload["request"])
    path = Path(payload["staged"])
    graph_key = None
    if request.format == "data_csv":
        if request.graph or request.fits or request.dpi or request.background:
            abort("invalid_export", "工作表数据导出无需指定图形、拟合或 DPI。")
    else:
        graph_key, _ = find_graph(model, request.graph)
    owner = PhysicsPlotWindow()
    owner.clear_all(False)
    owner.host.resize(1280, 850)
    owner.host.show()
    from tailor.project_files import load_project_from_model
    from tailor.project_models import Project
    load_project_from_model(owner, Project.model_validate(model))
    tabs = owner.ui.tabWidget
    graph = None
    if graph_key:
        index = model["tab_order"].index(graph_key)
        kind, _, identifier = graph_key.partition("_")
        from tailor.multiplot_tab import MultiPlotTab
        from tailor.plot_tab import PlotTab
        graph_type = MultiPlotTab if kind == "multiplot" else PlotTab
        graph = next((tabs.widget(i) for i in range(tabs.count())
                      if isinstance(tabs.widget(i), graph_type) and tabs.widget(i).id == int(identifier)), None)
        if graph is None:
            abort("unknown_graph", f"Curve 未能打开指定图（标签位置 {index + 1}）。")
        tabs.setCurrentWidget(graph)
    wait_for_graphs(app, owner)
    timings["load_ms"] += (monotonic() - started) * 1000
    started = monotonic()
    for graph_id, changes in payload.get("axis_checks", {}).items():
        verify_axis_rendering(owner, graph_id, changes)
    timings["verify_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    if request.format == "data_csv":
        sheets = owner.get_data_sheets()
        if not sheets:
            abort("invalid_export", "工程没有工作表。")
        from tailor.project_actions import worksheet_csv_snapshot
        write_csv_snapshot(worksheet_csv_snapshot(sheets[0]), path)
    elif request.format in {"parameters_csv", "residuals_csv"}:
        if request.dpi or request.background or request.fits is None:
            abort("invalid_export", "拟合导出需指定拟合 ID 列表或 all。")
        controller = graph.export_controls
        entries = controller.entries()
        keys = list(entries) if request.fits == "all" else list(dict.fromkeys(key.removeprefix("fit:") for key in request.fits))
        if not keys or any(key not in entries for key in keys):
            abort("unknown_fit", "请选择此图已保存的拟合 ID。")
        try:
            snapshot = controller.columns(request.format.removesuffix("_csv"), [entries[key] for key in keys])
        except ValueError as error:
            abort("fit_export_failed", str(error))
        write_csv_snapshot(snapshot, path)
    else:
        if request.fits is not None:
            abort("invalid_export", "图像导出无需指定拟合。")
        settings = preferences()
        if request.background:
            settings.set("export/background", request.background)
        graph.export_graph(path, request.dpi or settings.get("export/dpi"))
    timings["save_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    if not path.is_file() or not path.stat().st_size:
        abort("export_failed", "Curve 未生成有效导出文件。")
    verify_source(source, payload["source_version"])
    timings["verify_ms"] += (monotonic() - started) * 1000
    return {"ok": True, "format": request.format, "bytes": path.stat().st_size}
