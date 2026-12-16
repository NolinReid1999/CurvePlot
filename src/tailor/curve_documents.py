"""Thin document adapters: native Tailor series without unwanted graph tabs."""

import re
from time import monotonic
from PySide6 import QtCore,QtWidgets


class InspectorMoveGuard(QtCore.QObject):
    """Yield inspector setup while the user moves the containing window."""
    def __init__(self,group):
        super().__init__(group)
        self.until=0.0
        group.main_window.host.installEventFilter(self)

    def eventFilter(self,watched,event):
        from tailor.crash_diagnostics import valid_event
        if not valid_event(event,'InspectorMoveGuard'):return True
        if event.type()==QtCore.QEvent.Move:self.until=monotonic()+.15
        return False

    def active(self):
        return monotonic()<self.until or QtWidgets.QApplication.mouseButtons()!=QtCore.Qt.NoButton


def create_source(owner, sheet, x, y, xerr=None, yerr=None, *,
                  initial_style=None, defer_controls=False):
    from tailor.plot_tab import PlotTab
    from tailor.column_titles import remark, title
    from tailor.data_model import ROW_NUMBER_COLUMN

    if any(p.data_sheet is sheet and p.model.y_col == y and p.model.x_col != x
           and ROW_NUMBER_COLUMN not in (x, p.model.x_col)
           for p in owner.get_plots()):
        owner.statusBar().showMessage("不支持同一Y列同时对应不同X列；请复制Y列后再绘图。", 8000)
        return None
    owner._plot_num += 1
    source = PlotTab(owner, remark(sheet.model, y), owner._plot_num,
                     sheet, x, y, xerr, yerr, defer_inspector=True,
                     hidden_source=True, initial_style=initial_style,
                     defer_source_controls=defer_controls)
    source.model.x_label = title(sheet.model, x)
    source.model.y_label = title(sheet.model, y)
    source._curve_own_name = source.name
    source.hide()
    return source


def group_axis_labels(sources):
    from tailor.column_titles import letters, remark

    first = sources[0]
    x_key = first.model.x_col
    sheet = first.data_sheet.model
    keys = list(sheet.columnLabels())
    x_label = first.model.x_label
    if x_key not in keys:
        x_label = x_label or remark(sheet, x_key)
    elif x_label in {"", letters(keys.index(x_key)), remark(sheet, x_key)}:
        x_label = remark(sheet, x_key)
        unit = sheet.column_metadata(keys.index(x_key)).get("unit", "").strip()
        if unit and x_label:
            x_label = f"{x_label} ({unit})"

    names, units = set(), set()
    for source in sources:
        model = source.data_sheet.model
        key = source.model.y_col
        meta = model.column_metadata(list(model.columnLabels()).index(key))
        unit = meta.get("unit", "").strip()
        units.add(unit)
        name = remark(model, key).strip()
        if unit:
            name = re.sub(rf"\s*[(（]\s*{re.escape(unit)}\s*[)）]$", "", name)
        name = re.sub(r"(?:[ _-]+(?:[A-Z]|\d+))$", "", name).strip()
        names.add(name)
    common_unit = next(iter(units)) if len(units) == 1 else ""
    quantity = next(iter(names)) if len(names) == 1 and len(units) == 1 else ""
    y_label = quantity or "测量值"
    if common_unit:
        y_label = f"{y_label} ({common_unit})"
    return x_label, y_label


def create_group(owner, sources, replace_doc=None, *, placements=None):
    from tailor.multiplot_tab import MultiPlotTab
    owner._plot_num += 1
    if replace_doc:
        name = replace_doc.name
    else:
        used = [int(match[1]) for i in range(owner.ui.tabWidget.count())
                if (match := re.fullmatch(r"绘图(\d+)", getattr(owner.ui.tabWidget.widget(i), "name", "")))]
        serial = max([getattr(owner, "_graph_caption_serial", 0), *used]) + 1
        owner._graph_caption_serial = serial
        name = f"绘图{serial}"
    pending=[source for source in sources if getattr(source,'_inspector_initializing',False)]
    for source in pending:source._inspector_timer.stop()
    labels = ((replace_doc.model.x_label, replace_doc.model.y_label)
              if replace_doc else group_axis_labels(sources))
    group = MultiPlotTab(owner, name, owner._plot_num, *labels,
                         defer_inspector=True)
    group._curve_own_name = name
    if replace_doc:
        import copy
        group.presentation.extra_settings['series_colors'] = copy.deepcopy(replace_doc.presentation.extra_settings.get('series_colors', {}))
    group.presentation.extra_settings["document_name"] = name
    from tailor.drawing_templates import selected, for_new_series
    template = selected()
    for index, source in enumerate(sources):
        if getattr(source, '_hidden_curve_source', False):
            source._fit_host = group
        group.add_plot(source)
        if template and replace_doc is None:
            info = group.model.get_plot_info(source)
            style = for_new_series(source.curve_style, index, template=template)
            info.style = style.to_dict()
            info.color = style.color
        if placements and source in placements:
            info=group.model.get_plot_info(source)
            info.axis,info.x_axis=placements[source]
    if replace_doc:
        replace_doc._visible_graph_document = group
        import copy
        group.curve_style = copy.deepcopy(replace_doc.curve_style)
        # Both documents retain their own series; only the visible tab changes.
        group.presentation.load(replace_doc.presentation.to_dict())
        measurement = group.presentation.extra_settings.get("measurements", {})
        if measurement.get("object") == "data":
            measurement["object"] = f"plot:{replace_doc.id}:data"
        group.presentation.extra_settings["document_name"] = name
    tabs = owner.ui.tabWidget
    with QtCore.QSignalBlocker(tabs):
        index = tabs.indexOf(replace_doc) if replace_doc else -1
        if index >= 0:
            owner.window_mode.forget(replace_doc)
            tabs.removeTab(index)
            replace_doc.hide()
            tabs.insertTab(index, group, name)
        else:
            tabs.addTab(group, name)
    tabs.setCurrentWidget(group)
    group.refresh_ui(activation=True)
    if replace_doc is not None:
        group.inspector_ready.connect(lambda:transfer_processing(replace_doc,group))
    if getattr(owner, "_live_ai_building", False):
        stage_inspectors(group, pending, message="AI 曲线已显示，正在准备编辑控件…")
    else:
        stage_inspectors(group,pending)
    owner.refresh_project_tree()
    owner.mark_project_dirty()
    return group


def stage_inspectors(group,sources,*,message="曲线已显示，正在准备编辑控件…"):
    """Show existing native series first; prepare one inspector stage per turn."""
    from shiboken6 import isValid

    inspector_timer = getattr(group, '_inspector_timer', None)
    if inspector_timer is not None:
        inspector_timer.stop()
    queue=[group,*sources]
    group._source_inspector_queue=queue
    notice=getattr(group.main_window,'_notice',None)
    token=('inspector',group.id)
    if notice:notice.begin(token,message)
    guard=group._inspector_move_guard=InspectorMoveGuard(group)
    timer=QtCore.QTimer(group);timer.setInterval(0);group._batch_inspector_timer=timer
    def advance():
        if getattr(group,'_graph_disposed',False):
            timer.stop()
            if notice:notice.finish(token)
            return
        if guard.active():
            if timer.interval() == 0:
                timer.start(16)
            return
        if timer.interval() != 0:
            timer.start(0)
        # Drain cheap adjacent steps within a small budget. A fixed timer per
        # tiny step adds seconds of idle waits to a multi-curve document.
        started=monotonic()
        while monotonic()-started < .008:
            while queue:
                doc = queue[0]
                if not isValid(doc) or getattr(doc, '_graph_disposed', False):
                    queue.pop(0)
                    continue
                available = getattr(doc, 'inspector_source_available', None)
                if getattr(doc, '_inspector_initializing', False) and (available is None or available()):
                    break
                queue.pop(0)
            if not queue:
                timer.stop()
                if notice:notice.finish(token)
                return
            doc=queue[0];doc._advance_inspector();doc._inspector_timer.stop()
            # Insets can be recreated while a parent restores its settings.
            # Each inset owns its inspector timer and its ready callback.
            if hasattr(doc,'_inspector_error'):
                timer.stop()
                for pending_doc in queue:
                    if getattr(pending_doc, '_inspector_initializing', False):
                        pending_doc._inspector_initializing = False
                queue.clear()
                if notice:
                    notice.finish(token);notice.message('编辑控件初始化失败：'+doc._inspector_error)
                return
    timer.timeout.connect(advance);timer.start()


def add_column(doc, sheet, y, x=None, *, initial_style=None, initial_axes=None, refresh=True):
    from tailor.document_names import sources
    existing = sources(doc)
    found = next((p for p in existing if p.data_sheet is sheet and p.model.y_col == y), None)
    if found is not None:
        from tailor.element_actions import curve_visible
        curve_visible(doc, found, True)
        return doc
    x = x or (existing[0].model.x_col if existing else None)
    if x not in sheet.model.columnLabels():
        return None
    import copy
    if initial_style is None:
        from tailor.drawing_templates import for_new_series
        initial_style = for_new_series(existing[0].curve_style, len(existing))
    source = create_source(doc.main_window, sheet, x, y, initial_style=copy.deepcopy(initial_style),
                           defer_controls=not refresh)
    if source is None:
        return None
    from tailor.spreadsheet_model import Edit
    owner = doc.main_window
    if doc.presentation.multi:
        before = dict(doc.model._plots)
        doc.add_plot(source)
        if initial_axes:
            info=doc.model.get_plot_info(source)
            info.axis,info.x_axis=initial_axes
        after = dict(doc.model._plots)
        def restore(state):
            doc.model._plots = dict(state)
            if refresh:
                doc.refresh_ui()
                owner.refresh_project_tree()
            else:
                queue_result_curves_refresh(doc)
        if refresh:
            restore(after)
        sheet.model._record(Edit("新增绘制曲线", lambda: restore(before), lambda: restore(after), 4096))
        owner.mark_project_dirty()
        return doc
    placements=None
    if initial_axes:
        placements={doc:(doc.presentation.single_sides['y'],doc.presentation.single_sides['x']),source:initial_axes}
    group = create_group(owner, [doc, source], replace_doc=doc, placements=placements)
    def activate(target, other):
        tabs = owner.ui.tabWidget
        index = tabs.indexOf(other)
        if index < 0:
            return
        with QtCore.QSignalBlocker(tabs):
            owner.window_mode.forget(other)
            tabs.removeTab(index)
            other.hide()
            tabs.insertTab(index, target, target.name)
        if target is doc:doc._visible_graph_document=doc
        elif target is group:doc._visible_graph_document=group
        tabs.setCurrentWidget(target)
        target.refresh_ui()
        stage_pending_sources(target)
        owner.refresh_project_tree()
    sheet.model._record(Edit("新增绘制曲线", lambda: activate(doc, group), lambda: activate(group, doc), 4096))
    return group


def queue_result_curves_refresh(graph):
    timer = getattr(graph, "_result_curves_timer", None)
    if timer is None:
        timer = graph._result_curves_timer = QtCore.QTimer(graph, interval=0, singleShot=True)

        def refresh():
            if not getattr(graph, "_graph_disposed", False):
                graph.refresh_ui()
                graph.main_window.refresh_project_tree()
                stage_pending_sources(graph)

        timer.timeout.connect(refresh)
    timer.start()


def stage_pending_sources(graph):
    if not graph.presentation.multi:
        return
    sources = [source for source in graph.model._plots
               if source._inspector_initializing and source.inspector_source_available()]
    if not sources:
        return
    timer = getattr(graph, "_batch_inspector_timer", None)
    if timer is None or not timer.isActive():
        stage_inspectors(graph, sources)
        return
    queue = graph._source_inspector_queue
    for source in sources:
        if source not in queue:
            source._inspector_timer.stop()
            queue.append(source)


def add_processing_results(owner, payload, graph=None):
    """Attach numeric result series to graphs which actually use their source Y."""
    import json
    import numpy as np
    tabs = owner.ui.tabWidget
    graphs = [getattr(graph,'_visible_graph_document',graph)] if graph else [tabs.widget(i) for i in range(tabs.count())
              if hasattr(tabs.widget(i), "presentation") and not getattr(tabs.widget(i), "advanced_view", None)]
    pending = set()
    for bundle in payload:
        sheet = bundle["sheet"]
        keys = list(sheet.model.columnLabels())
        for key in bundle["keys"]:
            meta = sheet.model.column_metadata(keys.index(key))
            try:
                info = json.loads(meta.get("source") or "{}")
            except (ValueError, TypeError):
                continue
            slot = info.get("slot", "").rsplit(":", 1)[-1]
            if not info.get("column") or slot in {"X", "有效次数N"} or meta.get("role") in {"X", "XErr", "YErr"}:
                continue
            values = np.asarray(sheet.model.data_model.get_column(key))
            if len(values) <= 1 or np.count_nonzero(np.isfinite(values)) <= 1:
                continue
            for i, graph in enumerate(list(graphs)):
                from tailor.processing_controls import source_on_graph
                origin=source_on_graph(graph,sheet,info['column'])
                if origin is not None:
                    from tailor.graph_defaults import new_style
                    placement=graph.model.get_plot_info(origin) if graph.presentation.multi else None
                    axes=(placement.axis,placement.x_axis) if placement else (graph.presentation.single_sides['y'],graph.presentation.single_sides['x'])
                    result = add_column(graph, sheet, key, info.get("result_x") or info.get("x"),
                                        initial_style=new_style(), initial_axes=axes, refresh=False)
                    if result is not None:
                        pending.add(result)
                        graphs[i] = result
                        produced=next((s for s in result.model._plots if s.data_sheet is sheet and s.model.y_col==key),None) if result.presentation.multi else result
                        if produced is not None:
                            for other in bundle['keys']:
                                other_meta=sheet.model.column_metadata(list(sheet.model.columnLabels()).index(other))
                                if other_meta.get('role')=='YErr':
                                    produced.model.y_err_col=other
                                    if not produced._inspector_initializing:
                                        produced.refresh_from_source()
                                    break
    for graph in pending:
        graph.refresh_ui()
        stage_pending_sources(graph)
    if pending:
        owner.refresh_project_tree()


def transfer_processing(old,new):
    """Keep the current column-processing form when a single curve gains a series."""
    first=getattr(old,'processing_controls',None)
    second=getattr(new,'processing_controls',None)
    if first is None or second is None:return
    if getattr(first, '_lazy_pending', False):
        # No controls have been edited yet; preserve the model-facing target
        # without allocating two unopened inspectors just to copy defaults.
        second.targets = list(first.targets)
        second.category = first.category
        return
    # Reuse the input history's typed snapshot, including text constants and
    # the input-history baseline. A partial widget-type copy lost newer fields.
    second.input_history.restore(first.input_history.snapshot())
    second._workflow_loading=True
    try:
        second.selected_result=getattr(first,'selected_result',None)
        if first.category in second.methods:second.select_category(first.category)

        second.sync_objects_text()
        if old.property_tabs.currentWidget() is first:new.property_tabs.setCurrentWidget(second)
    finally:second._workflow_loading=False
