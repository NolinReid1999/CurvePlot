"""Run native analysis operations in the isolated Curve worker."""

from pathlib import Path
from time import monotonic, sleep
from typing import Literal

import numpy as np

from tailor.ai.analysis_contracts import FIT_MODELS, FitRequest, OverlayRequest, ProcessRequest
from tailor.ai.edit_fields import number, validate
from tailor.ai.edit_project import Graph, abort, check_preserved, find_graph, read_model, verify_source
from tailor.ai.project_worker import wait_for_graphs

OPTIONS = {
    "statistics": {"ddof": Literal[0, 1], "missing": Literal["omit", "reject"],
                   "statistics": list[Literal["mean", "median", "std", "sem", "q1", "q2", "q3", "min", "max", "count"]]},
    "window": number(1, 100001, int), "polyorder": number(0, 20, int),
    "value": float, "reference_value": float, "align": bool,
    "edge": Literal["auto", "mirror", "nearest", "wrap", "constant"],
    "points": number(2, 1000000, int), "step": number(1e-15, 1e300),
    "sampling": Literal["points", "step"], "interpolation": Literal["linear", "pchip", "cubic"],
    "fft_window": Literal["boxcar", "hann", "hamming"],
    "detrend": Literal["none", "constant", "linear"],
    "cutoff": number(1e-15, 1e300), "cutoff2": number(1e-15, 1e300),
    "order": number(1, 20, int), "prominence": number(0, 1e300),
    "distance": number(1, 100000, int), "smooth": number(1, 100001, int),
    "envelope_output": Literal["both", "upper", "lower"], "endpoints": Literal["observed", "hold"],
    "show_marks": bool, "replicate_error": Literal["sd", "sem"],
    "minimum_count": number(1, 32, int), "region_baseline": Literal["zero", "endpoints"],
}
METHOD_OPTIONS = {
    "moving_average": "window edge", "savgol": "window polyorder edge", "block_average": "window",
    "baseline_constant": "value", "subtract": "value align reference",
    "interpolate": "points interpolation", "resample": "points step sampling interpolation",
    "fft_amplitude": "fft_window detrend", "fft_power": "fft_window detrend",
    "lowpass": "cutoff order", "highpass": "cutoff order", "bandpass": "cutoff cutoff2 order",
    "bandstop": "cutoff cutoff2 order", "envelope_hilbert": "envelope_output smooth",
    "envelope_sliding": "envelope_output window smooth",
    "envelope_peaks": "envelope_output prominence distance endpoints smooth show_marks",
    "replicate": "replicate_error minimum_count", "region_integral": "region_baseline",
}
for method in ("add", "subtract_columns", "multiply", "divide"):
    METHOD_OPTIONS[method] = "reference reference_value align"


def method_groups():
    from tailor.column_analysis import MATHEMATICS, PREPROCESS, REGIONS, SIGNALS
    from tailor.envelope_analysis import ENVELOPES

    return {
        "描述统计": [("描述统计", "statistics")],
        "交互区域分析": REGIONS,
        "基础数学": MATHEMATICS,
        "平滑与校正": PREPROCESS,
        "信号分析": SIGNALS,
        "包络": ENVELOPES,
        "重复测量": [("重复测量", "replicate")],
    }


def methods():
    return {key: label for group in method_groups().values() for label, key in group}


def option_fields(method):
    from tailor.ai.analysis_contracts import Column
    if method in {"statistics", "region_stats"}:
        return OPTIONS["statistics"]
    return {key: Column if key == "reference" else OPTIONS[key]
            for key in METHOD_OPTIONS.get(method, "").split()}


def get_options(request, sheets):
    from tailor.ai.analysis_contracts import Column

    spec = option_fields(request.method)
    raw = dict(request.options)
    reference = raw.pop("reference", None)
    if "statistics" in raw:
        statistics = raw.pop("statistics")
        from tailor.column_analysis import STATISTICS
        if not isinstance(statistics, list) or not statistics or any(not isinstance(k, str) or k not in STATISTICS for k in statistics):
            abort("invalid_field", "statistics 需使用支持的统计量 ID。")
    else:
        statistics = None
    values = validate(spec, raw)
    if statistics is not None:
        if "statistics" not in spec:
            abort("invalid_field", "当前方法不支持 statistics。")
        values["statistics"] = list(dict.fromkeys(statistics))
    if reference is not None:
        if "reference" not in METHOD_OPTIONS.get(request.method, "").split() or "reference_value" in values:
            abort("invalid_reference", "参考列与参考常数互斥，仅适用于列运算。")
        ref = Column.model_validate(reference)

        if ref.sheet_id not in sheets or ref.column_id not in sheets[ref.sheet_id].model.columnLabels():
            abort("invalid_reference", "找不到参考列。")
        values["reference"] = [ref.sheet_id, ref.column_id]
        if ref.x_column_id:
            if ref.x_column_id not in sheets[ref.sheet_id].model.columnLabels():
                abort("invalid_reference", "找不到参考 X 列。")
            values["reference_x"] = ref.x_column_id
    return values


def wait(app, busy):
    deadline = monotonic() + 150
    while busy():
        if monotonic() >= deadline:
            abort("analysis_timeout", "分析超时，未提交工程。")
        app.processEvents()
        sleep(.005)
    app.processEvents()


def select_doc(owner, key):
    from tailor.multiplot_tab import MultiPlotTab
    from tailor.plot_tab import PlotTab

    kind, identifier = key.split("_")
    expected = MultiPlotTab if kind == "multiplot" else PlotTab
    tabs = owner.ui.tabWidget
    doc = next((tabs.widget(i) for i in range(tabs.count())
                if isinstance(tabs.widget(i), expected) and tabs.widget(i).id == int(identifier)), None)
    if doc is None:
        abort("unknown_graph", "找不到目标图。")
    tabs.setCurrentWidget(doc)
    return doc


def select_sources(adapter, doc, queries):
    selected = []
    native = {p.id: p for p in (doc.model._plots if adapter.multi else [doc])}
    for query in queries:
        for key in adapter.resolve(query):
            target = adapter.targets[key]
            if target.kind != "curve":
                abort("unsupported_curve", "请选择原始曲线或已绘制的处理曲线。")
            source = next(s for k, s, _, _ in adapter.raw if key == "curve:" + k)
            item = native[source["id"]]
            if item not in selected:
                selected.append(item)
    return selected


def visible_limits(doc, source):
    from tailor.graph_presentation import physical
    if doc.presentation.multi:
        info = doc.model.get_plot_info(source)
        if info is None:
            abort("unknown_curve", "使用可见范围时，该列须在目标图中。")
        side = "top" if info.x_axis == "top" else "x"
        view = doc.presentation.box_for(info)
    else:
        side = "top" if doc.presentation.single_sides["x"] == "top" else "x"
        view = doc.ui.plot_widget.getViewBox()
    bounds = sorted(float(v) for v in physical(view.viewRange()[0], doc.presentation.axes[side]))
    if not np.isfinite(bounds).all() or bounds[0] >= bounds[1]:
        abort("invalid_scope", "此图没有有效的可见 X 范围。")
    return bounds


def configure_errors(doc, source, request):
    if request is None:
        return
    data = source.model
    config = doc.model.get_plot_info(source).errors if doc.presentation.multi else doc.presentation.errors
    updates = request.model_dump(exclude_unset=True)
    if any(value is None for field, value in updates.items() if field not in {"x_column", "y_column"}):
        abort("invalid_field", "仅误差列允许使用 null 解除绑定。")
    for axis in ("x", "y"):
        arg = axis + "_column"
        field = axis + "_err_col"
        if arg in updates:
            key = updates.pop(arg)
            if key is not None:
                if key not in source.data_sheet.model.columnLabels():
                    abort("invalid_error_column", "误差列须使用同一工作表的列 ID。")
                import pandas as pd
                raw = data.data_model.get_column(key)
                values = np.asarray(pd.to_numeric(raw, errors="coerce"), dtype=float)
                if np.any(values[np.isfinite(values)] < 0) or not np.isfinite(values).any():
                    abort("invalid_error_column", "误差列需包含有效的非负数值。")
            setattr(data, field, key)
            updates.setdefault(axis + "_visible", key is not None)
        if updates.get(axis + "_visible") and getattr(data, field) is None:
            abort("missing_error_column", "显示误差棒前需绑定对应误差列。")
    config.update(updates)
    doc.presentation.validate_errors(config)
    source._source_changed = True
    source.refresh_from_source()
    if doc.presentation.multi:
        doc.draw_plot()


def configure_bands(doc, source, record, confidence, prediction):
    from tailor.fit_band_controls import COLORS, KINDS

    controller = doc.extras.bands
    key = f"{source.id}:{record['id']}"
    for index, (kind, spec) in enumerate(zip(KINDS, (confidence, prediction), strict=True)):
        if spec is None:
            continue
        config = doc.presentation.extra_settings.setdefault("fit_bands", {}).setdefault(key, {})
        previous = config.get(kind, {})
        fields = spec.model_dump(exclude_unset=True)
        if fields.get("color") is None:
            fields.pop("color", None)
        settings = {"enabled": True, "level": 95, "opacity": .18, "color": COLORS[index], **previous, **fields}
        if settings["enabled"]:
            if record.get("stale"):
                abort("band_unavailable", "拟合已过期。")
            try:
                controller.values(source, record, settings["level"])
            except (ValueError, TypeError, KeyError) as error:
                abort("band_unavailable", str(error))
        config[kind] = settings
        doc.presentation.extra_settings["band_target"] = key
    controller.refresh()


def fit(app, doc, adapter, request):
    if request.model not in FIT_MODELS or request.scope.mode == "rows":
        abort("unsupported_fit", "请选择支持的基础模型及全部或 X 范围。")
    result = []
    for source in select_sources(adapter, doc, request.curves):
        configure_errors(doc, source, request.error_bars)
        scope = request.scope
        bounds = scope.limits if scope.mode == "x" else visible_limits(doc, source) if scope.mode == "visible" else None
        if bounds:
            source.model.set_fit_domain(*bounds)
        source.model.set_fit_domain_enabled(bool(bounds))
        before = {r["id"] for r in source.fit_records}
        if hasattr(source, "ensure_source_inspector"):
            source.ensure_source_inspector()
        while getattr(source, "_inspector_initializing", False) and hasattr(source, "_advance_inspector"):
            source._advance_inspector()
        source.fit_actions.modify_id = None
        source.preset_controls.choose(request.model)
        source.perform_fit()
        wait(app, lambda: source._fit_job is not None)
        record = next((r for r in source.fit_records if r["id"] not in before), None)
        if record is None:
            abort("fit_failed", source.main_window.statusBar().currentMessage() or "拟合未生成结果。")
        configure_bands(doc, source, record, request.confidence, request.prediction)
        result.append({"fit_id": f"fit:{source.id}:{record['id']}", "column": record["column_id"],
                       "name": record["name"], "statistics": {k: v for k, v in record["statistics"].items()
                           if isinstance(v, int) or isinstance(v, float) and np.isfinite(v)}})
    return result


def prepare_processing(owner, doc, adapter, request):
    from tailor.processing_controls import source_on_graph

    categories = {key: category for category, group in method_groups().items() for _, key in group}
    if request.method not in categories:
        abort("unsupported_processing", "请选择已接入的处理方法。")
    sheets = {s.id: s for s in owner.get_data_sheets()}
    columns = {(c.sheet_id, c.column_id): c.x_column_id for c in request.columns}
    if request.curves:
        columns = {(s.data_sheet.id, s.model.y_col): s.model.x_col
                   for s in select_sources(adapter, doc, request.curves)}
    if not columns or any(sid not in sheets or key not in sheets[sid].model.columnLabels()
                          or x is not None and x not in sheets[sid].model.columnLabels()
                          for (sid, key), x in columns.items()):
        abort("invalid_column", "找不到指定的工作表或 X/Y 列 ID。")
    options = get_options(request, sheets)
    scope = request.scope
    if request.method.startswith("region_") or request.method == "extrema":
        if scope.mode not in {"x", "visible"}:
            abort("invalid_scope", "区间分析需指定 X 区间或使用当前图的可见范围。")
    scopes = {}
    for sid, key in columns:
        if scope.mode == "visible":
            source = source_on_graph(doc, sheets[sid], key)
            if source is None:
                abort("unknown_curve", "可见范围处理需要目标列已绘制在当前图。")
            scopes[sid, key] = {"mode": "x", "range": visible_limits(doc, source)}
        elif scope.mode == "x":
            scopes[sid, key] = {"mode": "x", "range": list(scope.limits)}
        elif scope.mode == "rows":
            if scope.rows[1] > sheets[sid].model.rowCount():
                abort("invalid_scope", "行范围超过工作表。")
            scopes[sid, key] = {"mode": "rows", "ranges": [[n - 1 for n in scope.rows]]}
        else:
            scopes[sid, key] = {"mode": "all"}
    control = (doc or sheets[next(iter(columns))[0]]).processing_controls
    return control, categories[request.method], options, columns, scopes


def processing_results(outcome, control):
    if not outcome.get("success"):
        abort("processing_failed", outcome.get("error") or control.message.text() or "未生成处理结果。")
    return [{"sheet_id": item["sheet"].id, "columns": list(item["keys"])} for item in outcome["payload"]]


def process(app, owner, doc, adapter, request):
    control, category, options, columns, scopes = prepare_processing(owner, doc, adapter, request)
    outcomes = []
    complete = outcomes.append
    control.operationFinished.connect(complete)
    try:
        control.launch(request.method, options, True, category, scopes=scopes, x_columns=columns,
                       targets=columns, draw=request.draw)
        wait(app, lambda: control.job is not None)
    finally:
        control.operationFinished.disconnect(complete)
    return processing_results(outcomes[-1] if outcomes else {}, control)


def run(payload, scratch, source, version, model, app, timings):
    started = monotonic()
    from tailor.physicsplot_desktop import PhysicsPlotWindow
    from tailor.project_files import capture_project_snapshot, load_project_from_model
    from tailor.project_models import Project
    from tailor.project_writer import write_snapshot

    action = payload["operation"]
    request = {"fit": FitRequest, "process": ProcessRequest, "analysis_overlay": OverlayRequest}[action].model_validate(payload["request"])
    owner = PhysicsPlotWindow()
    owner.clear_all(False)
    owner.host.resize(1280, 850)
    owner.host.show()
    load_project_from_model(owner, Project.model_validate(model))
    wait_for_graphs(app, owner)
    from tailor.ai.edit_project import verify_axis_rendering

    start_checks = monotonic()
    for graph, changes in payload.get("axis_checks", {}).items():
        verify_axis_rendering(owner, graph, changes)
    timings["verify_ms"] = (monotonic() - start_checks) * 1000
    doc = adapter = None
    if request.graph:
        key, record = find_graph(model, request.graph)
        adapter = Graph(model, key, record)
        doc = select_doc(owner, key)
    if action == "fit":
        results = fit(app, doc, adapter, request)
    elif action == "process":
        results = process(app, owner, doc, adapter, request)
    else:
        selected = select_sources(adapter, doc, [request.curve])
        if len(selected) != 1 or not any((request.confidence, request.prediction, request.error_bars)):
            abort("invalid_overlay", "请选择一条曲线并指定带或误差棒。")
        target = selected[0]
        configure_errors(doc, target, request.error_bars)
        if request.confidence or request.prediction:
            record = next((r for r in target.fit_records
                           if request.fit_id in (r["id"], f"fit:{target.id}:{r['id']}")), None)
            if record is None:
                abort("unknown_fit", "请选择此曲线的完整拟合 ID。")
            configure_bands(doc, target, record, request.confidence, request.prediction)
        results = []
    wait_for_graphs(app, owner)
    snapshot = capture_project_snapshot(owner)
    # Keep unrelated native graph records verbatim, including advanced views.
    originals = {name: {p["id"]: p for p in model[name]} for name in ("plots", "multiplots")}
    affected = set()
    if doc is not None:
        affected.add(doc.id)
        if action in {"fit", "analysis_overlay"}:
            queries = request.curves if action == "fit" else [request.curve]
            affected.update(s.id for s in select_sources(adapter, doc, queries))
    for name, items in originals.items():
        snapshot[name] = [items.get(p["id"], p) if p["id"] not in affected else p for p in snapshot[name]]
        existing = {p["id"] for p in snapshot[name]}
        snapshot[name].extend(p for key, p in items.items() if key not in existing and key not in affected)
    staged = Path(payload["staged"])
    timings["modify_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    write_snapshot(snapshot, staged)
    timings["save_ms"] = (monotonic() - started) * 1000
    started = monotonic()
    _, verified = read_model(staged)
    original_sheets = {s["id"]: s for s in model["sheets"]}
    for sheet in verified["sheets"]:
        original = original_sheets[sheet["id"]]
        for field in ("col_names", "column_metadata", "excluded", "cell_formulas", "calculated_column_expression"):
            check_preserved(original[field], sheet[field])
        for key, values in original["data"].items():
            new = sheet["data"].get(key, [])
            check_preserved(values, new[:len(values)])
            if not all(value is None or isinstance(value, float) and np.isnan(value) for value in new[len(values):]):
                abort("verify_failed", "分析后原始列发生了变化。")
    for name, items in originals.items():
        saved = {p["id"]: p for p in verified[name]}
        for key, record in items.items():
            if key not in affected:
                check_preserved(record, saved.get(key))
            elif name == "plots":
                fit_records = {r["id"]: r for r in saved[key]["fit_records"]}
                for old in record["fit_records"]:
                    # An explicit error-column change can invalidate prior fits.
                    current = fit_records.get(old["id"], {})
                    check_preserved({k: v for k, v in old.items() if k != "stale"},
                                    {k: v for k, v in current.items() if k != "stale"})
    restored = PhysicsPlotWindow()
    restored.clear_all(False)
    load_project_from_model(restored, Project.model_validate(verified))
    wait_for_graphs(app, restored)
    verify_source(source, version)
    timings["verify_ms"] += (monotonic() - started) * 1000
    return {"ok": True, "verified_reopen": True, "results": results}
