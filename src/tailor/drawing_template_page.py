"""The same template picker for settings and the quick action rail."""

from PySide6 import QtCore, QtGui, QtWidgets

from tailor import drawing_templates as styles
from tailor.graph_defaults import current_plot
from tailor.ui_theme import action_icon


class TemplateEvents(QtCore.QObject):
    inventory = QtCore.Signal()
    selection = QtCore.Signal()


def events():
    app = QtWidgets.QApplication.instance()
    if not hasattr(app, "_drawing_template_events"):
        app._drawing_template_events = TemplateEvents(app)
    return app._drawing_template_events


def icon_button(key, title, parent):
    button = QtWidgets.QToolButton(parent)
    button.setFixedSize(32, 32)
    button.setIcon(action_icon(key, button, "#d34b48" if key == "delete" else button.palette().color(QtGui.QPalette.Text).name()))
    button.setIconSize(QtCore.QSize(17, 17))
    button.setToolTip(title)
    button.setAccessibleName(title)
    button.setAutoRaise(False)
    return button


class TemplatePicture(QtWidgets.QWidget):
    def __init__(self, template, *, thumbnail=False):
        super().__init__()
        self.template = template
        self.pixmap = QtGui.QPixmap(str(styles.RESOURCES / (template["id"] + ".png")))
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        if thumbnail:
            self.setMinimumHeight(118)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
        if not self.pixmap.isNull():
            dpr = max(1.0, self.devicePixelRatioF())
            target = self.pixmap.size().scaled(self.size(), QtCore.Qt.KeepAspectRatio)
            rect = QtCore.QRect(QtCore.QPoint(), target)
            rect.moveCenter(self.rect().center())
            scaled = self.pixmap.scaled(
                QtCore.QSize(max(1, round(target.width() * dpr)), max(1, round(target.height() * dpr))),
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            painter.drawPixmap(rect.topLeft(), scaled)
        else:
            self.paint_sample(painter)

    def paint_sample(self, painter):
        """Illustrate a custom style without retaining a screenshot of user data."""
        bounds = self.rect()
        painter.translate(bounds.center())
        scale = min(bounds.width() / 320, bounds.height() / 180)
        painter.scale(scale, scale)
        painter.translate(-160, -90)
        dark = self.template.get("background") == "dark"
        painter.fillRect(0, 0, 320, 180, QtGui.QColor("#141c27" if dark else "#ffffff"))
        left = self.template["axes"].get("y", {})
        bottom = self.template["axes"].get("x", {})
        box = QtCore.QRectF(46, 18, 254, 124)
        if left.get("grid") or bottom.get("grid"):
            painter.setPen(QtGui.QPen(QtGui.QColor(left.get("grid_color", "#c9d1da")), .55))
            for i in range(1, 5):
                x = box.left() + box.width() * i / 5
                y = box.top() + box.height() * i / 5
                if bottom.get("grid"):
                    painter.drawLine(QtCore.QPointF(x, box.top()), QtCore.QPointF(x, box.bottom()))
                if left.get("grid"):
                    painter.drawLine(QtCore.QPointF(box.left(), y), QtCore.QPointF(box.right(), y))
        painter.setPen(QtGui.QPen(QtGui.QColor(left.get("color", "#536375")), left.get("axis_width", 1)))
        painter.drawLine(box.bottomLeft(), box.topLeft())
        painter.drawLine(box.bottomLeft(), box.bottomRight())
        from tailor.line_styles import curve_pen

        for index, style in enumerate(self.template["curves"][:3]):
            pen = curve_pen(style["color"], max(.55, style["line_width"] * .55), style["line_style"])
            painter.setPen(pen)
            height = 102 - index * 20
            path = QtGui.QPainterPath(QtCore.QPointF(49, 126 - 9 * index))
            path.cubicTo(105, 127 - 9 * index, 105 + index * 18, 131 - height, 155 + index * 16, 131 - height)
            path.cubicTo(181 + index * 13, 131 - height, 210, 117 - 10 * index, 275, 123 - 10 * index)
            painter.drawPath(path)
        spec = self.template["fonts"]["x_label"]
        font = QtGui.QFont(spec["family"])
        font.setPixelSize(max(8, round(spec["size"] * .57)))
        font.setBold(spec.get("bold", False))
        painter.setFont(font)
        painter.setPen(QtGui.QColor(spec.get("color", "#303b49")))
        painter.drawText(QtCore.QRectF(44, 145, 236, 25), QtCore.Qt.AlignCenter, "X axis")


class TemplateCard(QtWidgets.QFrame):
    def __init__(self, gallery, template):
        super().__init__()
        self.key = template["id"]
        self.setObjectName("drawingTemplateCard")
        self.setAttribute(QtCore.Qt.WA_StyledBackground)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setAccessibleName(template["name"])
        self.setFixedHeight(172)
        self.setToolTip(template["description"])
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(5)
        header = QtWidgets.QHBoxLayout()
        label = QtWidgets.QLabel(template["name"])
        label.setProperty("settingsSection", True)
        label.setText(label.fontMetrics().elidedText(template["name"], QtCore.Qt.ElideRight, 148))
        label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        header.addWidget(label, 1)
        self.check = QtWidgets.QLabel("已选")
        self.check.setObjectName("drawingTemplateSelected")
        header.addWidget(self.check)
        layout.addLayout(header)

        image = QtWidgets.QWidget()
        overlay = QtWidgets.QGridLayout(image)
        overlay.setContentsMargins(0, 0, 0, 0)
        overlay.addWidget(TemplatePicture(template, thumbnail=True), 0, 0)
        self.actions = QtWidgets.QWidget()
        buttons = QtWidgets.QHBoxLayout(self.actions)
        buttons.setContentsMargins(0, 0, 2, 2)
        buttons.setSpacing(4)
        zoom = icon_button("template_zoom", "放大预览", self)
        zoom.clicked.connect(lambda: gallery.open_detail(template))
        choose = icon_button("template_select", "选择模板", self)
        choose.clicked.connect(lambda: gallery.choose(template))
        buttons.addWidget(zoom)
        buttons.addWidget(choose)
        if self.key.startswith("custom-"):
            remove = icon_button("delete", "删除自定义模板", self)
            remove.clicked.connect(lambda: gallery.remove(template))
            buttons.addWidget(remove)
        overlay.addWidget(self.actions, 0, 0, QtCore.Qt.AlignRight | QtCore.Qt.AlignBottom)
        self.actions.hide()
        layout.addWidget(image, 1)
        self._show_detail = lambda: gallery.open_detail(template)

    def set_selected(self, selected):
        self.check.setVisible(selected)
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def enterEvent(self, event):
        self.actions.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        focus = QtWidgets.QApplication.focusWidget()
        if not self.hasFocus() and (focus is None or not self.actions.isAncestorOf(focus)):
            self.actions.hide()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self.actions.show()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        QtCore.QTimer.singleShot(0, self, self.hide_inactive_actions)

    def hide_inactive_actions(self):
        focus = QtWidgets.QApplication.focusWidget()
        if not self.underMouse() and (focus is None or not self.actions.isAncestorOf(focus)):
            self.actions.hide()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Space):
            self._show_detail()
            event.accept()
        else:
            super().keyPressEvent(event)


class TemplateGallery(QtWidgets.QStackedWidget):
    def __init__(self, columns=2, graph=current_plot):
        super().__init__()
        self.columns = columns
        self.graph = graph
        self.cards = []
        self.detail_template = None
        self.setObjectName("drawingTemplates")
        self.setStyleSheet("""
            QFrame#drawingTemplateCard {
                background: palette(base); border: 1px solid palette(mid); border-radius: 8px;
            }
            QFrame#drawingTemplateCard[selected="true"] { border: 2px solid palette(link); }
            QFrame#drawingTemplateCard:hover { border-color: palette(link); }
            QLabel#drawingTemplateSelected { color: palette(link); font-weight: 600; }
        """)
        listing = QtWidgets.QWidget()
        shell = QtWidgets.QVBoxLayout(listing)
        shell.setContentsMargins(22, 18, 22, 12)
        title = QtWidgets.QLabel("绘图模板")
        title.setObjectName("settingsPageTitle")
        shell.addWidget(title)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        shell.addWidget(self.status)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.board = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(self.board)
        self.grid.setContentsMargins(1, 2, 7, 2)
        self.grid.setSpacing(10)
        for i in range(columns):
            self.grid.setColumnStretch(i, 1)
        self.scroll.setWidget(self.board)
        shell.addWidget(self.scroll, 1)
        self.addWidget(listing)
        events().inventory.connect(self.refresh)
        events().selection.connect(self.sync_selection)
        from tailor.appearance import manager

        manager().changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.cards = []
        templates = styles.templates()
        if self.detail_template and all(t["id"] != self.detail_template["id"] for t in templates):
            self.close_detail()
        for index, template in enumerate(templates):
            card = TemplateCard(self, template)
            self.grid.addWidget(card, index // self.columns, index % self.columns)
            self.cards.append(card)
        plus = QtWidgets.QPushButton()
        plus.setIcon(action_icon("plus", plus, plus.palette().color(QtGui.QPalette.Link).name()))
        plus.setIconSize(QtCore.QSize(30, 30))
        plus.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        plus.setFixedHeight(172)
        plus.setAccessibleName("保存当前格式为模板")
        plus.setToolTip("保存当前格式为模板，最多 4 个")
        plus.clicked.connect(self.add_template)
        plus.setEnabled(len(templates) - len(styles.builtins()) < styles.LIMIT)
        self.grid.addWidget(plus, len(templates) // self.columns, len(templates) % self.columns)
        if not plus.isEnabled():
            plus.setToolTip("已添加 4 个自定义模板")
        self.sync_selection()

    def sync_selection(self):
        template = styles.selected()
        key = template["id"] if template else None
        for card in self.cards:
            card.set_selected(card.key == key)
        if hasattr(self, "detail_choose"):
            current = self.detail_template and self.detail_template["id"] == key
            self.detail_choose.setText("重新应用" if current else "选择模板")
        self.status.setText(f'当前模板  {template["name"]}' if template else "当前使用默认格式")

    def choose(self, template):
        try:
            styles.choose(template, self.graph())
        except (ValueError, RuntimeError) as exc:
            QtWidgets.QMessageBox.warning(self, "应用模板", str(exc))
            return
        events().selection.emit()

    def open_detail(self, template):
        self.close_detail()
        self.detail_template = template
        detail = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(detail)
        layout.setContentsMargins(22, 18, 22, 18)
        controls = QtWidgets.QHBoxLayout()
        back = QtWidgets.QPushButton("返回模板")
        back.clicked.connect(self.close_detail)
        controls.addWidget(back)
        title = QtWidgets.QLabel(template["name"])
        title.setWordWrap(True)
        title.setObjectName("settingsPageTitle")
        controls.addWidget(title, 1)
        copy = QtWidgets.QPushButton("复制指令")

        def copy_instruction():
            QtWidgets.QApplication.clipboard().setText(styles.instruction(template))
            copy.setText("已复制")
            QtCore.QTimer.singleShot(1400, copy, lambda: copy.setText("复制指令"))

        copy.clicked.connect(copy_instruction)
        self.detail_choose = QtWidgets.QPushButton("选择模板")
        self.detail_choose.clicked.connect(lambda: self.choose(template))
        controls.addWidget(copy)
        controls.addWidget(self.detail_choose)
        layout.addLayout(controls)
        layout.addWidget(TemplatePicture(template), 1)
        description = QtWidgets.QLabel(template["description"])
        description.setWordWrap(True)
        layout.addWidget(description)
        self.addWidget(detail)
        self.setCurrentWidget(detail)
        self.sync_selection()

    def close_detail(self):
        if self.count() == 1:
            return
        detail = self.widget(1)
        self.setCurrentIndex(0)
        self.removeWidget(detail)
        detail.deleteLater()
        self.detail_template = None
        del self.detail_choose

    def add_template(self):
        name, accepted = QtWidgets.QInputDialog.getText(self, "添加绘图模板", "模板名称",
                            text=f"自定义模板 {len(styles.custom_templates()) + 1}")
        if accepted and name.strip():
            template = styles.capture_custom(name.strip()[:48], self.graph())
            if template:
                styles.set_defaults(template)
                events().inventory.emit()

    def remove(self, template):
        choice = QtWidgets.QMessageBox.question(self, "删除模板", f'删除「{template["name"]}」？')
        if choice == QtWidgets.QMessageBox.Yes:
            styles.remove_custom(template)
            events().inventory.emit()


def show_picker(rail):
    host = rail.document.main_window.host
    dialog = getattr(host, "_drawing_template_picker", None)
    if dialog is None:
        gallery = TemplateGallery(3)
        dialog = QtWidgets.QDialog(host)
        dialog.setWindowTitle("绘图模板")
        dialog.resize(980, 635)
        dialog.setMinimumSize(670, 430)
        box = QtWidgets.QVBoxLayout(dialog)
        box.setContentsMargins(0, 0, 0, 8)
        box.addWidget(gallery, 1)
        close = QtWidgets.QPushButton("关闭", dialog)
        close.clicked.connect(dialog.close)
        box.addWidget(close, alignment=QtCore.Qt.AlignHCenter)
        dialog.finished.connect(lambda _: gallery.close_detail())
        host._drawing_template_picker = dialog
    dialog.findChild(TemplateGallery).sync_selection()
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
