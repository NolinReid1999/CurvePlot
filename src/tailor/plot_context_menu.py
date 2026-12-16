"""Context actions resolved from the object under the pointer in a 2D plot."""

from functools import partial

from PySide6 import QtCore, QtGui, QtWidgets

from tailor import element_actions


def contains(item, pos):
    return item is not None and item.isVisible() and item.sceneBoundingRect().contains(pos)


def curve_at(plot, pos):
    view = plot.ui.plot_widget
    if not view.getViewBox().sceneBoundingRect().contains(pos):
        return None
    if plot.presentation.multi:
        sources = {series['data']: source for source, series in plot._series.items()}
        extra_items = [series['fit'] for series in plot._series.values()]
        extra_items.extend(item for item, _ in getattr(plot, '_fit_mirrors', {}).values())
    else:
        sources = {plot.plot: plot}
        extra_items = []
    items = dict.fromkeys([*view.getPlotItem().listDataItems(), *sources, *extra_items])
    for item in sorted(reversed(items), key=lambda entry: entry.zValue(), reverse=True):
        key = getattr(item, '_legend_key', '')
        if not hasattr(item, 'curve') or not item.isVisible() or (item not in sources and not key):
            continue
        line, scatter = item.curve, item.scatter
        on_line = (line.isVisible() and contains(line, pos)
                   and line.mouseShape().contains(line.mapFromScene(pos)))
        # pointsAt creates a SpotItem for every sample even when testing one pixel.
        on_marker = (not on_line and scatter.isVisible() and contains(scatter, pos)
                     and scatter._maskAt(scatter.mapFromScene(pos)).any())
        if on_line or on_marker:
            return ('curve', sources[item]) if item in sources else ('drawn', key)
    return None


def scene_target(plot, pos):
    legend = plot.presentation.legend_item
    if contains(legend, pos):
        for sample, label in legend.items:
            if sample.sceneBoundingRect().united(label.sceneBoundingRect()).contains(pos):
                key = getattr(sample.item, '_legend_key', None)
                if key:
                    return 'legend-row', key
        return 'legend', None
    for key, item in reversed(tuple(plot.annotations.items.items())):
        if contains(item, pos) and item.shape().contains(item.mapFromScene(pos)):
            return 'annotation', key
    measurements = getattr(plot, 'measurements', None)
    if measurements is not None:
        local = measurements.base.mapFromScene(pos)
        hits = [key for hit, key in reversed(measurements.hits)
                if key[0] in {'point', 'line'} and hit(local)]
        if hits:
            return 'measurement', next((key for key in hits if key[0] == 'point'), hits[0])
    for key, side in (('x', 'bottom'), ('y', 'left'), ('top', 'top'), ('right', 'right')):
        axis = plot.ui.plot_widget.getAxis(side)
        if not axis.isVisible():
            continue
        if contains(getattr(axis, 'factor_item', None), pos):
            return 'axis-factor', key
        if contains(axis.label, pos):
            return 'axis', key
        local = axis.mapFromScene(pos)
        if any(rect.contains(local) for rect in getattr(axis, '_curve_tick_text_rects', ())):
            return 'axis-ticks', key
        if getattr(axis, '_curve_axis_line', QtCore.QRectF()).contains(local):
            return 'axis-line', key
    return curve_at(plot, pos)


def activate(plot):
    from tailor.graph_focus import activate_inset, restore_main

    parent = getattr(plot, '_inset_parent', None)
    if parent is not None:
        activate_inset(parent, plot._inset_extras)
        return
    root = getattr(plot, '_embedded_parent', plot)
    restore_main(root)
    native = getattr(getattr(root, 'advanced_view', None), 'native', None)
    if native is not None and hasattr(plot, '_panel_id'):
        native.activate(plot._panel_id)


def select_target(plot, chosen):
    """Use the same scene highlight and inspector targets as ordinary selection."""
    activate(plot)
    kind, key = chosen or (None, None)
    plot.curve_selection.clear()
    plot.text_selection.select(None)
    if plot.annotations.selected is not None:
        plot.annotations.select(None)
    measurements = getattr(plot, 'measurements', None)
    if measurements is not None:
        measurements.select(None)
    collection = getattr(getattr(plot, 'extras', None), 'collection', None)
    if collection is not None and collection.selected is not None:
        collection.select(None)

    prefs = plot.preferences
    if kind in {'curve', 'drawn'}:
        prefs.select_curve('data' if kind == 'curve' else 'drawn', key)
    elif kind == 'annotation':
        plot.annotations.select(key)
    elif kind in {'legend', 'legend-row'}:
        prefs.select_curve('legend' if key is not None else 'legend_all', key)
        plot.text_selection.select('legend-row:' + key if key is not None else 'legend')
    elif kind in {'axis', 'axis-factor', 'axis-ticks', 'axis-line'}:
        controls = plot.axis_controls
        controls.select_axis(key, 'label' if kind == 'axis' else 'ticks')
        if kind == 'axis-line':
            prefs.select_curve('axis', key)
            plot.text_selection.select('axis:' + key)
        else:
            part = {'axis': 'label', 'axis-factor': 'factor', 'axis-ticks': 'ticks'}[kind]
            plot.text_selection.select(f'{key}_{part}')
            editor = controls.text_editor
            title = controls.current_label.text()
            if kind == 'axis-factor':
                from tailor.text_style_controls import font_spec

                cfg = plot.presentation.axes[key]
                editor = controls.factor_editor
                editor.load(cfg.get('factor_style') or font_spec(plot.curve_style, key + '_ticks'),
                            cfg.get('factor_text', ''))
                title = '轴端倍率'
            prefs.font_target = editor, title
            prefs._font_allowed = True
    elif kind == 'inset':
        key, part = key
        collection.select(key, part)
        prefs.select_curve('inset_' + part, None)
    elif kind == 'measurement':
        measurements.select(key)
    plot.quick_actions.sync()


def command(menu, title, callback, *, enabled=True):
    action = menu.addAction(title, lambda checked=False: callback())
    action.setEnabled(enabled)
    return action


def add_submenu(menu, title):
    # Keep the QMenu wrapper alive as long as the parent popup. On Windows,
    # the string overload can invalidate a submenu when its wrapper is collected.
    submenu = QtWidgets.QMenu(title, menu)
    menu.addMenu(submenu)
    if not hasattr(menu, '_plot_submenus'):
        menu._plot_submenus = []
    menu._plot_submenus.append(submenu)
    return submenu


def options(menu, title, choices, current, choose):
    submenu = add_submenu(menu, title)
    group = QtGui.QActionGroup(submenu)
    for label, value in choices:
        action = command(submenu, label, partial(choose, value))
        action.setCheckable(True)
        action.setChecked(value == current)
        group.addAction(action)


def open_section(plot, page, title):
    from tailor.text_style_controls import reveal_section

    plot.preferences.return_to_inspector()
    reveal_section(plot, page, title)


def locate_column(plot, column):
    model, key = column
    sheet = next((s for s in plot.main_window.get_data_sheets() if s.model is model), None)
    if sheet is None or key not in model.columnLabels():
        return
    plot.main_window.ui.tabWidget.setCurrentWidget(sheet)
    index = list(model.columnLabels()).index(key)
    view = sheet.ui.data_view
    row = max(0, view.currentIndex().row())
    view.setCurrentIndex(sheet.page_model.index(row, index))
    view.reveal_column(index)
    view.setFocus()


def line_options(menu, plot, target):
    from tailor.line_styles import LINE_STYLES

    prefs = plot.preferences
    style = prefs.curve_style(target)

    def apply(field, value):
        if prefs.curve_target != target:
            prefs.select_curve(*target)
        prefs.apply_curve({field: value})

    def color():
        chosen = QtWidgets.QColorDialog.getColor(QtGui.QColor(style.color), plot, '曲线颜色')
        if chosen.isValid():
            apply('color', chosen.name())

    if style.mode != 'scatter':
        options(menu, '线型', LINE_STYLES, style.line_style, partial(apply, 'line_style'))
        options(menu, '线宽', [(f'{n:g}', n) for n in (1, 1.5, 2, 3, 4, 5)], style.line_width,
                partial(apply, 'line_width'))
    if style.mode in {'scatter', 'line_scatter'}:
        options(menu, '标记大小', [(str(n), n) for n in (3, 5, 7, 9, 12)], style.marker_size,
                partial(apply, 'marker_size'))
    command(menu, '曲线颜色…', color)


def curve_menu(menu, plot, kind, key):
    from tailor.choice_catalog import curve_column
    from tailor.fit_workflow import fit_owner

    target = ('data' if kind == 'curve' else 'drawn', key)
    command(menu, '修改线条样式…', partial(plot.preferences.select_curve, *target, True))
    line_options(menu, plot, target)
    if kind == 'curve':
        if plot.presentation.multi:
            info = plot.model.get_plot_info(key)
            xside, yside = info.x_axis, info.axis
        else:
            xside, yside = (plot.presentation.single_sides[axis] for axis in ('x', 'y'))
        assign = partial(plot.axis_controls.assign_curve_sides, key)
        sides = add_submenu(menu, '曲线所属坐标轴')
        options(sides, 'X 轴', [('下 X 轴', 'bottom'), ('上 X 轴', 'top')], xside,
                lambda side: assign(side, yside))
        options(sides, 'Y 轴', [('左 Y 轴', 'left'), ('右 Y 轴', 'right')], yside,
                lambda side: assign(xside, side))

    column = ((key.data_sheet.model, key.model.y_col) if kind == 'curve'
              else curve_column(plot, key))
    if column and column[1] in column[0].columnLabels():
        command(menu, '定位到数据列', partial(locate_column, plot, column))
    fitted = fit_owner(plot, key) if kind == 'drawn' else None
    if (fitted and fitted[1] is not None and ':component:' not in key
            and not key.startswith('component:')):
        return '删除拟合结果（保留数据列）'
    return '仅从图中删除曲线'


def annotation_menu(menu, plot, key):
    record = plot.annotations.current(key)
    if record is None:
        return False

    def text():
        plot.annotations.select(key)
        plot.preferences.open_font(plot.annotation_font_editor, '文字标注')

    def style():
        plot.annotations.select(key)
        plot.preferences.select_curve('annotation', key, True)

    locked = record['locked']
    if record['kind'] == 'text':
        command(menu, '编辑标注文字…', text, enabled=not locked)
    if record['kind'] != 'image':
        command(menu, '修改标注样式…', style, enabled=not locked)
    command(menu, '位置与坐标…', partial(plot.quick_actions.jump, '位置与坐标'))
    layers = add_submenu(menu, '标注层级')
    records = plot.annotations.records
    index, last = records.index(record), len(records) - 1
    for title, delta, available in (('上移一层', 1, index < last), ('置于顶层', last - index, index < last),
                                    ('下移一层', -1, index > 0), ('置于底层', -index, index > 0)):
        command(layers, title, partial(plot.annotations.reorder, delta), enabled=available and not locked)
    command(menu, '复制标注', plot.annotations.panel.copy_annotation)
    command(menu, '在图中复制一份', plot.annotations.duplicate)
    command(menu, '解锁标注' if locked else '锁定标注',
            lambda: plot.annotations.replace({**plot.annotations.current(key), 'locked': not locked}))
    return locked


def legend_menu(menu, plot, kind, key):
    from tailor.text_style_controls import legend_rows
    from tailor.ui_widgets import data_index

    controls = plot.legend_controls
    target = ('legend' if key is not None else 'legend_all', key)

    def place(position):
        controls.position.setCurrentIndex(data_index(controls.position, position))
        controls.position_changed()

    command(menu, '修改图例样式…', partial(plot.preferences.select_curve, *target, True))
    command(menu, '编辑图例文字…' if kind == 'legend-row' else '修改图例字体…',
            partial(plot.preferences.open_font, controls.editor, controls.target.currentText()))
    if kind == 'legend-row':
        keys = [entry for entry, _, _ in legend_rows(plot)]
        if key in keys:
            index = keys.index(key)
            command(menu, '上移图例条目', partial(controls.move_entry, key, -1), enabled=index > 0)
            command(menu, '下移图例条目', partial(controls.move_entry, key, 1), enabled=index < len(keys) - 1)
        command(menu, '隐藏整个图例', partial(element_actions.change_legend, plot, False))
    else:
        positions = [(controls.position.itemText(i), controls.position.itemData(i))
                     for i in range(controls.position.count()) if controls.position.itemData(i) != '__custom__']
        options(menu, '图例位置', positions, plot.presentation.legend.get('position'), place)
    command(menu, '新增图例条目', controls.add_entry)
    command(menu, '图例设置…', partial(open_section, plot, plot.preferences.graph, '图例'))


def axis_menu(menu, plot, kind, key):
    controls = plot.axis_controls
    if kind == 'axis':
        command(menu, '编辑轴标题…', partial(controls.open_font, 'label'))
    elif kind == 'axis-factor':
        command(menu, '编辑轴端倍率…', plot.preferences.open_font)
    elif kind == 'axis-ticks':
        command(menu, '修改刻度字体…', partial(controls.open_font, 'ticks'))
    else:
        command(menu, '修改坐标轴样式…', partial(plot.preferences.select_curve, 'axis', key, True))
    for section in ('范围与比例', '标题与轴线', '高级刻度格式', '网格'):
        command(menu, section + '…', partial(open_section, plot, controls, section))


def background_menu(menu, plot):
    from tailor.annotations import KINDS

    rail = plot.quick_actions
    controls = plot.main_window.tab_controls
    for title, action in (('撤销', controls.undo), ('重做', controls.redo)):
        command(menu, title, action.trigger, enabled=action.isEnabled())
    menu.addSeparator()
    if not getattr(plot, '_inset_parent', None):
        rail.element_actions.fill_curve_menu(add_submenu(menu, '添加曲线'))
    annotations = add_submenu(menu, '添加标注')
    for kind, title in KINDS.items():
        command(annotations, title, partial(plot.annotations.arm, kind))
    command(menu, '粘贴标注', plot.annotations.panel.paste_annotation,
            enabled=QtWidgets.QApplication.clipboard().text().startswith('Curve 标注\n'))
    command(menu, '添加局部放大', rail.add_inset, enabled=rail.buttons['inset'].isEnabled())

    axes = add_submenu(menu, '坐标轴与网格')
    for title in ('范围与比例', '标题与轴线', '网格'):
        command(axes, title + '…', partial(open_section, plot, plot.axis_controls, title))
    if rail.buttons['right_axis'].isEnabled():
        title = '隐藏右 Y 轴与标题' if rail.buttons['right_axis'].isChecked() else '显示右 Y 轴与标题'
        command(axes, title, rail.enable_right_axis)
    legend = add_submenu(menu, '图例')
    state = plot.presentation.legend
    if not state.get('deleted'):
        show = not state.get('visible', True)
        command(legend, '显示图例' if show else '隐藏图例', partial(element_actions.change_legend, plot, show))
    command(legend, '新增图例条目', plot.legend_controls.add_entry)
    command(legend, '图例设置…', partial(open_section, plot, plot.preferences.graph, '图例'))

    if rail.buttons['point'].isEnabled():
        point = rail.buttons['point']
        command(menu, '退出点击选点' if point.isChecked() else '点击选点', point.click)
    command(menu, '恢复默认视图', rail.reset_view)
    command(menu, '绘图模板…', rail.open_templates)
    if not getattr(plot, '_inset_parent', None):
        export = add_submenu(menu, '导出图形')
        command(export, '默认格式…', plot.main_window.export_graph)
        for extension in ('PNG', 'SVG', 'PDF'):
            command(export, extension + '…', partial(plot.main_window.export_graph, '.' + extension.lower()))


class PlotContextMenu(QtCore.QObject):
    def __init__(self, plot):
        super().__init__(plot)
        self.plot = plot
        self.view = plot.ui.plot_widget
        self.view.setMenuEnabled(False)
        self.view.viewport().installEventFilter(self)

    def context_target(self, pos):
        from tailor.graph_focus import inset_contains
        from tailor.inset_collection import entries

        plot = self.plot
        collection = getattr(getattr(plot, 'extras', None), 'collection', None)
        frame = collection.frame_at(pos) if collection is not None else None
        if frame:
            extra, part = frame
            return plot, ('inset', (extra.cfg['inset']['id'], part))
        for extra in reversed(entries(plot)):
            child = getattr(extra, 'inset_doc', None)
            if (child is not None and hasattr(child, 'preferences')
                    and not getattr(child, '_inspector_initializing', False) and inset_contains(extra, pos)):
                plot = child
                break
        return plot, scene_target(plot, pos)

    def eventFilter(self, watched, event):
        if (event.type() != QtCore.QEvent.ContextMenu
                or getattr(self.plot, '_graph_disposed', False)
                or getattr(self.plot, '_inspector_initializing', False)
                or not hasattr(self.plot, 'preferences')):
            return False
        if event.reason() == QtGui.QContextMenuEvent.Reason.Keyboard:
            plot = element_actions.action_document(self.plot)
            chosen = element_actions.target(plot)
            if chosen and chosen[0] == 'inset':
                chosen = ('inset', (chosen[1], 'plot'))
        else:
            plot, chosen = self.context_target(self.view.mapToScene(event.pos()))
            select_target(plot, chosen)
        menu = self.build_menu(plot, chosen)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPos())
        event.accept()
        return True

    def build_menu(self, plot, chosen):
        menu = QtWidgets.QMenu(self.view)
        menu.setProperty('curvePlotContext', True)

        kind, key = chosen or (None, None)
        labels = {'curve': '曲线', 'drawn': '曲线', 'annotation': '标注',
                  'legend': '图例', 'legend-row': '图例条目', 'axis': '轴标题',
                  'axis-factor': '轴端倍率', 'inset': '局部放大'}
        locked = False
        delete = None
        if kind in {'curve', 'drawn'}:
            delete = curve_menu(menu, plot, kind, key)
        elif kind == 'annotation':
            locked = annotation_menu(menu, plot, key)
        elif kind in {'legend', 'legend-row'}:
            legend_menu(menu, plot, kind, key)
        elif kind in {'axis', 'axis-factor', 'axis-ticks', 'axis-line'}:
            axis_menu(menu, plot, kind, key)
        elif kind == 'inset':
            key, part = key
            chosen = kind, key

            def inset_style():
                collection = plot.extras.collection
                collection.select(key, part, reveal=True)
                collection.open_preference()

            command(menu, '修改局部放大样式…', inset_style)
            command(menu, '局部放大设置…', partial(open_section, plot, plot.preferences.graph, '局部放大'))
        elif kind == 'measurement':
            labels[kind] = '参考点' if key[0] == 'point' else '参考线'

            def reference_style():
                plot.measurements.select(key)
                plot.measurements.edit_style(key[0])

            command(menu, '修改样式…', reference_style)
            command(menu, '位置与坐标…', partial(plot.quick_actions.jump, '位置与坐标'))

        label = labels.get(kind)
        if label is not None:
            menu.addSeparator()
            command(menu, '隐藏' + label, partial(element_actions.hide, plot, chosen))
            command(menu, delete or '删除' + label, partial(element_actions.remove, plot, chosen, delete_data=False),
                    enabled=not locked)

        if not menu.actions():
            background_menu(menu, plot)
        menu.addSeparator()
        command(menu, '已隐藏元素…', partial(element_actions.menu, plot, 'hidden'))
        return menu
