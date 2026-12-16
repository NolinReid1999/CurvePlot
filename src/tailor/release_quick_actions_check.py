"""Exercise the Windows release's quick-action buttons on a disposable project."""

import sys
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from tailor.drawing_template_page import TemplateGallery
from tailor.drawing_templates import RESOURCES, builtins
from tailor.element_actions import InspectorMenu
from tailor.windows_package import application_updater


def run(owner, directory):
    directory.mkdir(parents=True, exist_ok=True)
    app = QtWidgets.QApplication.instance()
    assert app.platformName() == 'windows'
    errors, exercised = [], set()
    original_hook = sys.excepthook
    original_save_dialog = QtWidgets.QFileDialog.getSaveFileName
    sys.excepthook = lambda *args: errors.append(''.join(traceback.format_exception(*args)))

    def wait(condition):
        deadline = QtCore.QDeadlineTimer(30000)
        while not condition():
            assert not errors, errors
            if deadline.hasExpired():
                raise TimeoutError('快捷按钮未完成，已验证 ' + ', '.join(sorted(exercised)))
            QtTest.QTest.qWait(10)
        app.processEvents()
        assert not errors, errors

    def click(rail, key):
        rail.sync()
        button = rail.buttons[key]
        rail.scroll.ensureWidgetVisible(button, 0, 2)
        app.processEvents()
        viewport = rail.scroll.viewport()
        point = viewport.mapFromGlobal(button.mapToGlobal(button.rect().center()))
        hit = viewport.childAt(point)
        assert button.isVisible() and button.isEnabled() and hit is button, key
        QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton)
        app.processEvents()
        assert not errors, errors
        exercised.add(key)

    def pick_scene(plot, scene_pos):
        view = plot.ui.plot_widget
        QtTest.QTest.mouseClick(view.viewport(), QtCore.Qt.LeftButton, pos=view.mapFromScene(scene_pos))
        app.processEvents()

    def popup(rail, key):
        click(rail, key)
        wait(lambda: isinstance(app.activePopupWidget(), QtWidgets.QMenu))
        return app.activePopupWidget()

    def plot_menu(plot, scene_pos):
        view = plot.ui.plot_widget
        viewport = view.viewport()
        pos = view.mapFromScene(scene_pos)
        event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Mouse, pos, viewport.mapToGlobal(pos))
        app.sendEvent(viewport, event)
        wait(lambda: isinstance(app.activePopupWidget(), QtWidgets.QMenu))
        menu = app.activePopupWidget()
        assert menu.property('curvePlotContext')
        return menu

    updater = application_updater()
    original_check = updater.check if updater else None
    try:
        owner.projects.host.show()
        sheet = owner.get_data_sheets()[0]
        model = sheet.model
        owner.ui.tabWidget.setCurrentWidget(sheet)
        columns = model.columnCount()
        click(sheet.quick_actions, 'add')
        assert model.columnCount() == columns + 1
        click(sheet.quick_actions, 'undo')
        assert model.columnCount() == columns
        click(sheet.quick_actions, 'redo')
        assert model.columnCount() == columns + 1

        path = directory / 'quick-actions.cur'
        QtWidgets.QFileDialog.getSaveFileName = lambda *args, **kwargs: (str(path), '')
        click(sheet.quick_actions, 'save')
        wait(lambda: path.is_file() and not owner.project_save_busy())
        assert owner._saver.outcome == 'saved'

        data = np.arange(20., dtype=float)
        model.setDataFromArray(model.index(0, 0), np.column_stack((data, data * 2 + 1, data ** 2)))
        owner._drawing_mode = 'line'
        graph = owner.create_plot_tab(sheet, *list(model.columnLabels())[:2])
        owner._drawing_mode = None
        wait(lambda: not owner.graph_initialization_busy())
        owner.ui.tabWidget.setCurrentWidget(graph)
        rail = graph.quick_actions
        view = graph.ui.plot_widget

        click(rail, 'right_axis')
        assert graph.presentation.axes['right']['title_visible']
        click(rail, 'undo')
        assert not graph.presentation.axes['right']['title_visible']

        click(rail, 'range')
        assert graph.property_tabs.currentWidget() is graph.axis_controls
        view.getViewBox().setXRange(4, 8, padding=0)
        click(rail, 'home')
        lower, upper = view.getViewBox().viewRange()[0]
        assert upper - lower > 4
        click(rail, 'position')
        assert graph.property_tabs.currentWidget() is graph.preferences.graph

        click(rail, 'point')
        assert graph.point_inspector.enabled.isChecked()
        click(rail, 'point')
        assert not graph.point_inspector.enabled.isChecked()

        menu = plot_menu(graph, graph.plot.mapToScene(QtCore.QPointF(5, 11)))
        assert graph.curve_selection.current is graph and graph.curve_selection.item is graph.plot
        line_styles = next(action.menu() for action in menu.actions() if action.text() == '线型')
        next(action for action in line_styles.actions() if action.text() == '虚线').trigger()
        menu.close()
        assert graph.curve_style.line_style == 'dash'
        click(rail, 'undo')
        assert graph.curve_style.line_style == 'solid'

        scene_center = view.getViewBox().sceneBoundingRect().center()
        menu = plot_menu(graph, scene_center + QtCore.QPointF(-45, -90))
        assert graph.curve_selection.current is None
        names = {action.text() for action in menu.actions() if action.menu() is not None}
        assert {'添加曲线', '添加标注', '坐标轴与网格', '图例', '导出图形'} <= names
        menu.close()

        pick_scene(graph, graph.plot.mapToScene(QtCore.QPointF(5, 11)))
        click(rail, 'curve')
        assert graph.preferences.preference_mode() == 'curve'
        assert graph.preferences.curve_target == ('data', graph)
        graph.preferences.return_to_inspector()
        pick_scene(graph, view.getAxis('left').label.sceneBoundingRect().center())
        click(rail, 'font')
        assert graph.preferences.preference_mode() == 'font'
        assert graph.preferences.editor is graph.axis_controls.text_editor
        graph.preferences.return_to_inspector()

        popup(rail, 'annotation').close()
        identifier = graph.annotations.add('text', 'canvas', [.3, .3, .3, .3])
        click(rail, 'hide')
        assert not graph.annotations.current(identifier)['visible']
        click(rail, 'down')
        hidden = graph.preferences.findChild(InspectorMenu)
        assert hidden is not None and hidden.isVisible()
        next(button for button in hidden.findChildren(QtWidgets.QPushButton)
             if not button.text().startswith('‹')).click()
        assert graph.annotations.current(identifier)['visible']
        hidden.close()
        graph.annotations.select(identifier)
        click(rail, 'delete')
        assert graph.annotations.current(identifier) is None
        click(rail, 'undo')
        assert graph.annotations.current(identifier)['visible']

        click(rail, 'inset')
        collection = graph.extras.collection
        wait(lambda: bool(collection.live()) and not owner.graph_initialization_busy())
        assert collection.live()[0].inset_doc is not graph

        for extension in ('png', 'svg', 'pdf'):
            output = directory / ('quick-actions.' + extension)
            QtWidgets.QFileDialog.getSaveFileName = lambda *args, **kwargs: (str(output), '')
            menu = popup(rail, 'export')
            next(action for action in menu.actions() if action.text() == extension.upper() + '…').trigger()
            menu.close()
            assert output.stat().st_size > 100

        click(rail, 'settings')
        settings = app._curve_settings
        assert settings.isVisible()
        presets = builtins()
        assert presets and all((RESOURCES / (preset['id'] + '.png')).is_file() for preset in presets)
        assert len(settings.findChild(TemplateGallery).cards) >= len(presets)
        settings.close()
        for _ in range(2):
            click(rail, 'drawing_templates')
            dialog = owner.host._drawing_template_picker
            assert dialog.isVisible() and len(dialog.findChild(TemplateGallery).cards) >= len(presets)
            dialog.close()

        if updater is not None:
            requests = []
            updater.check = lambda **options: requests.append(options)
            click(rail, 'updates')
            assert requests == [{'manual': True, 'owner': rail.buttons['updates'].window()}]

        graph.curve_selection.select(graph)
        menu = popup(rail, 'add')
        next(action for action in menu.actions() if action.isEnabled()).trigger()
        menu.close()
        wait(lambda: not owner.graph_initialization_busy())
        group = owner.ui.tabWidget.currentWidget()
        assert group.presentation.multi and group.quick_actions.isVisible()

        assert exercised == set(rail.buttons), set(rail.buttons) - exercised
        return {'passed': True, 'frozen': bool(getattr(sys, 'frozen', False)),
                'buttons': sorted(exercised), 'templates': len(presets), 'plot_context_menu': True}
    finally:
        if updater is not None:
            updater.check = original_check
        QtWidgets.QFileDialog.getSaveFileName = original_save_dialog
        sys.excepthook = original_hook
