"""Shared four-action frame; delegates edits to existing element commands."""

from PySide6 import QtCore, QtWidgets
from tailor.ui_theme import action_icon


class ElementButtons(QtWidgets.QFrame):
    def __init__(self, doc, scope="curves", add=None, vertical=False):
        super().__init__()
        self.doc, self.scope, self.add_callback = doc, scope, add
        self.setObjectName("elementButtons")
        self.setStyleSheet("QFrame#elementButtons {border:1px solid palette(mid);border-radius:6px;} QToolButton {border:0;background:transparent;padding:0;} QToolButton:hover {background:palette(alternate-base);border-radius:4px;}")
        layout = (QtWidgets.QVBoxLayout if vertical else QtWidgets.QHBoxLayout)(self)
        layout.setProperty("compactSpacing", 0)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        self.buttons = {}
        for key, text, color in [("add", "新增", "#35945b"),
                                 ("delete", "删除选中元素", "#d34b48"),
                                 ("hide", "隐藏选中元素", "#8655b2"),
                                 ("down", "已隐藏元素", "#8655b2")]:
            button = QtWidgets.QToolButton(self)
            button.setIcon(action_icon("plus" if key == "add" else key, button, color))
            button.setIconSize(QtCore.QSize(20, 20))
            button.setToolTip(text)
            button.setAccessibleName(text)
            button.setMinimumSize(26, 28)
            button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            layout.addWidget(button, 1)
            self.buttons[key] = button
            if key in {"delete", "hide"}:
                button.installEventFilter(self)
        self.vertical = vertical
        if vertical:
            self.setFixedSize(40, 136)
            for button in self.buttons.values():button.setFixedSize(34, 32)
        else:
            self.setFixedHeight(30)
            for button in self.buttons.values():
                button.setFixedHeight(24)
        self.buttons['add'].clicked.connect(self.add)
        self.buttons['delete'].clicked.connect(lambda: self.command('remove'))
        self.buttons['hide'].clicked.connect(lambda: self.command('hide'))
        self.buttons['down'].clicked.connect(self.show_hidden)
        for key in ('hide','down'):
            button=self.buttons[key]
            button.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            button.customContextMenuRequested.connect(lambda pos:self.open_hidden_panel())
        self.sync()

    def command(self, name):
        from tailor import element_actions
        doc, chosen = self.command_target()
        if chosen is None:
            if self.scope is None and name == 'hide':
                doc.main_window.statusBar().showMessage('请先选择要隐藏的元素。', 3000)
            return
        getattr(element_actions, name)(doc, chosen=chosen)
        self.sync()

    def command_target(self):
        from tailor.element_actions import target
        if self.scope == "fit":
            choice = getattr(self.doc, "fit_result_choice", None)
            entry = choice.currentData() if choice is not None else None
            return (entry[0], ("fit", entry[1])) if entry else (self.doc, None)
        doc = self.action_document()
        if self.scope == 'processing':
            panel = doc.__dict__.get('processing_controls', doc.__dict__.get('_processing_controls'))
            result = getattr(panel, 'selected_result', None)
            return doc, ('processing-result', result) if result is not None else None
        if self.scope == 'legend':
            legend = getattr(doc, 'legend_controls', None)
            key = legend.target.currentData() if legend is not None and legend.target.count() > 1 else None
            if key == '__all__':
                return doc, ('legend', None)
            return doc, ('legend-row', key) if key is not None else None
        if self.scope == 'annotations':
            annotations = getattr(doc, 'annotations', None)
            record = annotations.current() if annotations is not None else None
            return doc, ('annotation', record['id']) if record and record['visible'] else None
        if self.scope == 'insets':
            collection = getattr(getattr(doc, 'extras', None), 'collection', None)
            inset = collection.current() if collection is not None else None
            return doc, ('inset', collection.selected) if inset and inset.cfg['inset']['enabled'] else None
        chosen = target(doc)
        if chosen and self.scope == "columns":
            chosen = ("columns", None)
        return doc, chosen

    def refresh_action_hints(self):
        from tailor.element_hints import target_caption
        doc, chosen = self.command_target()
        caption = target_caption(doc, chosen)
        for key, verb in (("delete", "删除"), ("hide", "隐藏")):
            text = verb + "：" + caption
            if key == "hide":
                text += "；右键查看已隐藏元素"
            self.buttons[key].setToolTip(text)
            self.buttons[key].setAccessibleName(text)

    def eventFilter(self, watched, event):
        if event.type() in {QtCore.QEvent.Enter, QtCore.QEvent.ToolTip}:
            self.refresh_action_hints()
        return super().eventFilter(watched, event)

    def action_document(self):
        if self.scope == "fit":
            from tailor.fit_workflow import fit_context

            return fit_context(self.doc)
        if self.scope is None:
            from tailor.element_actions import action_document
            return action_document(self.doc)
        return self.doc

    def add(self):
        if self.add_callback:
            self.add_callback()
        elif self.scope is None:
            from tailor.element_actions import target
            chosen = target(self.doc)
            kind = chosen[0] if chosen else None
            if kind == "annotation":
                self.doc.annotations.panel.open_add_menu()
            elif kind == "inset":
                self.doc.extras.collection.add_entry(deferred=True)
            elif kind in {"legend", "legend-row"}:
                self.doc.legend_controls.add_entry()
            else:
                self.add_curves()
        else:
            self.add_curves()

    def add_curves(self):
        menu = QtWidgets.QMenu(self)
        self.fill_curve_menu(menu)
        self.popup(menu)

    def fill_curve_menu(self, menu):
        from tailor.document_names import sources
        from tailor.column_titles import display
        from tailor.curve_documents import add_column
        from tailor.choice_catalog import visible_columns

        doc = self.action_document()
        source = sources(doc)
        if source:
            sheet = source[0].data_sheet
            deleted = doc.presentation.extra_settings.get("deleted_curves", [])
            used = {p.model.y_col for p in source if p.id not in deleted}
            for key in visible_columns(sheet.model):
                if key not in used and key != source[0].model.x_col:
                    menu.addAction(display(sheet.model, key),
                        lambda checked=False, k=key: add_column(doc, sheet, k))
        if not menu.actions():
            menu.addAction("没有未绘制的数据列").setEnabled(False)

    def popup(self, menu):
        self._popup = menu
        menu.setMinimumWidth(max(self.width(), 170))
        menu.popup(self.mapToGlobal(QtCore.QPoint(0, self.height())))

    def open_hidden_panel(self):
        from tailor.element_actions import menu
        menu(self.action_document(), 'hidden', scope=self.scope)

    def show_hidden(self):
        if self.vertical:
            self.open_hidden_panel()
            return
        from tailor.element_actions import hidden_items
        menu = QtWidgets.QMenu(self)
        for text, callback in hidden_items(self.action_document(), self.scope):
            menu.addAction(text, lambda checked=False, cb=callback: (cb(), self.sync()))
        if not menu.actions():
            menu.addAction("没有隐藏的元素").setEnabled(False)
        self.popup(menu)

    def sync(self):
        selected = self.command_target()[1] is not None
        self.buttons['delete'].setEnabled(selected)
        self.buttons['hide'].setEnabled(selected or self.vertical)
        if self.scope=='processing' and not hasattr(self.doc,'presentation'):
            self.buttons['hide'].setEnabled(False)
            self.buttons['down'].setEnabled(False)
