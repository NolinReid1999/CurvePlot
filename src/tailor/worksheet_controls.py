"""Controls inside the existing worksheet inspector."""

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from tailor.cell_formulas import FUNCTIONS, REFERENCE
from tailor.column_titles import letters, remark
from tailor.dialogs import CurveDialog
from tailor.graph_controls import combo, row
from tailor.spreadsheet_delegate import ARROWS
from tailor.worksheet_rows import COMPARISONS, deduplicate, filter_mask, sort_rows


def menu_button(title, actions):
    button = QtWidgets.QPushButton(title)
    menu = QtWidgets.QMenu(button)
    for label, command in actions:
        menu.addAction(label).triggered.connect(lambda checked=False, command=command: command())
    button.setMenu(menu)
    return button


def column_choices(sheet):
    return [(f"{letters(i)} · {remark(sheet.model, key)}", key)
            for i, key in enumerate(sheet.model.columnLabels())]


def column_index(name):
    index = 0
    for character in name.upper():
        index = index * 26 + ord(character) - 64
    return index - 1


class WorksheetFormula(QtWidgets.QWidget):
    def __init__(self, sheet):
        super().__init__(sheet)
        self.sheet = sheet
        self.view = sheet.ui.data_view
        self.target = QtCore.QPersistentModelIndex()
        self.original_focus_policy = None
        self.address = QtWidgets.QLineEdit(placeholderText="单元格地址")
        self.address.setAccessibleName("定位单元格或选区")
        self.address.setFixedWidth(78)
        self.address.setAlignment(QtCore.Qt.AlignCenter)
        self.address.returnPressed.connect(self.go_to_address)
        self.editor = QtWidgets.QLineEdit(placeholderText="单元格内容或公式")
        self.editor.setAccessibleName("单元格内容或公式")
        self.editor.textEdited.connect(self.start_edit)
        self.editor.installEventFilter(self)
        functions = menu_button("ƒx  常用函数", [
            (name, lambda name=name: self.insert_function(name)) for name in FUNCTIONS
        ])
        recalc = QtWidgets.QPushButton("重算")
        recalc.setToolTip("重新计算当前工作表（F9）")
        recalc.clicked.connect(self.recalculate)
        self.confirm = QtWidgets.QToolButton(text="✓", toolTip="提交")
        self.cancel = QtWidgets.QToolButton(text="×", toolTip="取消修改")
        self.confirm.clicked.connect(self.commit)
        self.cancel.clicked.connect(self.reset)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(row(self.address, functions, recalc))
        layout.addWidget(row(self.editor, self.cancel, self.confirm))
        shortcut = QtGui.QShortcut("F9", sheet)
        shortcut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.recalculate)
        sheet.selection.currentChanged.connect(self.update_current)
        sheet.model.dataChanged.connect(self.refresh_value)
        sheet.model.modelReset.connect(self.refresh_value)
        self.refresh_value()

    def update_current(self, current, previous):
        self.reset()

    def refresh_value(self, *args):
        if self.target.isValid():
            return
        index = self.view.currentIndex()
        self.address.setText(f"{letters(index.column())}{index.row()+1}" if index.isValid() else "")
        draft = self.view.itemDelegate().draft(index) if index.isValid() else None
        value = index.data(QtCore.Qt.EditRole) if index.isValid() else ""
        self.editor.setText(draft if draft is not None else str(value or ""))
        editable = bool(index.isValid() and index.flags() & QtCore.Qt.ItemIsEditable)
        self.editor.setReadOnly(not editable)
        self.confirm.hide()
        self.cancel.hide()

    def start_edit(self, text):
        if not self.target.isValid():
            self.target = QtCore.QPersistentModelIndex(self.view.currentIndex())
            self.original_focus_policy = self.view.focusPolicy()
        if self.target.isValid():
            policy = QtCore.Qt.TabFocus if text.lstrip().startswith("=") else self.original_focus_policy
            self.view.setFocusPolicy(policy)
            self.confirm.show()
            self.cancel.show()

    def reference_target(self):
        if self.target.isValid() and self.editor.hasFocus() and self.editor.text().lstrip().startswith("="):
            return self.editor, self.target
        return None

    def insert_function(self, name):
        if self.editor.isReadOnly():
            return
        text = self.editor.text()
        if not self.target.isValid() or not text.lstrip().startswith("="):
            text = "="
            self.editor.setText(text)
            self.editor.end(False)
        self.editor.insert(f"{name}()")
        self.editor.setCursorPosition(self.editor.cursorPosition()-1)
        self.editor.setFocus()
        self.start_edit(self.editor.text())

    def reset(self):
        if self.target.isValid():
            self.view.set_formula_reference()
        if self.original_focus_policy is not None:
            self.view.setFocusPolicy(self.original_focus_policy)
        self.original_focus_policy = None
        self.target = QtCore.QPersistentModelIndex()
        self.refresh_value()

    def commit(self):
        if not self.target.isValid():
            return True
        index = QtCore.QModelIndex(self.target)
        if not self.sheet.page_model.setData(index, self.editor.text(), QtCore.Qt.EditRole):
            self.editor.setFocus()
            return False
        self.view.itemDelegate().clear_draft(index)
        self.reset()
        return True

    def eventFilter(self, watched, event):
        if watched is self.editor and event.type() == QtCore.QEvent.KeyPress:
            key, modifiers = event.key(), event.modifiers()
            if key == QtCore.Qt.Key_Escape and self.target.isValid():
                self.reset()
                self.view.setFocus()
                return True
            plain_arrow = key in ARROWS and not modifiers & ~QtCore.Qt.KeypadModifier
            if plain_arrow or key in {QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab}:
                if not self.target.isValid():
                    return super().eventFilter(watched, event)
                index = QtCore.QModelIndex(self.target)
                committed = self.commit()
                if not committed and plain_arrow:
                    self.view.itemDelegate().save_draft(index, self.editor.text())
                    self.reset()
                    self.sheet.main_window.statusBar().showMessage("输入已保留在原格，返回可继续编辑。", 3000)
                if committed or plain_arrow:
                    self.view.setFocus()
                    self.sheet.move_after_edit(index, key, bool(modifiers & QtCore.Qt.ShiftModifier)
                                               or key == QtCore.Qt.Key_Backtab)
                return True
        return super().eventFilter(watched, event)

    def go_to_address(self):
        match = REFERENCE.fullmatch(self.address.text().strip())
        if match is None:
            self.sheet.main_window.statusBar().showMessage("请输入 A1 或 A1:C3 格式的地址。", 3000)
            return
        addresses = [(int(match[4])-1, column_index(match[2]))]
        if match[6] is not None:
            addresses.append((int(match[8])-1, column_index(match[6])))
        indexes = [self.sheet.page_model.index(r, c) for r, c in addresses]
        if not all(index.isValid() for index in indexes):
            self.sheet.main_window.statusBar().showMessage("地址超出当前工作表。", 3000)
            return
        if not self.commit():
            return
        first, last = indexes[0], indexes[-1]
        self.view.setCurrentIndex(first)
        self.sheet.selection.select(QtCore.QItemSelection(first, last), QtCore.QItemSelectionModel.ClearAndSelect)
        self.view.scrollTo(first)
        self.view.setFocus()

    def recalculate(self):
        if not self.commit():
            return
        self.sheet.model.data_model.recalculate_all_columns()
        self.sheet.model._notify_data()
        self.sheet.main_window.statusBar().showMessage("当前工作表已重算。", 2500)


class WorksheetOperations:
    def __init__(self, sheet):
        self.sheet = sheet
        self.rules = []
        self.filter_timer = QtCore.QTimer(sheet, singleShot=True)
        self.filter_timer.timeout.connect(self.refresh_filter)
        for signal in (sheet.model.modelReset, sheet.model.dataChanged,
                       sheet.model.rowsInserted, sheet.model.rowsRemoved, sheet.model.columnsRemoved):
            signal.connect(self.schedule_filter)

    def panel(self):
        sheet = self.sheet
        paste = menu_button("选择性粘贴", [
            ("仅粘贴数值", lambda: sheet.paste_cells(values_only=True)),
            ("转置粘贴", lambda: sheet.paste_cells(transpose=True)),
        ])
        fill = menu_button("填充选区", [
            ("向下填充", lambda: sheet.fill_selection("down")),
            ("向右填充", lambda: sheet.fill_selection("right")),
            ("等差序列", lambda: sheet.fill_selection("sequence")),
        ])
        restore = ("恢复全部隐藏行", lambda: sheet.model.set_rows_hidden([(0, sheet.model.rowCount())], False))
        bulk = menu_button("批量行操作", [
            ("在选区上方插入…", lambda: self.insert_rows(False)),
            ("在选区下方插入…", lambda: self.insert_rows(True)),
            ("删除所选行", lambda: sheet.remove_selected_row(any_cells=True)),
            ("隐藏所选行", lambda: sheet.hide_selected_rows(any_cells=True)), restore,
        ])
        sizes = [
            menu_button(label, [
                ("适应内容", lambda horizontal=horizontal: self.resize_selection(horizontal, False)),
                ("恢复默认尺寸", lambda horizontal=horizontal: self.resize_selection(horizontal, True)),
            ])
            for label, horizontal in (("行高", False), ("列宽", True))
        ]
        container = QtWidgets.QVBoxLayout()
        container.addWidget(row(paste, fill))
        container.addWidget(row(bulk, *sizes))
        return container

    def insert_rows(self, below):
        view = self.sheet.ui.data_view
        if not view.currentIndex().isValid():
            return
        spans = self.sheet.selected_row_spans(any_cells=True)
        if spans:
            target = max(start + size for start, size in spans) if below else min(start for start, _ in spans)
        else:
            target = view.currentIndex().row() + int(below)
        self.sheet.insert_rows_at(target)

    def resize_selection(self, horizontal, reset):
        view = self.sheet.ui.data_view
        header = view.horizontalHeader() if horizontal else view.verticalHeader()
        current = view.currentIndex()
        if not current.isValid():
            return
        sections = set()
        for block in self.sheet.selection.selection():
            low, high = (block.left(), block.right()) if horizontal else (block.top(), block.bottom())
            sections.update(range(low, high + 1))
        if not sections:
            sections.add(current.column() if horizontal else current.row())
        for index in sorted(sections):
            if reset:
                header.resizeSection(index, 150 if horizontal else header.defaultSectionSize())
            elif horizontal:
                view.resizeColumnToContents(index)
            else:
                view.resizeRowToContents(index)

    def sort(self):
        choices = column_choices(self.sheet)
        if not choices:
            return
        dialog = CurveDialog(self.sheet, "多列排序")
        fields = []

        def add():
            key = combo(choices)
            key.setCurrentIndex(min(len(fields), len(choices)-1))
            direction = combo([("升序", True), ("降序", False)])
            controls = row(key, direction)
            fields.append((key, direction))
            dialog.body.insertWidget(len(fields)-1, controls)
            add_button.setEnabled(len(fields) < len(choices))

        def apply():
            keys = [field.currentData() for field, _ in fields]
            if len(set(keys)) != len(keys):
                return self.message("请选择不同的排序列。")
            positions = [self.sheet.model.columnLabels().index(key) for key in keys]
            if sort_rows(self.sheet.column_preferences, positions, [field.currentData() for _, field in fields]):
                dialog.accept()

        add_button = QtWidgets.QPushButton("添加排序条件")
        add_button.clicked.connect(add)
        dialog.body.addWidget(add_button)
        add()
        if len(choices) > 1:
            add()
        dialog.add_action("取消", dialog.reject)
        dialog.add_action("排序", apply, primary=True)
        dialog.exec()

    def filter(self):
        choices = column_choices(self.sheet)
        if not choices:
            return
        dialog = CurveDialog(self.sheet, "筛选")
        fields = []

        def add(rule=None):
            join = combo([("并且", "and"), ("或者", "or")])
            key = combo(choices)
            operation = combo([(label, token) for token, (label, _) in COMPARISONS.items()])
            value = QtWidgets.QLineEdit(placeholderText="筛选值")
            if rule:
                column, op, text, how = rule
                key.setCurrentIndex(max(0, key.findData(column)))
                operation.setCurrentIndex(max(0, operation.findData(op)))
                join.setCurrentIndex(max(0, join.findData(how)))
                value.setText(text)
            controls = row(join, key, operation, value) if fields else row(key, operation, value)
            fields.append((key, operation, value, join))
            dialog.body.insertWidget(len(fields)-1, controls)

        def apply():
            rules = [(key.currentData(), op.currentData(), value.text(), join.currentData())
                     for key, op, value, join in fields]
            if self.set_filter(rules):
                dialog.accept()

        add_button = QtWidgets.QPushButton("添加筛选条件")
        add_button.clicked.connect(lambda: add())
        dialog.body.addWidget(add_button)
        for rule in self.rules or [None]:
            add(rule)
        dialog.add_action("清除筛选", lambda: (self.set_filter([]), dialog.accept()))
        dialog.add_action("取消", dialog.reject)
        dialog.add_action("应用筛选", apply, primary=True)
        dialog.exec()

    def schedule_filter(self, *args):
        if self.rules:
            self.filter_timer.start(0)

    def refresh_filter(self):
        retained = [rule for rule in self.rules if rule[0] in self.sheet.model.columnLabels()]
        if not self.set_filter(retained):
            self.set_filter([])

    def set_filter(self, rules):
        try:
            mask = filter_mask(self.sheet.model.data_model._data, rules)
        except ValueError as error:
            self.message(str(error))
            return False
        self.rules = rules
        self.sheet._filtered_rows = set(np.flatnonzero(~mask))
        self.sheet.sync_hidden_rows()
        self.sheet.plot_type_picker.set_filter_available(bool(rules))
        return True

    def dedupe(self):
        choices = column_choices(self.sheet)
        if not choices:
            return
        dialog = CurveDialog(self.sheet, "去重")
        keys = QtWidgets.QListWidget()
        selected = set(self.sheet.column_preferences.columns())
        for i, (title, key) in enumerate(choices):
            item = QtWidgets.QListWidgetItem(title, keys)
            item.setData(QtCore.Qt.UserRole, key)
            item.setCheckState(QtCore.Qt.Checked if i in selected else QtCore.Qt.Unchecked)
        keys.setFixedHeight(125)
        keep = combo([("第一条记录", "first"), ("最后一条记录", "last")])
        dialog.body.addWidget(keys)
        dialog.body.addWidget(row("保留", keep))

        def apply():
            marked = [keys.item(i).data(QtCore.Qt.UserRole) for i in range(keys.count())
                      if keys.item(i).checkState() == QtCore.Qt.Checked]
            if not marked:
                return self.message("请选择用来判断重复的列。")
            if deduplicate(self.sheet.model, marked, keep.currentData()):
                dialog.accept()

        dialog.add_action("取消", dialog.reject)
        dialog.add_action("去重", apply, primary=True)
        dialog.exec()

    def message(self, message):
        self.sheet.main_window.statusBar().showMessage(message, 3500)
