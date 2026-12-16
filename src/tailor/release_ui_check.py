"""Isolated acceptance of ordinary editing controls in the frozen Windows EXE."""
import json
import sys
import time
import traceback
from pathlib import Path
import numpy as np
from PySide6 import QtCore, QtTest, QtWidgets


def run(owner, directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    app=QtWidgets.QApplication.instance()
    assert app.platformName()=='windows'
    results=[];errors=[]
    original_hook=sys.excepthook
    sys.excepthook=lambda *args:errors.append(''.join(traceback.format_exception(*args)))
    original_dialog=QtWidgets.QFileDialog.getSaveFileName

    def wait(condition):
        deadline=QtCore.QDeadlineTimer(60000)
        while not condition():
            if deadline.hasExpired():raise TimeoutError('Windows UI acceptance timed out')
            app.processEvents();QtCore.QThread.msleep(1)
        app.processEvents()
        assert not errors, errors

    def measure(record,name,operation):
        start=time.perf_counter();operation();app.processEvents()
        record[name]=round((time.perf_counter()-start)*1000,2)
        assert not errors, errors

    try:
        for multi in (False,True):
            for mode in ('line','scatter','line_scatter','bar','area','step','stem'):
                record=dict(mode=mode,multi=multi)
                owner.clear_all(add_sheet=True)
                QtCore.QCoreApplication.sendPostedEvents(None,QtCore.QEvent.DeferredDelete)
                sheet=owner.get_data_sheets()[0]
                raw=np.column_stack((np.arange(1.,21),np.arange(1.,21)*2,np.arange(1.,21)*3))
                sheet.model.setDataFromArray(sheet.model.index(0,0),raw)
                for i in range(3):sheet.model.set_column_metadata(i,role='X' if i==0 else 'Y' if i==1 or multi else 'none')
                picker=sheet.plot_type_picker;picker.choose(mode);picker.sync_roles()
                start=time.perf_counter();picker.draw_button.click()
                graph=owner.ui.tabWidget.currentWidget()
                wait(lambda:not owner.graph_initialization_busy())
                record['draw-and-inspector-ms']=round((time.perf_counter()-start)*1000,2)
                for side in ('bottom','left'):
                    axis=graph.ui.plot_widget.getAxis(side)
                    assert axis.label.isVisible() and axis.label.toPlainText().strip()
                c=graph.axis_controls
                measure(record,'axes-tab-ms',lambda:graph.property_tabs.setCurrentWidget(c))
                c.select_axis('x')
                for box,text in zip(c.range.boxes(),('2','12','4','30')):box.setText(text)
                def commit_range():
                    box=c.range.boxes()[1];box.setFocus();QtTest.QTest.keyClick(box,QtCore.Qt.Key_Return)
                measure(record,'range-ms',commit_range)
                view=graph.ui.plot_widget.getViewBox()
                np.testing.assert_allclose(view.viewRange(),[[2,12],[4,30]],atol=1e-6)
                for log in (True,False):
                    c.scale.setCurrentIndex(c.scale.findData(log));c.scale.activated.emit(c.scale.currentIndex())
                    assert graph.ui.plot_widget.getAxis('bottom').logMode==log
                    np.testing.assert_allclose(view.viewRange()[0],np.log10([2,12]) if log else [2,12],atol=1e-6)
                c.inverted.click();assert view.state['xInverted']
                c.inverted.click();assert not view.state['xInverted']
                c.custom_interval.click();c.major.setText('2');c.major.editingFinished.emit()
                c.expression.setText('x*2');c.expression.editingFinished.emit()
                assert graph.presentation.axes['x']['major']==2 and c.custom_interval.isChecked()
                assert not c.message.isVisible(),c.message.text()
                if multi:
                    index=graph.property_tabs.currentIndex()
                    c.curves.setCurrentIndex(1);c.curves.activated.emit(1)
                    assert graph.property_tabs.currentIndex()==index
                c.open_font('label');editor=graph.preferences.editor
                editor.content.load_plain_text('坐标标题 α\nshort');editor.content._dirty=True;editor.content.commit()
                for value,align in (('left',QtCore.Qt.AlignLeft),('center',QtCore.Qt.AlignHCenter),('right',QtCore.Qt.AlignRight)):
                    editor.align.setCurrentIndex(editor.align.findData(value));editor.align.activated.emit(editor.align.currentIndex())
                    assert editor.content.document().begin().blockFormat().alignment() & align
                    assert graph.ui.plot_widget.getAxis('bottom').label.document().begin().blockFormat().alignment() & align
                graph.preferences.return_to_inspector()
                source=next(iter(graph.model._plots)) if multi else graph
                graph.preferences.select_curve('data',source,True)
                curve=graph.preferences.curve_editor
                if curve.width.isEnabled():measure(record,'line-width-ms',lambda:curve.width.setValue(3))
                if curve.step.isEnabled():
                    curve.step.setValue(3)
                    assert all(not isinstance(sample.item.opts.get('symbol'),(list,np.ndarray)) for sample,_ in graph.presentation.legend_item.items)
                graph.preferences.return_to_inspector()
                graph.annotations.add('text','canvas',[.3,.3,.3,.3])
                for suffix in ('png','svg','pdf'):
                    path=directory/f'{mode}-{multi}.{suffix}'
                    QtWidgets.QFileDialog.getSaveFileName=lambda *a,**kw:(str(path),'')
                    next(b for b in graph.findChildren(QtWidgets.QPushButton) if b.text()==suffix.upper()).click()
                    assert path.stat().st_size>100
                if mode=='line':
                    graph.property_tabs.setCurrentWidget(c);c.scale.showPopup();app.processEvents()
                    popup=c.scale.view().window()
                    assert not popup.testAttribute(QtCore.Qt.WA_TranslucentBackground)
                    popup.grab().save(str(directory/f'combo-{multi}.png'));c.scale.hidePopup()
                    owner.projects.host.grab().save(str(directory/f'window-{multi}.png'))
                path=directory/f'{mode}-{multi}.cur'
                measure(record,'save-start-ms',lambda:owner.save_project(path))
                wait(lambda:not owner.project_save_busy())
                assert owner._saver.outcome=='saved'
                np.testing.assert_allclose(sheet.model.data_model._data.iloc[:,:3].to_numpy(),raw)
                results.append(record)
                (directory/'workflows.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
        return dict(status='passed',frozen=bool(getattr(sys,'frozen',False)),platform=app.platformName(),
                    workflows=len(results),font=app.font().families(),results=results)
    finally:
        sys.excepthook=original_hook
        QtWidgets.QFileDialog.getSaveFileName=original_dialog
