"""Reuse each native PlotTab fitter inside a multi-curve graph inspector."""
import copy
from types import SimpleNamespace
from PySide6 import QtCore,QtWidgets
from tailor.graph_defaults import derived_width
from tailor.graph_controls import row
from tailor.compact_controls import equal_row,toggle_button
from tailor.element_button_group import ElementButtons


def reset_new(plot):
    plot.fit_actions.modify_id=plot.fit_actions.current_id=None
    plot.active_fit_id=None
    plot.model.best_fit=None
    plot.model.fit_preset_key=None
    plot.model.update_model_expression('')
    plot.model._parameters={}
    plot.preset_controls._custom_selected=False
    plot.preset_controls.manual_family=None
    plot.preset_controls.initial.clear()
    plot.preset_controls.live_fit.clear()
    plot.preset_controls.manual_peaks.reset()
    with QtCore.QSignalBlocker(plot.preset_controls.manual_peaks.button):
        plot.preset_controls.manual_peaks.button.setChecked(False)
    plot.preset_controls.sync_model()
    plot.update_model_widget();plot.update_model_curves();plot.plot_best_fit();plot.fit_actions.sync()
    plot.ui.result_box.clear()
    host=getattr(plot,'_fit_host',None)
    if host is not None:host.draw_plot()


def build_single(plot, fit, use_range):
    from tailor.column_titles import display
    from tailor.workflow_header import header_row
    from tailor.fold_panel import compact, normalize_control_heights

    choice=QtWidgets.QComboBox()
    choice.addItem('—',None)
    choice.addItem(display(plot.data_sheet.model,plot.model.y_col),plot)
    choice.setCurrentIndex(1)
    plot.fit_curve_choice=choice
    plot.fit_curve_row=header_row('选择曲线',choice)
    plot.fit_all_data=toggle_button('全部数据')
    plot.fit_current_data=toggle_button('当前X轴')
    ranges=QtWidgets.QButtonGroup(fit)
    plot.fit_range_buttons=ranges
    plot.fit_all_data.setChecked(not plot.model._use_fit_domain)
    plot.fit_model_row=header_row('选择模型',plot.preset_controls.selector,plot.preset_controls.help_button)
    previous=plot.fit_header
    fit.layout().removeWidget(previous);previous.hide()
    plot.fit_header=fit.pin_header(plot.fit_curve_row,plot.fit_model_row)
    choice.activated.connect(lambda index:set_source_enabled(plot,choice.itemData(index) is not None))
    fit.layout().setSpacing(0)
    from tailor.axis_shared_controls import replace_contents
    layout,_=replace_contents(fit,'参数与执行')
    peaks=plot.preset_controls.manual_peaks
    layout.addWidget(plot.preset_controls.linear_row)
    plot.preset_controls.sync_linear()
    layout.addWidget(plot.ui.parameter_box)
    layout.addWidget(plot.preset_controls.variant_row)
    plot.ui.formLayout_4.removeWidget(plot.ui.show_initial_fit)
    layout.addWidget(equal_row(plot.ui.show_initial_fit, plot.preset_controls.guess_button))
    layout.addWidget(row(peaks.button, plot.preset_controls.solver_button))
    peaks.widget.hide()
    actions=ElementButtons(plot,'fit',add=lambda:reset_new(plot))
    plot.fit_actions.actions=actions
    layout.addWidget(plot.ui.fit_button)
    plot.fit_result_choice=QtWidgets.QComboBox()
    plot.fit_result_choice.setMinimumWidth(0)
    result_layout,result_record=replace_contents(fit,'拟合结果')
    result_layout.addWidget(row('选择结果',plot.fit_result_choice))
    plot.fit_open_result=QtWidgets.QPushButton('跳转到拟合结果页')
    plot.fit_open_result.clicked.connect(lambda:open_result(plot))
    result_layout.addWidget(equal_row(plot.fit_open_result,actions))
    normalize_control_heights(result_record[3])
    plot.fit_result_choice.activated.connect(lambda index:choose_result(plot,index))
    sheet=plot.data_sheet.model
    for signal in (sheet.headerDataChanged,sheet.modelReset,sheet.columnsMoved,sheet.columnsInserted,sheet.columnsRemoved):
        signal.connect(plot.fit_actions.refresh_result_choices)
    layout, _ = replace_contents(fit, '拟合范围')
    custom = toggle_button('自定义')
    plot.custom_fit_range = custom
    buttons = (plot.fit_all_data, plot.fit_current_data, custom)
    for button in buttons:
        ranges.addButton(button)
        button.setMinimumWidth(0)
        button.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    fields = (plot.ui.fit_start_box, plot.ui.fit_end_box)
    for field in fields:
        field.setMinimumWidth(0)
        field.setMaximumWidth(16777215)

    # Only leading titles share the card's label column. The inline
    # start/end labels use natural glyph spacing next to their own fields.
    pairs = []
    for title, field in zip(('起点', '终点'), fields, strict=True):
        label = QtWidgets.QLabel(title)
        pair = row(label, field)
        label.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Preferred)
        pairs.append(pair)
    limits = row(*pairs)
    body = QtWidgets.QWidget()
    grid = QtWidgets.QGridLayout(body)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setColumnStretch(1, 1)
    grid.addWidget(QtWidgets.QLabel('范围'), 0, 0)
    grid.addWidget(row(*buttons), 0, 1)
    grid.addWidget(limits, 1, 1)
    grid.addWidget(QtWidgets.QLabel('曲线范围'), 2, 0)
    grid.addWidget(plot.ui.draw_curve_option, 2, 1)
    layout.addWidget(body)
    compact(body)
    plot.fit_range_row = body

    using_current = False

    def sync_range(*, restored=False):
        nonlocal using_current
        if restored:
            using_current = False
        if not plot.model.get_fit_domain_enabled():
            selected = plot.fit_all_data
        else:
            selected = plot.fit_current_data if using_current else custom
        selected.setChecked(True)
        limits.setVisible(selected is custom)

    plot.sync_fit_range_mode = sync_range
    plot.use_current_fit_range = use_range

    def set_domain(enabled):
        nonlocal using_current
        using_current = False
        plot.model.set_fit_domain_enabled(enabled)
        plot.update_fit_domain_from_model()
        plot.update_model_curves()
        plot.main_window.mark_project_dirty()

    def current_data():
        nonlocal using_current
        using_current = use_range()
        sync_range()

    def manual_range():
        nonlocal using_current
        if plot._fit_range_loading:
            return
        using_current = False
        plot.model.set_fit_domain_enabled(True)
        with QtCore.QSignalBlocker(plot.ui.use_fit_domain):
            plot.ui.use_fit_domain.setChecked(True)
        sync_range()

    for field in fields:
        field.sigValueChanging.connect(manual_range)
    plot.fit_all_data.clicked.connect(lambda: set_domain(False))
    plot.fit_current_data.clicked.connect(current_data)
    custom.clicked.connect(lambda: set_domain(True))
    sync_range()

    # Independent result notebook already owns one tab per saved fit.
    titles=['拟合函数','拟合范围','参数与执行','拟合结果','误差棒']
    fit.sections.sort(key=lambda r:titles.index(r[1].property('sectionTitle')) if r[1].property('sectionTitle') in titles else len(titles))
    for i,record in enumerate(fit.sections):
        fit.open_layout.removeWidget(record[0]);fit.open_layout.insertWidget(i,record[0])
    peaks.sync()
    refresh_results(plot)


def fit_context(plot):
    from shiboken6 import isValid

    active = plot.main_window.ui.tabWidget.currentWidget()
    if plot.presentation.multi or active is plot:
        return plot
    if (getattr(getattr(active, "presentation", None), "multi", False)
            and plot in active.model._plots):
        return active
    host = getattr(plot, "_fit_host", None)
    if (host is not None and isValid(host) and not getattr(host, "_graph_disposed", False)
            and plot in host.model._plots):
        return host
    return plot


def result_sources(plot):
    host = fit_context(plot)
    return list(host.model._plots) if host.presentation.multi else [plot]


def restore_standalone_page(plot):
    if plot.main_window.ui.tabWidget.currentWidget() is not plot:
        return
    saved = getattr(plot, "_standalone_fit_layout", None)
    if saved is None:
        return
    page = plot.fit_actions.page
    tabs = plot.property_tabs
    if tabs.indexOf(page) >= 0:
        return
    index, margins = saved
    with QtCore.QSignalBlocker(tabs):
        tabs.insertTab(index, page, "拟合")
    plot.fit_curve_row.show()
    plot.fit_header.layout().setContentsMargins(margins)
    if hasattr(plot, "_fit_host"):
        del plot._fit_host
    if hasattr(plot, "extras"):
        plot.extras.bands.mount(page)
    refresh_results(plot, plot)


def set_source_enabled(source,enabled):
    source.fit_range_row.setEnabled(enabled)
    source.fit_model_row.setEnabled(enabled)
    for record in source.fit_actions.page.sections:
        if record[1].property('sectionTitle') not in {'拟合结果','置信带与预测带'}:record[3].setEnabled(enabled)
    if enabled:source.preset_controls.sync_model()
    else:
        with QtCore.QSignalBlocker(source.preset_controls.selector):
            source.preset_controls.selector.setCurrentIndex(0)
    if hasattr(source,'error_controls'):
        if enabled:source.error_controls.sync()
        else:
            for box in (source.error_controls.x,source.error_controls.y):
                with QtCore.QSignalBlocker(box):box.setCurrentIndex(max(0,box.findData(None)))


def refresh_results(plot, host=None):
    if not hasattr(plot,'fit_result_choice'):return
    from tailor.choice_catalog import fit_entries, source_visible, sync_choices
    from tailor.column_titles import display
    choice=plot.fit_result_choice
    selected=plot.fit_actions.current()
    if host is None:
        host = fit_context(plot)
    if not host.presentation.multi:
        selector=plot.fit_curve_choice
        label = display(plot.data_sheet.model, plot.model.y_col)
        rows = [('—', None)]
        if label and source_visible(plot, plot):
            rows.append((label, plot))
        enabled = sync_choices(selector, rows, selector.currentData()) is plot
        if plot.fit_range_row.isEnabled() != enabled:
            set_source_enabled(plot, enabled)
    wanted = (plot, selected["id"]) if selected is not None else None
    rows = [('—', None), *((caption, (source, record["id"]))
                            for source, record, caption in fit_entries(host))]
    visible_selected = sync_choices(choice, rows, wanted) is not None
    if not visible_selected and (plot.fit_actions.current_id is not None or plot.fit_actions.modify_id is not None):
        plot.fit_actions.current_id=plot.fit_actions.modify_id=None
        if plot._fit_job is None:plot.ui.fit_button.setText('执行拟合')
    plot.fit_open_result.setEnabled(visible_selected)
    plot.fit_actions.actions.sync()


def choose_result(plot,index):
    request = plot._fit_choice_request = object()
    selected=plot.fit_result_choice.itemData(index)
    if selected is None:
        plot.fit_actions.modify_id=plot.fit_actions.current_id=None
        host=fit_context(plot)
        host.curve_selection.select(None)
        plot.fit_actions.sync()
        return
    source,identifier=selected
    host=fit_context(plot)
    def select():
        if request is not plot._fit_choice_request or getattr(host, "_graph_disposed", False) or (host.presentation.multi and
                (not host.fit_router.displayed() or source not in host.model._plots)):
            return
        if getattr(source,'_inspector_initializing',False):
            QtCore.QTimer.singleShot(30,plot,select)
            return
        if host.presentation.multi:source._fit_host=host
        source.fit_actions.select(identifier, edit=True, reveal=False)
    select()


def open_result(plot):
    record=plot.fit_actions.current()
    if record is not None:
        from tailor.fit_results import show_result
        show_result(plot,record)


class FitRouter(QtWidgets.QWidget):
    def __init__(self,graph):
        super().__init__(graph)
        self.graph=graph;self.bound={}
        self._result_source = None
        self._editing_source = None
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.choice=QtWidgets.QComboBox()
        header=QtWidgets.QWidget(self)
        header_layout=QtWidgets.QVBoxLayout(header)
        header_layout.setContentsMargins(20,4,18,0)
        header_layout.setSpacing(6)
        from tailor.workflow_header import header_row
        from tailor.batch_fit_controls import BatchFitControls
        self.batch = BatchFitControls(self)
        source_row = header_row('选择曲线', self.choice, self.batch.button)
        source_row.layout().setStretchFactor(self.choice, 2)
        header_layout.addWidget(source_row)
        layout.addWidget(header)
        self.stack=QtWidgets.QStackedWidget();layout.addWidget(self.stack)
        self.choice.activated.connect(self.choose_source)
        graph.property_tabs.currentChanged.connect(self.activate)
        self.refresh()

    def refresh(self):
        from tailor.column_titles import display
        from tailor.choice_catalog import sorted_sources, sync_choices
        old=self.choice.currentData()
        rows = [('—', None)]
        for source in sorted_sources(self.graph):
            model = source.data_sheet.model
            keys = list(model.columnLabels())
            if source.model.y_col not in keys:
                continue
            if model.column_metadata(keys.index(source.model.y_col)).get('source', '').startswith('fit:'):
                continue
            rows.append((display(model, source.model.y_col), source))
        current = getattr(getattr(self.graph, 'curve_selection', None), 'current', None)
        wanted = old or current
        if wanted is None and self._result_source is None and len(rows) == 2:
            wanted = rows[1][1]
        sync_choices(self.choice, rows, wanted)
        if self.batch.job is None:
            self.batch.button.setEnabled(self.choice.count() > 2)
        self.choose()

    def choose_source(self, *_):
        self._result_source = None
        self.choose(force=True)

    def refresh_result_choice(self):
        for source in self.graph.model._plots:
            actions = getattr(source, "fit_actions", None)
            if actions is not None and actions.page is self.stack.currentWidget():
                refresh_results(source, self.graph)
                break

    def activate(self,*args):
        if self.graph.property_tabs.currentWidget() is self:
            self.choose(force=True)

    def displayed(self):
        root=self.graph
        while getattr(root,'_inset_parent',None) is not None or getattr(root,'_embedded_parent',None) is not None:
            root=getattr(root,'_inset_parent',None) or root._embedded_parent
        return root.main_window.ui.tabWidget.currentWidget() is root

    def choose(self,*args,force=False):
        if not force and not self.displayed():return
        if not force:
            # Creating or refreshing an inactive inset must never steal the
            # parent's live fitting page or replace its viewport context.
            if self.graph.property_tabs.currentWidget() is not self:return
        source=self.choice.currentData()
        enabled=source is not None
        if source is None:
            source = self._result_source
            if source not in self.graph.model._plots:
                source = self.choice.itemData(1) if self.choice.count() > 1 else None
                if source is None:
                    from tailor.choice_catalog import fit_entries
                    source = next((owner for owner, _, _ in fit_entries(self.graph)), None)
        if source is None:
            self.stack.hide()
            return
        if source.__dict__.get('_native_source_pending', False):
            source.ensure_native_source(deferred=True)
        elif hasattr(source, 'ensure_source_inspector'):
            source.ensure_source_inspector()
        if getattr(source,'_inspector_initializing',False):
            # A delayed request belongs to the visible document, not to an
            # inspector that was active before a rapid graph/tab switch.
            QtCore.QTimer.singleShot(30,self,lambda:self.choose(force=force) if self.displayed() else None);return
        source._fit_host=self.graph
        page=source.fit_actions.page
        page.set_order_page("plot", "拟合")
        index = source.property_tabs.indexOf(page)
        if index >= 0:
            source._standalone_fit_layout = index, source.fit_header.layout().contentsMargins()
        previous = self._editing_source
        if self.stack.indexOf(page)<0:
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self._editing_source = source
        if previous is not None and previous is not source:
            if previous in self.graph.model._plots and previous.ui.show_initial_fit.isChecked():
                with QtCore.QSignalBlocker(source.ui.show_initial_fit):
                    source.ui.show_initial_fit.setChecked(True)
            source._parameter_preview_rearmed = True
            source.plot_initial_model()
        self.stack.show()
        source.fit_curve_choice.parentWidget().hide()
        source.fit_header.layout().setContentsMargins(20,6,18,4)
        if source.fit_range_row.isEnabled() != enabled:
            set_source_enabled(source, enabled)
        bands=getattr(getattr(self.graph,'extras',None),'bands',None)
        if bands is not None:bands.mount(page)
        refresh_results(source, self.graph)
        if source not in self.bound:
            source.data_refreshed.connect(self.graph.queue_source_draw)
            source.labels_refreshed.connect(self.refresh)
            self.bound[source]=True

    def select_source(self,source, *, result=False):
        index=self.choice.findData(source)
        if index < 0 and (not result or source not in self.graph.model._plots):
            return
        self._result_source = source if index < 0 else None
        self.choice.setCurrentIndex(max(0, index))
        self.choose(force=True)


def fit_owner(graph,key):
    if not graph.presentation.multi:
        if key=='fit':return graph,graph.active_fit_id
        if key.startswith('fit:'):
            try:return graph,int(key.split(':')[1])
            except ValueError:return None
        if key.startswith('component:'):return graph,graph.active_fit_id
    parts=key.split(':')
    if len(parts)>=3 and parts[0]=='plot' and parts[2]=='fit':
        source=next((s for s in graph.model._plots if str(s.id)==parts[1]),None)
        if source is not None:
            return source,int(parts[3]) if len(parts)>3 else source.active_fit_id
    return None


def fit_curve_key(graph, source, identifier, component=None):
    """Resolve a stored result to its current canvas slot."""
    prefix = f"plot:{source.id}:" if graph.presentation.multi else ""
    if component is not None:
        if prefix:
            return f"{prefix}fit:{identifier}:component:{component}"
        return f"component:{component}" if source.active_fit_id == identifier else None
    return f"{prefix}fit" if source.active_fit_id == identifier else f"{prefix}fit:{identifier}"


def pick(graph,key,item,event=None):
    target=fit_owner(graph,key)
    if not target:return False
    from tailor.point_inspector import intercept_curve
    if intercept_curve(graph, key, event):return True
    source,result_id=target
    in_preferences = graph.preferences.preference_mode() is not None
    if event is not None:graph.curve_selection._handled_click=event
    if result_id is None:return False
    from tailor.manual_peaks import picking
    if picking(graph):return True
    if graph.presentation.multi:
        graph.fit_router.select_source(source)
        source._fit_host=graph
    component = "component:" in key
    if not (component and source.active_fit_id == result_id == source.fit_actions.modify_id):
        source.fit_actions.select(result_id, edit=True, reveal=False)
    from tailor.preference_pages import available_curves
    if not component:
        key = f'plot:{source.id}:fit' if graph.presentation.multi else 'fit'
    if in_preferences:
        graph.preferences.select_curve('drawn', key, True)
        return True
    item=available_curves(graph).get(key,(item,None))[0]
    graph._selected_drawn_key=key
    graph.annotations.select(None);graph.text_selection.select(None)
    graph.curve_selection.current=None;graph.curve_selection.override_item=item;graph.curve_selection.refresh()
    graph.preferences.remember_curve_target('drawn', key)
    graph.preferences._curve_allowed=True
    graph.preferences.refresh_targets()
    if component:
        graph.preferences.sync_curve_context('drawn', key)
    return True


def has_visible_fit(source):
    return (any(not record.get("hidden", False) for record in source.fit_records)
            or getattr(source, "_variant_fit_result", None) is not None)


def mirror_results(graph):
    import numpy as np
    import pyqtgraph as pg
    from tailor.series_colors import fit_colour
    registry=getattr(graph,'_fit_mirrors',{})
    graph._fit_mirrors=registry
    wanted=set()
    for source,info in graph.model._plots.items():
        series=graph._series.get(source)
        if not series:continue
        box=series['box']
        for record in source.fit_records:
            if record['id']==source.active_fit_id:continue
            key=f"plot:{source.id}:fit:{record['id']}";wanted.add(key)
            if key not in registry:
                item=pg.PlotDataItem(pen=pg.mkPen(info.color,width=derived_width(graph)))
                item._legend_key=key;item.setZValue(11 if ':component:' in key else 10);box.addItem(item);registry[key]=(item,box)
            elif registry[key][1] is not box:
                item,previous=registry[key];previous.removeItem(item);box.addItem(item);registry[key]=(item,box)
            item=registry[key][0];item.setData(record['curve_x'],record['curve_y'],pen=pg.mkPen(fit_colour(graph,source,record['id']),width=derived_width(graph)))
            item.setLogMode(graph.presentation.axes['top' if info.x_axis=='top' else 'x']['log'],graph.presentation.axes['right' if info.axis=='right' else 'y']['log'])
            item.setVisible(not record.get('hidden', False))
            graph.presentation.legend_item.addItem(item,record['name'])
        for i,component in enumerate(getattr(source,'_component_curves',[]),1):
            if source.active_fit_id is None:continue
            key=f'plot:{source.id}:fit:{source.active_fit_id}:component:{i}';wanted.add(key)
            if key not in registry:
                item=pg.PlotDataItem(pen=pg.mkPen(info.color,width=derived_width(graph),style=QtCore.Qt.DashLine))
                item._legend_key=key;item.setZValue(11 if ':component:' in key else 10);box.addItem(item);registry[key]=(item,box)
            elif registry[key][1] is not box:
                item,previous=registry[key];previous.removeItem(item);box.addItem(item);registry[key]=(item,box)
            item=registry[key][0]
            item.setData(component.xData,component.yData,pen=pg.mkPen(fit_colour(graph,source,source.active_fit_id,i),width=derived_width(graph),style=QtCore.Qt.DashLine))
            item.setLogMode(graph.presentation.axes['top' if info.x_axis=='top' else 'x']['log'],graph.presentation.axes['right' if info.axis=='right' else 'y']['log'])
            active=next((r for r in source.fit_records if r['id']==source.active_fit_id),{})
            item.setVisible(not active.get('hidden', False))
            from tailor.fit_results import curve_column
            from tailor.column_titles import remark
            column = curve_column(active, key)
            caption = remark(source.data_sheet.model, column) if column in source.data_sheet.model.columnLabels() else f'分峰{i}'
            graph.presentation.legend_item.addItem(item, caption)
    for key in list(registry):
        if key not in wanted:
            item,box=registry.pop(key);box.removeItem(item)
