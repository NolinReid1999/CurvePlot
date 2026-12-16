"""Shared column geometry for the fit header, parameter rows and variants."""
from PySide6 import QtCore,QtGui,QtWidgets
from pyqtgraph import SpinBox
import re

SPACING=8


def set_bounds_visible(widget, visible):
    layout = widget.layout()
    for column in (2, 3):
        layout.itemAtPosition(0, column).widget().setVisible(visible)
        layout.setColumnMinimumWidth(column, 40 if visible else 0)
        layout.setColumnStretch(column, int(visible))


def label_width(widget):
    # The result section uses this four-character field title and the common
    # eight-pixel field gap. Reuse its typography instead of a magic width.
    widget.ensurePolished()
    return widget.fontMetrics().horizontalAdvance('选择结果')


def caption(full_text,label):
    match=re.fullmatch(r'峰(\d+) · (.+)',full_text)
    if match:
        meaning={'峰面积':'面积','峰位':'峰位','宽度 σ':'宽度'}.get(match[2],match[2])
        full_text=f'峰{match[1]}{meaning}'
    return label.fontMetrics().elidedText(full_text,QtCore.Qt.ElideRight,label_width(label))


def columns(widget):
    widget.setProperty('alignedParameterColumns',True)
    layout=QtWidgets.QGridLayout(widget)
    layout.setProperty('compactSpacing',SPACING)
    layout.setContentsMargins(0,0,0,0)
    layout.setHorizontalSpacing(SPACING);layout.setVerticalSpacing(0)
    layout.setColumnMinimumWidth(0,label_width(widget))
    for column in (1,2,3):
        layout.setColumnMinimumWidth(column,40)
        layout.setColumnStretch(column,1)
    return layout


class ParameterHeader(QtWidgets.QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("fitParameterHeader")
        self.setFixedHeight(30)
        self.bounds_button = QtWidgets.QToolButton(self)
        self.bounds_button.setProperty("inspectorHeight", 30)
        self.bounds_button.setCheckable(True)
        self.bounds_button.setFixedSize(24, 30)
        self.bounds_button.setStyleSheet("QToolButton { padding: 0; min-width: 0; min-height: 0; }")
        self.bounds_button.toggled.connect(self.update_button)
        self.update_button(False)

    def update_button(self, expanded):
        self.bounds_button.setArrowType(QtCore.Qt.RightArrow if expanded else QtCore.Qt.LeftArrow)
        label = "收起上下界" if expanded else "展开上下界"
        self.bounds_button.setToolTip(label)
        self.bounds_button.setAccessibleName(label)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        button = self.bounds_button
        button.move(self.width() - button.width(), (self.height() - button.height()) // 2)


def header(parent):
    widget = ParameterHeader(parent)
    layout=columns(widget)
    for column,title in enumerate(('参数','参数值','下界','上界')):
        label=QtWidgets.QLabel(title,widget)
        label.setMinimumWidth(0)
        label.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
        label.setAlignment((QtCore.Qt.AlignLeft if column==0 else QtCore.Qt.AlignHCenter)|QtCore.Qt.AlignVCenter)
        if column == 1:
            label.setToolTip("输入数值后按该值拟合。清空该项恢复自动，重新估计初值可清除手动输入。")
        if column==0:label.setFixedWidth(label_width(widget))
        layout.addWidget(label,0,column)
    # The trailing button overlays the heading range in both layouts.
    widget.bounds_button.raise_()
    return widget


def commit_number(field):
    if isinstance(field, ParameterInput):
        return field.commit()
    if field.text() == field.lastText:
        return True
    if not field.hasAcceptableInput():
        return False
    field.editingFinishedEvent()
    if field.lineEdit().isModified():
        field.updateText()
    return True


class ParameterInput(SpinBox):
    applied = QtCore.Signal(object, object)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lineEdit().returnPressed.connect(self.confirm_input)

    def validate(self, text, position):
        if not text.strip():
            return QtGui.QValidator.Acceptable, text, position
        return super().validate(text, position)

    def formatText(self):
        # When focused, the width-aware formatter asks for round-trip precision.
        # Python's shortest round-trip representation avoids binary float tails.
        if self.opts["decimals"] == 17:
            return repr(self.value()).removesuffix(".0")
        return super().formatText()

    @QtCore.Slot()
    def editingFinishedEvent(self):
        if self.lineEdit().text().strip():
            self.commit()

    def confirm_input(self):
        self.commit(allow_clear=True)

    def commit(self, *, allow_clear=False):
        editor = self.lineEdit()
        text = editor.text().strip()
        if not text and not allow_clear:
            return True
        if text == self.lastText and not editor.isModified():
            return True
        if text and not self.hasAcceptableInput():
            return False
        try:
            value = self.interpret() if text else None
        except (ValueError, ArithmeticError):
            return False
        if value is False:
            return False
        editor.setModified(False)
        self.applied.emit(self, float(value) if value is not None else None)
        self.updateText()
        return True


def prepare_fixed_state(row, button, value_box, label):
    button.setParent(row)
    button.hide()
    row._parameter_full_label = label

    def sync(*args):
        message = row._parameter_full_label
        if button.isEnabled():
            message += ("（按指定值拟合，清空并回车可恢复自动）" if button.isChecked()
                        else "；输入数值后将按该值拟合。")
        value_box.lineEdit().setToolTip(message)

    row._sync_fixed_indicator = sync
    button.stateChanged.connect(sync)
    sync()
