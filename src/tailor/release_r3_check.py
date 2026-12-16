"""Isolated Windows verification of the requested release interactions."""
import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6 import QtCore,QtGui,QtTest,QtWidgets


def run(owner,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    app=QtWidgets.QApplication.instance();assert app.platformName()=='windows'
    errors=[];previous=sys.excepthook
    sys.excepthook=lambda *args:errors.append(''.join(traceback.format_exception(*args)))
    checks=[];timings={}
    def wait(condition):
        deadline=QtCore.QDeadlineTimer(60000)
        while not condition():
            if deadline.hasExpired():raise TimeoutError('R3 native acceptance timeout')
            app.processEvents();QtCore.QThread.msleep(1)
        app.processEvents();assert not errors,errors
    def snapshot(name):
        app.processEvents();owner.projects.host.grab().save(str(directory/(name+'.png')))
    def aligned(source):
        app.processEvents()
        origin=source.fit_actions.page
        header=source.fit_parameter_header.layout()
        def left(widget):return widget.mapTo(origin,QtCore.QPoint()).x()
        for row in source._params.values():
            for column in (0,1,2,3):
                field=row.layout().itemAtPosition(0,column).widget()
                title=header.itemAtPosition(0,column).widget()
                assert abs(left(field)-left(title))<=1
                if column:assert abs(field.width()-title.width())<=1
        assert abs(left(source.preset_controls.variant)-left(header.itemAtPosition(0,1).widget()))<=1
        assert abs(left(source.preset_controls.variant)-left(source.fit_result_choice))<=1
    try:
        owner.clear_all(add_sheet=True)
        sheet=owner.get_data_sheets()[0];m=sheet.model
        x=np.linspace(0,5,120);y=np.sin(x)+np.random.default_rng(7).normal(0,.08,len(x))
        assert m.setDataFromArray(m.index(0,0),np.column_stack((x,y,np.cos(x)*3)))
        owner.ui.tabWidget.setCurrentWidget(sheet)
        assert not owner.projects.host.menuBar().isVisible();checks.append('hidden-menu')
        for _ in range(14):
            QtTest.QTest.mouseClick(sheet.quick_actions.buttons['add'],QtCore.Qt.LeftButton)
        app.processEvents()
        view=sheet.ui.data_view;last=m.columnCount()-1
        assert view.columnViewportPosition(last)+view.columnWidth(last)<=view.viewport().width()+1, (view.columnViewportPosition(last),view.columnWidth(last),view.viewport().width(),view.horizontalScrollBar().value(),view.horizontalScrollBar().maximum())
        checks.append('new-column-scroll')
        view.reveal_column(0);app.processEvents()
        header=view.horizontalHeader();surface=header.viewport()
        QtTest.QTest.mousePress(surface,QtCore.Qt.LeftButton,pos=QtCore.QPoint(75,8))
        QtTest.QTest.mouseMove(surface,QtCore.QPoint(surface.width()-15,8))
        start=time.perf_counter()
        while time.perf_counter()-start<.18:app.processEvents();QtCore.QThread.msleep(1)
        QtTest.QTest.mouseRelease(surface,QtCore.Qt.LeftButton,pos=QtCore.QPoint(surface.width()-15,8))
        assert view.horizontalScrollBar().value()>150
        checks.append('drag-column-scroll')
        index=sheet.page_model.index(0,3);view.setCurrentIndex(index);view.edit(index)
        editor=view.findChild(QtWidgets.QLineEdit);assert editor is not None
        editor.setText('=A1+3');QtTest.QTest.keyClick(editor,QtCore.Qt.Key_Return)
        assert m.data_model.get_value(0,3)==3
        assert m.setData(m.index(0,0),'0.01')
        assert m.data_model.get_value(0,3)==3.01
        m.undo();assert m.data_model.get_value(0,3)==3
        checks.append('formula-enter-dependency-undo')
        index=sheet.page_model.index(12,10)
        view.setCurrentIndex(index)
        view.scrollTo(index,QtWidgets.QAbstractItemView.PositionAtCenter)
        view.edit(index)
        editor=view.itemDelegate()._session[0]
        editor.setText('=A1+3')
        app.processEvents()
        bar=view.horizontalScrollBar()
        scrolls=[]
        bar.valueChanged.connect(scrolls.append)
        QtTest.QTest.keyClick(editor,QtCore.Qt.Key_Return)
        app.processEvents()
        bar.valueChanged.disconnect(scrolls.append)
        assert view.currentIndex()==sheet.page_model.index(13,10) and not scrolls
        assert m.data_model.get_value(12,10)==3
        checks.append('formula-enter-preserves-viewport')
        for i in range(m.columnCount()):m.set_column_metadata(i,role='X' if i==0 else 'none')
        picker=sheet.plot_type_picker;picker._axis_y_keys=[];picker.sync_roles()
        picker.y_display.add_button.click();app.processEvents()
        menu=picker.y_display.add_menu
        for column in (1,2):
            action=next(a for a in menu.actions() if a.data()==m.columnLabel(column))
            QtTest.QTest.mouseClick(menu,QtCore.Qt.LeftButton,pos=menu.actionGeometry(action).center())
            assert menu.isVisible()
        snapshot('worksheet-y-menu')
        QtTest.QTest.mouseClick(menu,QtCore.Qt.LeftButton,pos=QtCore.QPoint(-10,-10))
        assert not menu.isVisible();checks.append('continuous-y-menu-and-outside-close')
        picker.choose('line');picker.draw_button.click()
        graph=owner.ui.tabWidget.currentWidget();wait(lambda:not owner.graph_initialization_busy())
        c=graph.axis_controls;graph.property_tabs.setCurrentWidget(c)
        c.curves.setCurrentIndex(1);c.curves.activated.emit(1)
        source=c.curves.currentData()
        c.side.setCurrentIndex(c.side.findData('right'));c.side.activated.emit(c.side.currentIndex())
        c.select_axis('right')
        for name in ('visible','labels','ticks_visible','title_visible'):
            button=getattr(c,name)
            if not button.isChecked():button.click()
        app.processEvents()
        before=list(graph.ui.plot_widget.viewRange()[0]);c.advanced.enabled.click()
        app.processEvents();np.testing.assert_allclose(graph.ui.plot_widget.viewRange()[0],before)
        np.testing.assert_allclose(graph.presentation.right_box.viewRange()[0],before)
        snapshot('right-y-break');checks.append('right-y-break-shared-x')
        c.select_axis('x')
        original_x=[curve.model.x_col for curve in graph.model._plots]
        c.expression.setText('x*10')
        QtTest.QTest.keyClick(c.expression,QtCore.Qt.Key_Return)
        assert [curve.model.x_col for curve in graph.model._plots]!=original_x
        adjusted_count=m.columnCount()
        c.expression.clear()
        QtTest.QTest.keyClick(c.expression,QtCore.Qt.Key_Return)
        assert [curve.model.x_col for curve in graph.model._plots]==original_x
        assert m.columnCount()==adjusted_count and not c.expression.text()
        # X-source changes can replace a shared curve with an isolated instance.
        source=next(curve for curve,info in graph.model._plots.items() if info.axis=='right')
        checks.append('blank-display-adjust-restores-source')
        graph.property_tabs.setCurrentWidget(graph.property_tabs.widget(0))
        inspector=graph.point_inspector;inspector.single.click()
        QtTest.QTest.keyClick(graph.ui.plot_widget,QtCore.Qt.Key_Escape)
        assert not inspector.enabled.isChecked()
        inspector.details.setText('第 1 行\nX = 0\nY = 1')
        document=QtGui.QTextDocument();document.setHtml(QtWidgets.QLabel.text(inspector.details))
        assert document.begin().blockFormat().lineHeight()>=140
        checks.append('escape-and-feedback-leading')
        process=graph.processing_controls;process.ensure_built()
        opts=process.options['基础数学'];opts['reference_value'].setText('3')
        assert not opts['reference'].isEnabled()
        process.clear_reference_value.click();opts['reference'].setCurrentIndex(1)
        assert not opts['reference_value'].isEnabled()
        process.clear_reference.click();assert opts['reference_value'].isEnabled()
        assert process.reference_fields.indexOf(process.rows[('基础数学','reference_value')])<process.reference_fields.indexOf(process.rows[('基础数学','reference')])
        checks.append('exclusive-reference-inputs-and-order')
        graph.property_tabs.setCurrentWidget(graph.fit_router);graph.fit_router.select_source(source)
        wait(lambda:source in graph.fit_router.bound)
        control=source.preset_controls
        control.selector.setCurrentIndex(control.selector.findData('polynomial'))
        for degree in (3,4,2):
            control.variant.setCurrentIndex(control.variant.findData('quadratic' if degree==2 else f'polynomial_{degree}'))
            wait(lambda:getattr(source,'_variant_fit_result',None) is not None)
            assert source._variant_fit_result.success
            assert graph._series[source]['fit'].xData is not None
            aligned(source)
        snapshot('polynomial-parameters')
        parameter_row=source._params['a']
        point=QtCore.QPoint(20,15)
        QtWidgets.QApplication.sendEvent(parameter_row,QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Mouse,point,parameter_row.mapToGlobal(point)))
        menu=parameter_row._parameter_menu
        action=next(a for a in menu.actions() if a.text()=='固定此参数')
        QtTest.QTest.mouseClick(menu,QtCore.Qt.LeftButton,pos=menu.actionGeometry(action).center())
        assert not source.model._parameters['a'].vary and parameter_row._fixed_indicator.isVisible()
        parameter_row._fixed_indicator.trigger()
        assert source.model._parameters['a'].vary and not parameter_row._fixed_indicator.isVisible()
        checks.append('fixed-parameter-context-action')
        for family in ('gaussian','lorentzian'):
            control.selector.setCurrentIndex(control.selector.findData(family))
            assert [control.variant.itemText(i) for i in range(control.variant.count())]==['单峰','双峰','多峰']
            control.variant.setCurrentIndex(1)
            assert source.model.fit_preset_key==f'double_{family}'
            aligned(source)
            control.variant.setCurrentIndex(2)
            assert source.model.fit_preset_key is None and control.manual_peaks.button.isChecked()
            assert not source.ui.fit_button.isEnabled() and not hasattr(control.manual_peaks,'count')
        control.variant.setCurrentIndex(1)
        snapshot('peak-parameters')
        checks.append('parameter-grid-and-variant-alignment')
        checks.append('model-family-variants-and-multicurve-preview')
        control.selector.setCurrentIndex(control.selector.findData('smoothing_spline'))
        for degree in (2,3,4,5):
            start=time.perf_counter()
            control.variant.setCurrentIndex(control.variant.findData(f'smoothing_spline_{degree}'))
            aligned(source)
            source.ui.fit_button.click();wait(lambda:source._fit_job is None)
            assert source.model.best_fit is not None,owner.statusBar().currentMessage()
            timings[f'spline-{degree}-fit-ms']=round((time.perf_counter()-start)*1000,2)
            snapshot(f'spline-{degree}')
        checks.append('quadratic-cubic-quartic-quintic-smoothing-execution')
        graph.axis_controls.open_font('label');family=graph.preferences.editor.family
        from tailor.ui_widgets import FontFamilyCombo
        assert family.itemData(0) in FontFamilyCombo.WINDOWS_COMMON
        family.showPopup();app.processEvents();snapshot('windows-fonts')
        family.view().window().grab().save(str(directory/'windows-font-popup.png'))
        family.hidePopup()
        checks.append('windows-common-fonts')
        path=directory/'new-r3-project.cur'
        owner.save_project(path);wait(lambda:not owner.project_save_busy())
        assert owner._saver.outcome=='saved'
        from tailor.project_files import load_project_from_path
        load_project_from_path(owner,path);wait(lambda:not owner.graph_initialization_busy())
        restored=owner.get_data_sheets()[0].model
        assert restored.data(restored.index(0,3),QtCore.Qt.EditRole)=='=A1+3'
        assert sum(len(p.fit_records) for p in owner.get_plots())>=1
        checks.append('new-project-save-reopen')
        result=dict(status='passed',frozen=bool(getattr(sys,'frozen',False)),platform=app.platformName(),checks=checks,timings=timings)
        (directory/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        return result
    finally:sys.excepthook=previous
