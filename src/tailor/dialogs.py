import traceback

from PySide6 import QtCore, QtWidgets


def show_warning_dialog(parent, msg):
    warning(parent, "提示", msg)


def show_error_dialog(parent, msg):
    warning(parent, "操作失败", msg)


def show_exception(parent, exc, title, text):
    """Show a messagebox with detailed exception information.

    Args:
        exc: the exception.
        title: short header text.
        text: longer informative text describing the problem.
    """
    dialog = message_dialog(parent, title, text, caption="操作失败")
    details = QtWidgets.QPlainTextEdit("".join(traceback.format_exception(exc)))
    details.setReadOnly(True)
    details.setMinimumHeight(140)
    details.hide()
    dialog.body.addWidget(details)
    def toggle_details():
        details.setVisible(details.isHidden())
        dialog.adjustSize()
    dialog.add_action("技术详情", toggle_details)
    dialog.add_action("确定", dialog.accept, primary=True, default=True)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()


class CurveDialog(QtWidgets.QDialog):
    """Shared content card and action row for Curve prompts."""

    def __init__(self, parent, title, *, caption="Curve", minimum_width=400):
        super().__init__(parent.window() if parent is not None else None)
        self.setWindowTitle(title)
        self.setObjectName("curveDialog")
        self.setMinimumWidth(minimum_width)
        self.setStyleSheet("""
            QDialog#curveDialog { background: palette(window); }
            QFrame#curveDialogContent {
                background: palette(base); border: 1px solid palette(mid);
                border-radius: 10px;
            }
            QLabel#curveDialogCaption { color: palette(link); font-weight: 600; }
            QLabel#curveDialogTitle { color: palette(text); font-size: 17px; font-weight: 650; }
            QPushButton[curvePrimary="true"] {
                background: #2877c0; color: white; border: 1px solid #2877c0;
            }
            QPushButton[curvePrimary="true"]:hover { background: #2168ab; }
            QPlainTextEdit { background: palette(alternate-base); padding: 6px; }
        """)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        card = QtWidgets.QFrame(self)
        card.setObjectName("curveDialogContent")
        self.body = QtWidgets.QVBoxLayout(card)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(8)
        section = self.add_text(caption)
        section.setObjectName("curveDialogCaption")
        heading = self.add_text(title)
        heading.setObjectName("curveDialogTitle")
        layout.addWidget(card, 1)
        self.actions = QtWidgets.QHBoxLayout()
        self.actions.setSpacing(8)
        self.actions.addStretch()
        layout.addLayout(self.actions)

    def add_text(self, text):
        label = QtWidgets.QLabel(text)
        label.setTextFormat(QtCore.Qt.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.body.addWidget(label)
        return label

    def add_action(self, text, slot, *, primary=False, default=False):
        button = QtWidgets.QPushButton(text)
        button.setProperty("curvePrimary", primary)
        button.setAutoDefault(False)
        button.setDefault(default)
        button.clicked.connect(slot)
        self.actions.addWidget(button)
        if default:
            button.setFocus()
        return button


MessageButton = QtWidgets.QMessageBox.StandardButton


def message_dialog(parent, title, text, *, caption="Curve"):
    dialog = CurveDialog(parent, title, caption=caption)
    metrics = dialog.fontMetrics()
    if len(text) <= 240 and text.count("\n") <= 4:
        label = dialog.add_text(text)
        label.setMinimumWidth(340)
    else:
        detail = QtWidgets.QPlainTextEdit(text)
        detail.setReadOnly(True)
        detail.setMinimumHeight(132)
        dialog.body.addWidget(detail)
        dialog.resize(max(400, min(600, metrics.horizontalAdvance("汉" * 36))), 290)
    return dialog


def warning(parent, title, text):
    dialog = message_dialog(parent, title, text, caption="操作提示")
    dialog.add_action("确定", dialog.accept, primary=True, default=True)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def confirm_save(parent, title, text):
    dialog = message_dialog(parent, title, text, caption="工程")
    dialog.add_action("取消", dialog.reject, default=True)
    dialog.add_action("不保存", lambda: dialog.done(MessageButton.Discard.value))
    dialog.add_action("保存", lambda: dialog.done(MessageButton.Save.value), primary=True)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def progress_dialog(parent, title, text, cancel, maximum=100):
    dialog = QtWidgets.QProgressDialog(text, cancel, 0, maximum, parent)
    dialog.setWindowTitle(title)
    dialog.setWindowModality(QtCore.Qt.NonModal)
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    dialog.setMinimumWidth(390)
    dialog.setStyleSheet("""
        QProgressDialog { background: palette(window); }
        QProgressDialog QLabel { padding: 8px; color: palette(text); }
        QProgressBar {
            background: palette(alternate-base); border: 1px solid palette(mid);
            border-radius: 5px; min-height: 13px; text-align: center;
        }
        QProgressBar::chunk { background: palette(link); border-radius: 4px; }
    """)
    dialog.setValue(0)
    return dialog
