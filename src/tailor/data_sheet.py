import numpy as np
import sys
from PySide6 import QtCore, QtGui, QtWidgets

from tailor import dialogs
from tailor.clipboard_matrix import parse_matrix
from tailor.clipboard_worker import ClipboardReader, ClipboardWriter, row_text
from tailor.continuous_table import ContinuousTable, ContinuousTableView, RowHeader
from tailor.qdata_model import MSG_TIMEOUT
from tailor.sequence_dialog import SequenceDialog
from tailor.spreadsheet_delegate import SpreadsheetDelegate
from tailor.spreadsheet_model import SpreadsheetModel as QDataModel
from tailor.ui_data_sheet import Ui_DataSheet
from tailor.platform_shortcuts import shortcut


class DataSheet(QtWidgets.QWidget):
    model: QDataModel = None
    selection: QtCore.QItemSelectionModel
    name: str = None
    id: int

    def __init__(self, name, id, main_window):
        super().__init__()
        self.ui = Ui_DataSheet()
        self.ui.setupUi(self)
        self.setup_virtual_table()

        self.name = name
        self.id = id
        self.main_window = main_window
        self.clipboard = QtWidgets.QApplication.clipboard()

        self._clipboard_job = None
        self._edit_revision = 0
        self._worksheet_clipboard = None
        self._filtered_rows = set()
        self.setup_data_model()
        self.model.historyChanged.connect(self._revision_changed)

        self.connect_ui_events()
        self.setup_keyboard_shortcuts()

        # Header highlighting must not scan every source row during repaint.
        # FastHeader is installed before UI signal wiring in setup_data_model.
        # Make columns resizable
        self.ui.data_view.horizontalHeader().setSectionResizeMode(
            self.ui.data_view.horizontalHeader().ResizeMode.Interactive
        )

        self.ui.data_view.setItemDelegate(SpreadsheetDelegate(self))
        self.setup_operation_panel()
        self.setup_table_splitter()
        self.ui.data_view.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)

        self.ui.data_view.customContextMenuRequested.connect(self.cell_menu)
        self._header_selection = None
        self._applied_hidden_rows = set()
        self.model.modelReset.connect(lambda: self.sync_hidden_rows(force=True))
        self.model.rowsInserted.connect(lambda *args: self.sync_hidden_rows(force=True))
        self.model.rowsRemoved.connect(lambda *args: self.sync_hidden_rows(force=True))
        self.model.hiddenRowsChanged.connect(self.sync_hidden_rows)
        self.ui.horizontalLayout.setContentsMargins(0, 0, 0, 0)
        self.ui.horizontalLayout.setSpacing(3)
        header = self.ui.data_view.verticalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.Fixed)
        header.setDefaultSectionSize(25)
        self.ui.data_view.setAlternatingRowColors(True)
        self.ui.data_view.setSelectionMode(
            QtWidgets.QAbstractItemView.ExtendedSelection
        )
        self.ui.data_view.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectItems)
        self.ui.data_view.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.AnyKeyPressed
        )
        self.ui.data_view.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.ui.data_view.setVerticalScrollMode(
            QtWidgets.QAbstractItemView.ScrollPerPixel
        )
        for header, kind in (
            (self.ui.data_view.verticalHeader(), "row"),
            (self.ui.data_view.horizontalHeader(), "column"),
        ):
            header.sectionPressed.connect(
                lambda _, kind=kind: self.set_header_selection(kind)
            )
            header.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            header.customContextMenuRequested.connect(
                lambda point, h=header, k=kind: self.header_menu(h, k, point)
            )

        # Start at (0, 0)
        self.ui.data_view.setCurrentIndex(self.page_model.index(0, 0))
        from tailor.appearance import manager

        manager().register(self)

    def setup_virtual_table(self):
        original_view = self.ui.data_view
        self.ui.data_view = ContinuousTableView(self)
        self.ui.data_view.parent_sheet = self
        self.ui.data_view.setObjectName(original_view.objectName())
        self.ui.data_view.setSizePolicy(original_view.sizePolicy())
        self.ui.horizontalLayout.replaceWidget(original_view, self.ui.data_view)
        original_view.deleteLater()

    def setup_table_splitter(self):
        self.ui.horizontalLayout.removeWidget(self.ui.data_view)
        self.ui.horizontalLayout.removeWidget(self.ui.groupBox)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal, self)
        splitter.addWidget(self.ui.data_view)
        from tailor.ui_widgets import InspectorTabs

        self.property_tabs = InspectorTabs(self, order_scope="table")
        self.ui.groupBox.setTitle("")
        self.ui.groupBox.setStyleSheet(
            "QGroupBox { border: 0; margin: 0; padding: 0; }"
        )
        from tailor.fold_panel import stack
        source = self.ui.verticalLayout
        buttons = {}
        remainder = []
        while source.count():
            item = source.takeAt(0)
            widget = item.widget()
            if isinstance(widget, QtWidgets.QPushButton):
                buttons[widget.text()] = widget
            elif widget is not None:
                remainder.append(widget)
        from tailor.graph_controls import row

        excel = QtWidgets.QPushButton("Excel")
        exporter = getattr(self.main_window, "export_excel", None)
        if callable(exporter):
            excel.clicked.connect(exporter)
        else:
            excel.setEnabled(False)
        csv = buttons["导出表格 CSV…"]
        csv.setText("CSV")
        from tailor.column_preferences import ColumnPreferences

        panel = ColumnPreferences(
            self, stack(row("导入", buttons["导入数据…"]),
                        row("导出", excel, csv))
        )
        for name in ("在末尾添加行…", "添加列"):
            buttons[name].hide()
        calculation = QtWidgets.QWidget()
        calculation_layout = QtWidgets.QVBoxLayout(calculation)
        calculation_layout.addLayout(self.ui.formLayout)
        calculation_layout.addWidget(buttons["添加计算列"])
        calculation.setParent(self)
        calculation.hide()
        from tailor.plot_types import PlotTypePicker

        self.plot_type_picker = PlotTypePicker(self, buttons["绘图…"])
        panel.add_section("绘图", self.plot_type_picker, True)
        panel.add_section("公式与定位", self.worksheet_formula, True)
        panel.add_section("选区操作", self.worksheet_operations.panel(), True)
        location = QtWidgets.QVBoxLayout()
        for widget in remainder:
            if widget is self.jump or widget is self.page_label:
                location.addWidget(widget)
            else:
                widget.hide()
        self.ui.groupBox.hide()
        panel.add_section("定位", location)
        self.property_tabs.addTab(panel, "导入与绘图")
        self._table_panel_placeholders = {}
        for key, title in (("processing_controls", "处理"), ("advanced_controls", "高级")):
            placeholder = QtWidgets.QWidget(self.property_tabs)
            self._table_panel_placeholders[key] = placeholder
            self.property_tabs.addTab(placeholder, title)
        self.property_tabs.currentChanged.connect(self.load_current_table_panel)
        self.property_tabs.setCurrentWidget(panel)
        self.property_tabs.setMinimumWidth(380)
        self.property_tabs.setMaximumWidth(16777215)
        from tailor.quick_actions import QuickActions

        self.quick_actions = QuickActions(self)
        splitter.addWidget(self.quick_actions)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)
        splitter.addWidget(self.property_tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([720, 46, 390])
        self.ui.horizontalLayout.addWidget(splitter)
        from tailor.inspector_width import bind_width

        bind_width(splitter, self.property_tabs, "table")

    @property
    def processing_controls(self):
        from tailor.processing_controls import ProcessingControls

        return self.table_panel("processing_controls", ProcessingControls)

    @property
    def advanced_controls(self):
        from tailor.advanced_plotting import AdvancedControls

        return self.table_panel("advanced_controls", AdvancedControls)

    def table_panel(self, name, factory):
        existing = getattr(self, "_" + name, None)
        if existing is not None:
            return existing
        placeholder = self._table_panel_placeholders.pop(name)
        tabs = self.property_tabs
        index = tabs.indexOf(placeholder)
        title = tabs.tabText(index)
        selected = tabs.currentWidget() is placeholder
        panel = factory(self, lazy=sys.platform == 'win32')
        setattr(self, "_" + name, panel)
        with QtCore.QSignalBlocker(tabs):
            tabs.removeTab(index)
            tabs.insertTab(index, panel, title)
            if hasattr(panel, "install_category_picker"):
                panel.install_category_picker(tabs, index)
            if selected:
                tabs.setCurrentWidget(panel)
        placeholder.deleteLater()
        return panel

    def load_current_table_panel(self, index):
        current = self.property_tabs.widget(index)
        for name, placeholder in tuple(self._table_panel_placeholders.items()):
            if current is placeholder:
                getattr(self, name)
                break

    def setup_operation_panel(self):
        # One compact operation area; row/column context menus follow spreadsheet conventions.
        for button in self.ui.groupBox.findChildren(QtWidgets.QPushButton):
            button.hide()
        layout = self.ui.verticalLayout
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
        self.ui.groupBox.setTitle("数据与绘图")
        self.ui.groupBox.setMaximumWidth(440)
        for title, callback in (
            (f"撤销 {shortcut('Undo')}", self.model.undo),
            (f"重做 {shortcut('Redo')}", self.model.redo),
            ("导入数据…", self.main_window.import_csv),
            ("导出表格 CSV…", self.main_window.export_csv),
            ("在末尾添加行…", self.add_rows_dialog),
            ("添加列", self.add_column),
            ("添加计算列", self.add_calculated_column),
            ("绘图…", self.main_window.ask_and_create_plot_tab),
        ):
            button = QtWidgets.QPushButton(title, self)
            button.clicked.connect(callback)
            if title.startswith("撤销"):
                self.undo_button = button
            elif title.startswith("重做"):
                self.redo_button = button
            layout.addWidget(button)
            if title.startswith(("撤销", "重做")):
                button.hide()
        self.model.historyChanged.connect(self.update_history_buttons)
        self.update_history_buttons()
        layout.addLayout(self.ui.formLayout)
        self.ui.nameLabel.setText("列名")
        self.ui.formulaLabel.setText("公式")
        layout.addSpacing(12)
        label = QtWidgets.QLabel("连续表格", self)
        layout.addWidget(label)
        self.page_label = QtWidgets.QLabel(self)
        layout.addWidget(self.page_label)
        self.jump = QtWidgets.QSpinBox(self)
        self.jump.setRange(1, 2147483647)
        self.jump.setPrefix("定位行 ")
        self.jump.editingFinished.connect(lambda: self.go_to_row(self.jump.value() - 1))
        layout.addWidget(self.jump)
        hint = QtWidgets.QLabel(
            f"双击或直接输入编辑 · Tab 横移\n右键行号/列名：插入、删除\n{shortcut('Copy')} / {shortcut('Paste')}：复制、粘贴",
            self,
        )
        layout.addWidget(hint)
        layout.addStretch()
        for signal in (
            self.page_model.modelReset,
            self.page_model.rowsInserted,
            self.page_model.rowsRemoved,
            self.page_model.columnsInserted,
            self.page_model.columnsRemoved,
        ):
            signal.connect(self.update_page_label)
        self.update_page_label()

    def _revision_changed(self):
        self._edit_revision += 1

    def clipboard_busy(self):
        return self._clipboard_job is not None

    def update_history_buttons(self):
        self.undo_button.setEnabled(self.model.can_undo)
        self.redo_button.setEnabled(self.model.can_redo)

    def update_page_label(self, *args):
        total = self.model.rowCount()
        header = self.ui.data_view.verticalHeader()
        header.setMinimumWidth(
            header.fontMetrics().horizontalAdvance(str(max(1, total))) + 18
        )
        self.jump.setMaximum(max(1, total))
        self.jump.setValue(min(max(1, total), self.page_model.offset + 1))
        self.page_label.setText(f"{total:,} 行 × {self.model.columnCount()} 列")

    def go_to_row(self, row):
        row = max(0, min(row, self.model.rowCount() - 1))
        self.page_model.show_row(row)
        index = self.page_model.mapFromSource(self.model.index(row, 0))
        self.ui.data_view.setCurrentIndex(index)
        self.ui.data_view.scrollTo(index)
        self.jump.setValue(row + 1)

    def fit_selected_columns(self):
        from tailor.selected_column_fit import fit_selected_columns

        fit_selected_columns(self)

    def set_header_selection(self, kind):
        self._header_selection = kind

    def cell_menu(self, point):
        view = self.ui.data_view
        index = view.indexAt(point)
        if index.isValid() and not self.selection.isSelected(index):
            self.set_header_selection(None)
            view.setCurrentIndex(index)
        menu = self.table_context_menu()
        menu.exec(view.viewport().mapToGlobal(point))
        menu.deleteLater()

    def table_context_menu(self):
        from tailor.exclusions import set_cells, table_cells
        from tailor.ui_theme import action_icon

        menu = QtWidgets.QMenu(self)
        menu.addAction("排除选中数据", lambda: set_cells(self.model, table_cells(self), True))
        menu.addAction("恢复选中数据", lambda: set_cells(self.model, table_cells(self), False))
        menu.addSeparator()
        trash = action_icon("delete", self, "#d34b48")
        eye = action_icon("hide", self, "#8655b2")
        show = action_icon("show", self, "#8655b2")
        menu.addAction(trash, "删除行", lambda: self.remove_selected_row(any_cells=True))
        menu.addAction(eye, "隐藏行", lambda: self.hide_selected_rows(any_cells=True))
        restore_rows = QtWidgets.QMenu("取消隐藏行", menu)
        restore_rows.setIcon(show)
        menu.addMenu(restore_rows)
        self.fill_hidden_rows_menu(restore_rows)
        columns = self.column_preferences
        menu.addAction(trash, "删除列", columns.delete_columns)
        menu.addAction(eye, "隐藏列", columns.hide_columns)
        restore_columns = QtWidgets.QMenu("取消隐藏列", menu)
        restore_columns.setIcon(show)
        menu.addMenu(restore_columns)
        columns.fill_hidden_columns_menu(restore_columns)
        selected = self.selection.hasSelection()
        for action in menu.actions():
            if action.menu() is not None:
                action.setEnabled(bool(action.menu().actions()))
            elif not action.isSeparator():
                action.setEnabled(selected)
        menu.addSeparator()
        insert_rows = QtWidgets.QMenu("插入行", menu)
        menu.addMenu(insert_rows)
        spans = sorted(self.selected_row_spans(any_cells=True)) if not self.selected_full_columns() else []
        current = self.ui.data_view.currentIndex()
        first = spans[0][0] if spans else max(0, current.row() + self.page_model.offset)
        last = max(start + count for start, count in spans) if spans else min(first + 1, self.model.rowCount())
        insert_rows.addAction("上方…").triggered.connect(lambda: self.insert_rows_at(first))
        insert_rows.addAction("下方…").triggered.connect(lambda: self.insert_rows_at(last))
        columns.add_context_menu(menu)
        menu._column_submenus.extend((restore_rows, restore_columns, insert_rows))
        return menu

    def header_menu(self, header, kind, point):
        section = header.logicalIndexAt(point)
        if section < 0:
            return
        if kind == "column" and section not in self.selected_full_columns():
            self.ui.data_view.selectColumn(section)
        elif kind == "row" and not any(
            first <= section < first + count for first, count in self.selected_row_spans()
        ):
            self.ui.data_view.selectRow(section)
        self.set_header_selection(kind)
        menu = self.table_context_menu()
        if kind == "row":
            menu.addSeparator()
            menu.addAction("生成行号到新列", lambda: self.model.append_column(
                np.arange(1, self.model.rowCount() + 1, dtype=float),
                name="Row", source="生成行号"
            ))
            menu.addAction("生成等差序列到新列…", self.generate_sequence)
        menu.exec(header.mapToGlobal(point))
        menu.deleteLater()

    def insert_rows_at(self, row):
        count, accepted = QtWidgets.QInputDialog.getInt(self, "插入", "数量：", 1, 1, 1000000)
        if accepted:
            self.model.insertRows(row, count)

    def generate_sequence(self):
        dialog = SequenceDialog(self.model.rowCount(), self)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.model.append_column(
                dialog.values,
                name=dialog.name_edit.text(),
                source=f"等差序列：起始值={dialog.start_edit.text()}；步长={dialog.step_edit.text()}",
            )

    def edit_column_properties(self, column):
        meta = self.model.column_metadata(column)
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("列属性")
        form = QtWidgets.QFormLayout(dialog)
        fields = {}
        for key, title in (("name", "变量名"), ("unit", "单位"), ("comment", "名称")):
            fields[key] = QtWidgets.QLineEdit(meta[key], dialog)
            form.addRow(title, fields[key])
        role = QtWidgets.QComboBox(dialog)
        role.addItems(["none", "X", "Y", "XErr", "YErr"])
        role.setCurrentText(meta["role"])
        form.addRow("角色", role)
        form.addRow("稳定 ID", QtWidgets.QLabel(meta["id"], dialog))
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel, dialog
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.model.set_column_metadata(
                column,
                role=role.currentText(),
                **{key: field.text() for key, field in fields.items()},
            )

    def connect_ui_events(self):
        # connect button signals
        self.ui.add_column_button.clicked.connect(self.add_column)
        self.ui.add_calculated_column_button.clicked.connect(self.add_calculated_column)
        # user interface events
        self.ui.data_view.horizontalHeader().sectionMoved.connect(self.column_moved)
        self.ui.name_edit.textEdited.connect(self.rename_selected_column)
        self.ui.formula_edit.textEdited.connect(self.update_column_expression)
        self.ui.create_plot_button.clicked.connect(
            self.main_window.ask_and_create_plot_tab
        )
        # Set up selection events
        self.selection = self.ui.data_view.selectionModel()
        self.selection.selectionChanged.connect(self.selection_changed)

    def setup_keyboard_shortcuts(self):
        self.ui.data_view.installEventFilter(self)
        self.ui.data_view.viewport().installEventFilter(self)
        cut = QtGui.QShortcut(QtGui.QKeySequence(QtGui.QKeySequence.Cut), self)
        cut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
        cut.activated.connect(self.cut_selected_cells)
        for sequence, callback in (
            (QtGui.QKeySequence.Undo, self.model.undo),
            (QtGui.QKeySequence.Redo, self.model.redo),
        ):
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(sequence), self)
            shortcut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
        for sequence, row in (
            ("Ctrl+Home", 0),
            ("Ctrl+End", -1),
            ("Meta+Home", 0),
            ("Meta+End", -1),
        ):
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(sequence), self)
            shortcut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(
                lambda r=row: self.go_to_row(self.model.rowCount() - 1 if r < 0 else r)
            )
        # Shortcut for backspace and delete: clear cell contents
        for key in QtCore.Qt.Key_Backspace, QtCore.Qt.Key_Delete:
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(key), self.ui.data_view)
            shortcut.setContext(QtCore.Qt.WidgetShortcut)
            shortcut.activated.connect(self.clear_selected_cells)

    def eventFilter(self, watched, event):
        if (watched is self.ui.data_view.viewport()
                and event.type() == QtCore.QEvent.MouseButtonPress
                and event.button() == QtCore.Qt.LeftButton):
            self.set_header_selection(None)
        if (
            watched is self.ui.data_view
            and event.type() == QtCore.QEvent.KeyPress
            and event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)
            and self.ui.data_view.state() != QtWidgets.QAbstractItemView.EditingState
        ):
            self.move_after_edit(
                self.ui.data_view.currentIndex(),
                event.key(),
                bool(event.modifiers() & QtCore.Qt.ShiftModifier),
            )
            return True
        return super().eventFilter(watched, event)

    def move_after_edit(self, index, key, backwards=False):
        if not index.isValid():
            return
        row, col = index.row(), index.column()
        view = self.ui.data_view
        direction = -1 if backwards else 1
        if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right):
            neighbor = view.adjacent_column(col, -1 if key == QtCore.Qt.Key_Left else 1)
            if neighbor >= 0:
                col = neighbor
        elif key in (QtCore.Qt.Key_Up, QtCore.Qt.Key_Down):
            step = -1 if key == QtCore.Qt.Key_Up else 1
            row = max(0, min(self.model.rowCount() - 1, row + step))
        elif key in (QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab):
            col += direction
            if col >= self.model.columnCount():
                col, row = 0, row + 1
            elif col < 0:
                if row == 0:
                    col = 0
                else:
                    col, row = self.model.columnCount() - 1, row - 1
        else:
            row = max(0, row + direction)
        if row >= self.model.rowCount() and not self.model.insertRow(
            self.model.rowCount()
        ):
            return
        # Row lookup targets column A. Cell navigation must keep the destination
        # column in the same view and let Qt reveal only the destination cell.
        view.setCurrentIndex(self.page_model.index(row, col))
        view.setFocus()
        self.jump.setValue(row + 1)

    def setup_data_model(self):
        """Set up the data model with some initial data."""
        self.model = QDataModel(main_window=self.main_window)
        self.model.setParent(self)
        from tailor.column_titles import metadata_changed, table_changed

        self.model.title_callback = lambda key: table_changed(self, key)
        self.model.metadata_callback = lambda key: metadata_changed(self, key)
        self.model.modelReset.connect(lambda: metadata_changed(self, None))
        self.model.removal_guard = lambda labels: (
            self.main_window.get_plots_which_use_columns(self, labels)
        )
        self.model.insertColumns(0, 2)
        self.model.insertRows(0, 20)
        self.model.renameColumn(0, "x")
        self.model.renameColumn(1, "y")
        self.model.set_column_metadata(0, role="X")
        self.model.set_column_metadata(1, role="Y")
        self.model.clear_history()
        self.model.editRejected.connect(
            lambda message: self.main_window.statusBar().showMessage(message)
        )

        # Set view and selection model
        self.page_model = ContinuousTable(self)
        self.page_model.setSourceModel(self.model)
        from tailor.metadata_header import MetadataHeader

        self.ui.data_view.setHorizontalHeader(MetadataHeader(self))
        self.ui.data_view.setVerticalHeader(RowHeader(self))
        self.ui.data_view.setModel(self.page_model)
        self.ui.data_view.setDragDropMode(QtWidgets.QTableView.NoDragDrop)

        # Set up header
        header = self.ui.data_view.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setMinimumSectionSize(150)
        header.setHighlightSections(False)
        self.ui.data_view.verticalHeader().setHighlightSections(False)

    def add_column(self):
        """Append a column and bring it into view."""
        self.insert_column(self.model.columnCount())

    def insert_column(self, column):
        vertical = self.ui.data_view.verticalScrollBar().value()
        if self.model.insertColumn(column):
            self.show_added_column(column, vertical)

    def add_calculated_column(self):
        """Add a calculated column to data model and select it."""
        col_index = self.model.columnCount()
        vertical=self.ui.data_view.verticalScrollBar().value()
        if self.model.insertCalculatedColumn(col_index):self.show_added_column(col_index,vertical)

    def show_added_column(self,col_index,vertical):
        view=self.ui.data_view
        selection=view.selectionModel()
        if self.page_model.rowCount():
            row=max(0,view.currentIndex().row())
            selection.setCurrentIndex(self.page_model.index(row,col_index),QtCore.QItemSelectionModel.NoUpdate)
            selection.select(self.page_model.index(row,col_index),QtCore.QItemSelectionModel.ClearAndSelect|QtCore.QItemSelectionModel.Columns)
        def reveal():
            view.reveal_column(col_index)
            view.verticalScrollBar().setValue(vertical)
        reveal();QtCore.QTimer.singleShot(0,view,reveal)
        self.ui.name_edit.selectAll()
        self.ui.name_edit.setFocus()

    def add_row(self):
        """Add row to data model."""
        self.model.insertRow(self.model.rowCount())
        self.page_model.show_row(self.model.rowCount() - 1)
        index = self.page_model.mapFromSource(
            self.model.index(self.model.rowCount() - 1, 0)
        )
        self.ui.data_view.setCurrentIndex(index)
        self.ui.data_view.scrollTo(index)

    def add_rows_dialog(self):
        count, accepted = QtWidgets.QInputDialog.getInt(
            self, "添加行", "在表格末尾添加的行数：", 100, 1, 1000000
        )
        if accepted:
            self.model.insertRows(self.model.rowCount(), count)
            self.page_model.show_row(self.model.rowCount() - 1)
            index = self.page_model.mapFromSource(
                self.model.index(self.model.rowCount() - 1, 0)
            )
            self.ui.data_view.setCurrentIndex(index)
            self.ui.data_view.scrollTo(index)

    def selected_full_columns(self):
        # Qt selectedColumns() checks flags for every row in a full column.
        # All source rows are selectable; determine coverage from rectangle bounds.
        ranges = list(self.selection.selection())
        result = []
        for column in range(self.model.columnCount()):
            intervals = sorted(
                (block.top(), block.bottom())
                for block in ranges
                if block.left() <= column <= block.right()
            )
            end = -1
            for first, last in intervals:
                if first > end + 1:
                    break
                end = max(end, last)
            if end >= self.model.rowCount() - 1 and self.model.rowCount():
                result.append(column)
        return result

    def get_selected_column_labels(self) -> list[str]:
        return [
            self.model.columnLabel(column) for column in self.selected_full_columns()
        ]

    def remove_selected_columns(self):
        """Remove selected column(s) from data model."""
        selected_columns = self.selected_full_columns()
        if selected_columns:
            self.model.remove_spans(
                [(column, 1) for column in selected_columns], columns=True
            )
        else:
            dialogs.show_warning_dialog(
                parent=self, msg="You must select one or more columns."
            )

    def selected_row_spans(self, *, any_cells=False):
        blocks = self.page_model.mapSelectionToSource(self.selection.selection())
        last = self.model.columnCount() - 1
        return [
            (block.top(), block.height()) for block in blocks
            if any_cells or (block.left() == 0 and block.right() == last)
        ]

    def selects_rows(self):
        if self._header_selection == "column":
            return False
        spans = self.selected_row_spans()
        return bool(spans) and (
            self._header_selection == "row" or not self.selected_full_columns()
        )

    def remove_selected_row(self, *, any_cells=False, cell=None):
        if cell is not None and cell.isValid() and not self.selection.isSelected(cell):
            spans = [(self.page_model.mapToSource(cell).row(), 1)]
        else:
            spans = self.selected_row_spans(any_cells=any_cells or cell is not None)
        if spans:
            self.model.remove_spans(spans)

    def hide_selected_rows(self, *, any_cells=False):
        self.model.set_rows_hidden(self.selected_row_spans(any_cells=any_cells), True)

    def sync_hidden_rows(self, *args, force=False):
        view = self.ui.data_view
        rows = self.model.data_model._hidden_rows | self._filtered_rows
        changed = self._applied_hidden_rows | rows if force else self._applied_hidden_rows ^ rows
        if not changed:
            return
        limit = self.model.rowCount()
        updates = view.updatesEnabled()
        view.setUpdatesEnabled(False)
        try:
            for row in changed:
                if row < limit:
                    view.setRowHidden(int(row), row in rows)
        finally:
            view.setUpdatesEnabled(updates)
        self._applied_hidden_rows = rows.copy()

    def hidden_row_items(self):
        from itertools import groupby

        rows = self.model.data_model._hidden_rows
        if not rows:
            return
        for _, group in groupby(enumerate(sorted(rows)), key=lambda pair: pair[1] - pair[0]):
            first = next(group)[1]
            last = max((row for _, row in group), default=first)
            title = f"第 {first + 1} 行" if first == last else f"第 {first + 1}–{last + 1} 行"
            span = (first, last - first + 1)
            yield title, lambda span=span: self.model.set_rows_hidden([span], False)
        yield "全部取消隐藏行", lambda: self.model.set_rows_hidden([(0, self.model.rowCount())], False)

    def fill_hidden_rows_menu(self, menu):
        for title, callback in self.hidden_row_items():
            menu.addAction(title, callback)

    def rename_selected_column(self, name):
        """Rename a column.

        Renames the currently selected column.

        Args:
            name: a QString containing the new name.
        """
        col_idx = self._selected_col_idx
        if col_idx is not None and name and name not in self.model.columnNames():
            new_name = self.model.renameColumn(col_idx, name)
            # Set the normalized name to the name edit field. This can
            # change the cursor position because characters may be replaced
            # (like spaces or digits at the start of the string). Move the
            # cursor to the 'expected' position: static with respect to the
            # end of the string.
            pos_from_end = len(name) - self.ui.name_edit.cursorPosition()
            new_pos = len(new_name) - pos_from_end
            self.ui.name_edit.setText(new_name)
            self.ui.name_edit.setCursorPosition(new_pos)

    def update_column_expression(self, expression):
        """Update a column expression.

        Tries to recalculate the values of the currently selected column in the
        data model.

        Args:
            expression: a QString containing the mathematical expression.
        """
        if self._selected_col_idx is not None:
            self.model.updateColumnExpression(self._selected_col_idx, expression)
            self.update_expression_border(self._selected_col_idx)

    def selection_changed(self, selected=None, deselected=None):
        """Handle selectionChanged events in the data view.

        When the selection is changed, the column index of the left-most cell in
        the first selection is used to identify the column name and the
        mathematical expression that is used to calculate the column values.
        These values are used to update the column information in the user
        interface.

        Note: the selected and deselected parameters are ignored. They only tell
        you about the changes in selection being made. So, for example, if you
        first select a column and then select a single cell within that column,
        selected will be empty (no extra cells selected) and deselected will
        contain all other cells in the column. This is not very useful to
        determine the current selection. Therefore, the current selection is
        retrieved instead of using the arguments.

        Args:
            selected: QItemSelection containing the newly selected cells.
            deselected: QItemSelection containing previously selected, and now
            deselected, items.
        """
        selected = self.selection.selection()
        if not selected.isEmpty():
            self.ui.nameLabel.setEnabled(True)
            self.ui.name_edit.setEnabled(True)
            first_selection = selected.first()
            col_idx = first_selection.left()
            self._selected_col_idx = col_idx
            self.ui.name_edit.setText(self.model.columnName(col_idx))
            self.ui.formula_edit.setText(self.model.columnExpression(col_idx))
            if self.model.isCalculatedColumn(col_idx):
                self.ui.formulaLabel.setEnabled(True)
                self.ui.formula_edit.setEnabled(True)
            else:
                self.ui.formulaLabel.setEnabled(False)
                self.ui.formula_edit.setEnabled(False)
            self.update_expression_border(col_idx)
        else:
            self.ui.nameLabel.setEnabled(False)
            self.ui.name_edit.clear()
            self.ui.name_edit.setEnabled(False)
            self.ui.formulaLabel.setEnabled(False)
            self.ui.formula_edit.clear()
            self.ui.formula_edit.setEnabled(False)

    def update_expression_border(self, col_idx: int) -> None:
        """Update border of the calculated column expression widget.

        If the expression is not valid, draw a red border around the widget.

        Args:
            col_idx (int): the column index.
        """
        if self.model.data_model.is_column_valid(self.model.columnLabel(col_idx)):
            self.ui.formula_edit.setStyleSheet("border: 0px")
        else:
            self.ui.formula_edit.setStyleSheet("border: 1px solid red")

    def column_moved(self, logidx, oldidx, newidx):
        """Move column in reaction to UI signal.

        Dragging a column to a new location triggers execution of this method.
        Since the UI only reorders the column visually and does not change the
        underlying data, things can get tricky when trying to determine which
        variables are available to the left of calculated columns and which
        columns include the bouding box of a selection for copy/paste. So, we
        will immediately move back the column in the view and move the
        underlying data instead. That way, visual and logical ordering are
        always in sync.

        Qt conventions are a bit weird and inconsistent, unfortunately. Moving a
        column requires calling the moveColumn() method with sourceIndex and
        destinationChild parameters. DestinationChild is the would-be index in
        the initial table, _before_ the move operation is completed. So, if you
        have the initial state:

            col0, col1, col2, col3

        and you want to end up with the final state:

            col1, col2, col0, col3

        you want the operation:

            col0, col1, col2, col3
              |--------------^

        and you should call `moveColumn(0, 3)` to move col0 from index 0 to be
        inserted at index 3, i.e. you want to place col0 _before_ col3. This +1
        behaviour does not occur when moving a column to the left instead of to
        the right since then you don't have to adjust for the removal of the
        source column.

        The problem is that newidx does _not_ behave that way. The argument
        oldidx works on the initial state and the argument newidx works on the
        final state. So the above move operation `moveColumn(0, 3)` has
        oldidx = 0 and newidx = 2 (check the final state).

        Args:
            logidx (int): the logical column index (index in the dataframe)
            oldidx (int): the old visual index newidx (int): the new visual
            index
        """
        # Raise an exception when column ordering has been messed up
        assert logidx == oldidx

        header = self.ui.data_view.horizontalHeader()
        header.blockSignals(True)
        # move the column back, keep the header in logical order
        header.moveSection(newidx, oldidx)
        header.blockSignals(False)
        # move the underlying data column instead
        if newidx > oldidx:
            # moving to the right
            destidx = newidx + 1
        else:
            destidx = newidx
        self.model.moveColumn(sourceColumn=oldidx, destinationChild=destidx)
        # select the column that was just moved at the new location
        self.ui.data_view.selectColumn(newidx)
        self._selected_col_idx = newidx

    def edit_or_move_down(self):
        """Edit cell or move cursor down a row.

        Start editing a cell. If the cell was already being edited, move the
        cursor down a row, stopping the edit in the process. Trigger a
        recalculation of all calculated columns.
        """
        cur_index = self.ui.data_view.currentIndex()
        if not self.ui.data_view.isPersistentEditorOpen(cur_index):
            # is not yet editing, so start an edit
            self.ui.data_view.edit(cur_index)
        else:
            # is already editing, what index is below?
            new_index = self.get_index_below_selected_cell()
            if new_index == cur_index:
                # already on bottom row, create a new row and take that index
                self.add_row()
                new_index = self.get_index_below_selected_cell()
            # move to it (finishing editing in the process)
            self.ui.data_view.setCurrentIndex(new_index)

    def clear_selected_cells(self):
        """Clear contents of selected cells."""
        self.model.clearData(
            self.page_model.mapSelectionToSource(self.selection.selection())
        )

    def get_index_below_selected_cell(self):
        """Get index directly below the selected cell."""
        return self.ui.data_view.moveCursor(
            QtWidgets.QTableView.MoveDown, QtCore.Qt.NoModifier
        )

    def fill_selection(self, direction):
        from tailor.worksheet_blocks import fill_rectangle

        blocks = self.page_model.mapSelectionToSource(self.selection.selection())
        if len(blocks) != 1:
            self.model.editRejected.emit("请选择一个连续区域进行填充。")
            return
        block = blocks[0]
        top, left, bottom, right = block.top(), block.left(), block.bottom(), block.right()
        if direction == "sequence":
            if block.width() == 1 and block.height() >= 2:
                values = self.model.data_model._data.iloc[top:top+2, left]
                seed_end = top+1 if values.notna().all() else top
                if seed_end < bottom:
                    fill_rectangle(self.model, (top, left, seed_end, left),
                                   (seed_end+1, left, bottom, right), sequential=True)
                return
            if block.height() == 1 and block.width() >= 2:
                values = self.model.data_model._data.iloc[top, left:left+2]
                seed_end = left+1 if values.notna().all() else left
                if seed_end < right:
                    fill_rectangle(self.model, (top, left, top, seed_end),
                                   (top, seed_end+1, bottom, right), sequential=True)
                return
            self.model.editRejected.emit("请选择包含序列起点的单行或单列。")
        elif direction == "down" and bottom > top:
            fill_rectangle(self.model, (top, left, top, right), (top+1, left, bottom, right))
        elif direction == "right" and right > left:
            fill_rectangle(self.model, (top, left, bottom, left), (top, left+1, bottom, right))

    def fill_by_handle(self, selection, target):
        from tailor.worksheet_blocks import fill_destination, fill_rectangle

        source = selection.top(), selection.left(), selection.bottom(), selection.right()
        destination = fill_destination(source, target.row(), target.column())
        if destination and fill_rectangle(self.model, source, destination, detect=True):
            top, left, bottom, right = source
            first_row, first_col, last_row, last_col = destination
            first = self.page_model.index(min(first_row, top), min(first_col, left))
            last = self.page_model.index(max(last_row, bottom), max(last_col, right))
            self.selection.select(QtCore.QItemSelection(first, last), QtCore.QItemSelectionModel.ClearAndSelect)

    def cut_selected_cells(self):
        if self.selection.selection().isEmpty():
            return
        self.copy_selected_cells(cut=True)

    def copy_selected_cells(self, cut=False):
        """Copy selected cells to clipboard."""

        if self.selection.selection().isEmpty():
            return
        if self.clipboard_busy():
            self.main_window.statusBar().showMessage("剪贴板操作尚未结束，请等待完成。")
            return
        selected = self.page_model.mapSelectionToSource(self.selection.selection())
        data = self.model.dataFromSelection(selected)
        from tailor.worksheet_blocks import copied_formulas

        records = copied_formulas(self.model, selected)
        if data.size >= 50000:
            revision = self._edit_revision
            self.start_clipboard_job(
                ClipboardWriter(data, self), "正在准备复制数据…",
                lambda text: self.finish_copy(text, cut, revision, selected, records, data.shape),
            )
            return
        self.finish_copy(self.array_to_text(data), cut, self._edit_revision, selected, records, data.shape)

    def write_cell_clipboard(self, text, records, shape, moved=False):
        self._worksheet_clipboard = None
        if not records:
            self.clipboard.setText(text)
            return
        from uuid import uuid4
        from tailor.worksheet_blocks import FORMULA_MIME

        token = uuid4().hex.encode("ascii")
        self._worksheet_clipboard = (token, records, shape, moved)
        mime = QtCore.QMimeData()
        mime.setText(text)
        mime.setData(FORMULA_MIME, token)
        self.clipboard.setMimeData(mime)

    def finish_copy(self, text, cut, revision, selection, records=(), shape=None):
        moved = False
        if cut:
            if revision == self._edit_revision:
                moved = self.model.clearData(selection)
            else:
                self.main_window.statusBar().showMessage(
                    "已复制；表格已改变，因此未执行剪切清空。"
                )
        self.write_cell_clipboard(text, records, shape, moved)

    def paste_cells(self, *, values_only=False, transpose=False):
        """Paste cells from clipboard."""

        mime = self.clipboard.mimeData()
        if mime is None:
            return
        paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        if paths and not (values_only or transpose):
            from pathlib import Path

            supported = {".csv", ".tsv", ".txt", ".xlsx", ".xls"}
            files = [path for path in paths if Path(path).suffix.lower() in supported]
            if files and hasattr(self.main_window, "queue_csv_paths"):
                self.main_window.queue_csv_paths(files)
                return
        selection = self.selection.selection()
        current = self.ui.data_view.currentIndex()
        row = (
            min((r.top() for r in selection), default=max(0, current.row()))
            + self.page_model.offset
        )
        col = min((r.left() for r in selection), default=max(0, current.column()))
        text = mime.text()
        records = []
        copied_shape = None
        if self._worksheet_clipboard is not None:
            from tailor.worksheet_blocks import FORMULA_MIME

            token, copied, shape, moved = self._worksheet_clipboard
            if bytes(mime.data(FORMULA_MIME)) == token:
                copied_shape = shape[::-1] if transpose else shape
                if not values_only:
                    records = ([(c, r, sr, sc, record) for r, c, sr, sc, record in copied]
                               if transpose else copied)
                    if moved:
                        # Moving keeps the reference addresses. Copying shifts
                        # the relative addresses by the source-to-target offset.
                        records = [(r, c, row+r, col+c, record) for r, c, _, _, record in records]
        formats = tuple(
            self.model.column_metadata(c).get("format", "numeric")
            for c in range(col, self.model.columnCount())
        )
        if self.clipboard_busy():
            self.main_window.statusBar().showMessage("正在解析上一次粘贴，请等待完成。")
            return
        if len(text) >= 100000:
            revision = self._edit_revision
            self.start_clipboard_job(
                ClipboardReader(text, self, formats, transpose=transpose), "正在解析粘贴数据…",
                lambda values: self.finish_paste(row, col, revision, values, records, copied_shape),
            )
            return
        values = self.text_to_array(text, formats, transpose=transpose)
        if values is None and text.strip():
            return
        self.apply_paste(row, col, values, records, copied_shape)

    def start_clipboard_job(self, job, message, callback):
        self._clipboard_job = job
        self._clipboard_callback = callback
        self._paste_cancelled = False
        self._paste_progress = QtWidgets.QProgressDialog(message, "取消", 0, 0, self)
        self._paste_progress.setWindowModality(QtCore.Qt.NonModal)
        self._paste_progress.setMinimumDuration(0)
        self._paste_progress.canceled.connect(lambda: setattr(self, "_paste_cancelled", True))
        job.finished.connect(self.finish_clipboard_job)
        job.start()

    @QtCore.Slot()
    def finish_clipboard_job(self):
        job, callback = self._clipboard_job, self._clipboard_callback
        self._clipboard_job = self._clipboard_callback = None
        self._paste_progress.reset()
        self._paste_progress.deleteLater()
        if not self._paste_cancelled:
            if job.error is not None:
                self.main_window.statusBar().showMessage(f"剪贴板操作失败，原表保留：{job.error}")
            else:
                try:
                    callback(job.result)
                except (ValueError, TypeError, OverflowError, MemoryError) as error:
                    self.main_window.statusBar().showMessage(f"剪贴板操作失败：{error}")
        job.deleteLater()

    def finish_paste(self, row, col, revision, values, records=(), copied_shape=None):
        if self._edit_revision != revision:
            self.main_window.statusBar().showMessage(
                "粘贴解析期间表格已改变，已丢弃过期结果，请重新粘贴。"
            )
            return
        self.apply_paste(row, col, values, records, copied_shape)

    def apply_paste(self, row, col, values, records=(), copied_shape=None):
        if copied_shape is not None and (values is None or values.shape != copied_shape):
            if values is not None and any(a > b for a, b in zip(values.shape, copied_shape)):
                return
            padded = np.full(copied_shape, np.nan, dtype=values.dtype if values is not None else float)
            if values is not None:
                padded[:values.shape[0], :values.shape[1]] = values
            values = padded
        if values is None:
            return
        if not self.model.write_worksheet_block(self.model.createIndex(row, col), values, records, "粘贴单元格"):
            return
        self.page_model.show_row(row)
        first = self.page_model.mapFromSource(self.model.index(row, col))
        last = self.page_model.index(
            min(first.row() + values.shape[0] - 1, self.page_model.rowCount() - 1),
            col + values.shape[1] - 1,
        )
        self.selection.select(
            QtCore.QItemSelection(first, last),
            self.selection.SelectionFlag.ClearAndSelect,
        )

    def array_to_text(self, data: np.ndarray) -> str:
        return "\n".join(row_text(row) for row in data)

    def text_to_array(self, text: str, formats=(), *, transpose=False) -> np.ndarray | None:
        """Convert tab-separated values to an array.

        Args:
            text (str): a multi-line string of tab-separated values.

        Returns:
            np.ndarray: the data as a NumPy array
        """
        try:
            result = parse_matrix(text, formats, transpose=transpose)
        except ValueError as exc:
            self.main_window.ui.statusbar.showMessage(
                f"粘贴失败：{exc}", timeout=MSG_TIMEOUT
            )
            return None
        return (
            np.asarray(
                result, dtype=object if any(k != "numeric" for k in formats) else float
            )
            if result
            else None
        )
