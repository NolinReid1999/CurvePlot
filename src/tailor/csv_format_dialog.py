"""Shared import options and bounded previews for delimited files and workbooks."""

import collections
import io
import itertools
from pathlib import Path

import pandas as pd
from PySide6 import QtCore, QtGui, QtWidgets

from tailor.column_titles import letters
from tailor.csv_options import convert_import_columns, resolve_delimiter

DELIMITER_CHOICES = {
    "自动识别": None,
    "逗号": ",",
    "分号": ";",
    "制表符": "\t",
    "空格": " ",
}
NUM_FORMAT_CHOICES = {"1,000.0": (".", ","), "1.000,0": (",", ".")}

FormatParameters = collections.namedtuple(
    "FormatParameters",
    "delimiter decimal thousands header skiprows skipfooter encoding",
    defaults=[",", ".", None, 0, 0, 0, "utf-8-sig"],
)

PREVIEW_ROWS = 200


def populated_columns(frame):
    return {index for index, valid in enumerate(frame.notna().any()) if valid}


class PreviewSignals(QtCore.QObject):
    ready = QtCore.Signal(int, object, str)


class WorkbookPreview(QtCore.QRunnable):
    def __init__(self, filename, sheet, parameters, revision, signals):
        super().__init__()
        self.filename = filename
        self.sheet = sheet
        self.parameters = parameters
        self.revision = revision
        self.signals = signals

    def run(self):
        from tailor.excel_import import excel_frame

        try:
            with pd.ExcelFile(self.filename) as book:
                if self.sheet is None:
                    result = book.sheet_names
                else:
                    worksheet = (book.book[self.sheet] if book.engine == "openpyxl"
                                 else book.book.sheet_by_name(self.sheet))
                    width = (worksheet.max_column if book.engine == "openpyxl"
                             else worksheet.ncols)
                    frame = excel_frame(book, self.sheet, self.parameters, preview=True)
                    populated = populated_columns(frame)
                    if len(frame) == PREVIEW_ROWS and (
                        width is None or width > len(frame.columns) or len(populated) < len(frame.columns)
                    ):
                        full = excel_frame(book, self.sheet, self.parameters)
                        populated = populated_columns(full)
                        frame = frame.reindex(columns=full.columns)
                    result = frame, populated
        except Exception as exc:
            self.signals.ready.emit(self.revision, None, str(exc))
        else:
            self.signals.ready.emit(self.revision, result, "")


class DelimitedColumns(QtCore.QRunnable):
    def __init__(self, path, parameters, revision, signals):
        super().__init__()
        self.path, self.parameters = path, parameters
        self.revision, self.signals = revision, signals

    def run(self):
        from tailor.data_model import DataModel

        try:
            frame = DataModel().create_df_from_csv(self.path, self.parameters)
            columns = populated_columns(frame)
        except (OSError, ValueError) as error:
            self.signals.ready.emit(self.revision, None, str(error))
        else:
            self.signals.ready.emit(self.revision, columns, "")


class CSVFormatDialog(QtWidgets.QDialog):
    def __init__(self, filename, parent):
        super().__init__(parent)
        self.filename = Path(filename).expanduser()
        self.excel = self.filename.suffix.lower() in {".xlsx", ".xls"}
        self.setWindowTitle(f"{'Excel' if self.excel else 'CSV'} 导入")
        self.resize(980, 510)
        self.setMinimumSize(760, 440)
        self.revision = 0
        self.preview_valid = False
        self.preview_signals = PreviewSignals()
        self.preview_signals.ready.connect(self.workbook_ready)
        self.column_signals = PreviewSignals()
        self.column_signals.ready.connect(self.delimited_columns_ready)
        self.available_columns = set()
        self.custom_column = None

        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)
        self.preview_table = QtWidgets.QTableView()
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.preview_table.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.preview_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Fixed)
        self.preview_table.horizontalHeader().setMinimumSectionSize(30)
        self.preview_table.verticalHeader().setDefaultSectionSize(28)
        self.preview_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOn)
        self.preview_table.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOn)
        self.preview_table.viewport().installEventFilter(self)
        self.preview_model = QtGui.QStandardItemModel(self.preview_table)
        self.preview_table.setModel(self.preview_model)
        self.raw_preview = QtWidgets.QPlainTextEdit(readOnly=True)
        self.raw_preview.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.preview = QtWidgets.QStackedWidget()
        self.preview.addWidget(self.preview_table)
        self.preview.addWidget(self.raw_preview)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(QtCore.Qt.PlainText)
        self.message.setMinimumHeight(34)
        self.filename_label = QtWidgets.QLabel(self.filename.name)
        self.filename_label.setWordWrap(True)
        self.filename_label.setTextFormat(QtCore.Qt.PlainText)
        self.add_card(root, "数据预览", self.filename_label, self.preview, self.message, stretch=3)

        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.header_mode = QtWidgets.QButtonGroup(self)
        header = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(header)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        for i, label in enumerate(("关闭", "首行", "第 n 行")):
            button = QtWidgets.QPushButton(label)
            button.setCheckable(True)
            button.setMinimumHeight(30)
            self.header_mode.addButton(button, i)
            line.addWidget(button, 1)
        self.header_mode.button(0).setChecked(True)
        self.header_row = self.number_field(2, 1)
        self.header_row.setFixedWidth(32)
        self.header_row.setAlignment(QtCore.Qt.AlignCenter)
        self.header_row.setEnabled(False)
        line.addWidget(self.header_row)
        self.header_mode.idToggled.connect(self.header_changed)
        self.skip_start = self.number_field(0)
        self.skip_end = self.number_field(0)
        column_choices = QtWidgets.QWidget()
        choices = QtWidgets.QHBoxLayout(column_choices)
        choices.setContentsMargins(0, 0, 0, 0)
        choices.setSpacing(4)
        self.append_columns = []
        for index in range(5):
            button = QtWidgets.QToolButton()
            button.setText(letters(index))
            button.setCheckable(True)
            button.setEnabled(False)
            button.setFixedSize(30, 30)
            button.setStyleSheet("QToolButton {padding: 0; min-width: 0;}")
            button.toggled.connect(self.update_import_button)
            choices.addWidget(button)
            self.append_columns.append(button)
        self.custom_columns = QtWidgets.QToolButton()
        self.custom_columns.setText("自定义")
        self.custom_columns.setEnabled(False)
        self.custom_columns.setMinimumHeight(30)
        self.custom_columns.setStyleSheet("QToolButton { padding: 3px 30px 3px 8px; }")
        self.custom_columns.setMinimumWidth(
            self.custom_columns.fontMetrics().horizontalAdvance("自定义") + 40
        )
        self.custom_menu = QtWidgets.QMenu(self.custom_columns)
        self.custom_columns.setMenu(self.custom_menu)
        self.custom_columns.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.custom_menu.aboutToShow.connect(self.populate_custom_columns)
        choices.addWidget(self.custom_columns, 1)
        fields = [("作为列名", header), ("追加到项目", column_choices),
                  ("跳过开头行数", self.skip_start),
                  ("跳过末尾行数", self.skip_end)]
        if self.excel:
            self.sheets = QtWidgets.QListWidget()
            self.sheets.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
            self.sheets.setMaximumHeight(92)
            self.sheets.setStyleSheet(
                "QListWidget::item {padding: 4px 6px;}"
                "QListWidget::item:selected {background: palette(highlight); color: palette(text);}"
            )
            self.sheets.currentItemChanged.connect(self.schedule_preview)
            self.sheets.itemSelectionChanged.connect(self.update_import_button)
            fields.append(("工作表", self.sheets))
        else:
            self.encoding_box = QtWidgets.QComboBox()
            for label, encoding in (("UTF-8 / BOM", "utf-8-sig"),
                                    ("中文 GB18030", "gb18030"), ("Latin-1", "latin-1")):
                self.encoding_box.addItem(label, encoding)
            self.delimiter_box = QtWidgets.QComboBox()
            self.delimiter_box.addItems(DELIMITER_CHOICES)
            self.num_format_box = QtWidgets.QComboBox()
            self.num_format_box.addItems(NUM_FORMAT_CHOICES)
            self.preview_choice = QtWidgets.QComboBox()
            self.preview_choice.addItems(("解析后的数据", "原始内容"))
            fields.extend((("文件编码", self.encoding_box), ("分隔符", self.delimiter_box),
                           ("数字格式", self.num_format_box), ("预览方式", self.preview_choice)))
        label_width = max(self.fontMetrics().horizontalAdvance(label) for label, _ in fields) + 4
        for label, widget in fields:
            caption = QtWidgets.QLabel(label)
            caption.setFixedWidth(label_width)
            form.addRow(caption, widget)
            if isinstance(widget, QtWidgets.QComboBox):
                widget.setMinimumHeight(30)
                widget.currentIndexChanged.connect(self.schedule_preview)

        buttons = QtWidgets.QDialogButtonBox()
        self.import_button = buttons.addButton("导入", QtWidgets.QDialogButtonBox.AcceptRole)
        self.import_button.setProperty("intent", "primary")
        buttons.addButton("取消", QtWidgets.QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.add_card(root, "导入设置", form, buttons, stretch=2)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.show_preview)
        for field in (self.header_row, self.skip_start, self.skip_end):
            field.textChanged.connect(self.schedule_preview)
        if self.excel:
            self.message.setText("正在读取工作表…")
            self.preview_valid = False
            self.update_import_button()
            self.launch_workbook(None)
        else:
            self.show_preview()

    def add_card(self, parent, heading, *children, stretch):
        frame = QtWidgets.QFrame()
        frame.setStyleSheet("QFrame#importCard {background: palette(base); border: 1px solid palette(mid); border-radius: 8px;}")
        frame.setObjectName("importCard")
        layout = QtWidgets.QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        label = QtWidgets.QLabel(heading)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        layout.addWidget(label)
        for child in children:
            if isinstance(child, QtWidgets.QLayout):
                layout.addLayout(child)
                layout.addStretch()
            else:
                layout.addWidget(child, int(child is self.preview))
        parent.addWidget(frame, stretch)

    @staticmethod
    def number_field(value, minimum=0):
        field = QtWidgets.QLineEdit(str(value))
        field.setValidator(QtGui.QIntValidator(minimum, 99999999, field))
        field.setMinimumHeight(30)
        return field

    def header_changed(self, mode, checked):
        if checked:
            self.header_row.setEnabled(mode == 2)
            self.schedule_preview()

    def schedule_preview(self, *_):
        self.revision += 1
        self.preview_valid = False
        self.update_import_button()
        self.timer.start()

    def eventFilter(self, watched, event):
        if watched is self.preview_table.viewport() and event.type() == QtCore.QEvent.Resize:
            QtCore.QTimer.singleShot(0, self, self.fit_preview_columns)
        return super().eventFilter(watched, event)

    def fit_preview_columns(self):
        table = self.preview_table
        width = max(30, table.viewport().width() // 3)
        table.horizontalHeader().setDefaultSectionSize(width)
        for column in range(self.preview_model.columnCount()):
            table.setColumnWidth(column, width)

    def show_frame(self, frame, *, header, start):
        self.preview.setCurrentWidget(self.preview_table)
        self.preview_model.clear()
        self.preview_model.setHorizontalHeaderLabels([
            str(column) if header else letters(i) for i, column in enumerate(frame.columns)
        ])
        for i, values in enumerate(frame.itertuples(index=False, name=None), start):
            self.preview_model.appendRow([
                QtGui.QStandardItem("" if pd.isna(value) else str(value)) for value in values
            ])
            self.preview_model.setVerticalHeaderItem(self.preview_model.rowCount() - 1, QtGui.QStandardItem(str(i)))
        self.fit_preview_columns()
        self.preview_table.scrollToTop()

    def row_parameters(self):
        fields = [self.skip_start, self.skip_end]
        mode = self.header_mode.checkedId()
        if mode == 2:
            fields.append(self.header_row)
        if any(not field.hasAcceptableInput() for field in fields):
            raise ValueError("请输入有效的行号和跳过行数。")
        start, end = int(self.skip_start.text()), int(self.skip_end.text())
        header = None if mode == 0 else 0 if mode == 1 else int(self.header_row.text()) - 1 - start
        if header is not None and header < 0:
            raise ValueError("作为列名的行已被跳过。")
        return header, start, end

    def get_format_parameters(self):
        header, start, end = self.row_parameters()
        delimiter = DELIMITER_CHOICES[self.delimiter_box.currentText()]
        decimal, thousands = NUM_FORMAT_CHOICES[self.num_format_box.currentText()]
        return FormatParameters(delimiter, decimal, thousands, header, start, end,
                                self.encoding_box.currentData())

    def excel_parameters(self, sheet):
        header, start, end = self.row_parameters()
        return dict(excel_sheet=sheet, header=header, skiprows=start, skipfooter=end)

    def launch_workbook(self, sheet):
        parameters = self.excel_parameters(sheet) if sheet is not None else None
        QtCore.QThreadPool.globalInstance().start(
            WorkbookPreview(self.filename, sheet, parameters, -1 if sheet is None else self.revision, self.preview_signals)
        )

    def workbook_ready(self, revision, result, error):
        if revision != -1 and revision != self.revision:
            return
        if error:
            self.show_error(error)
            return
        if isinstance(result, list):
            with QtCore.QSignalBlocker(self.sheets):
                self.sheets.addItems(result)
                if result:
                    self.sheets.setCurrentRow(0)
            self.show_preview()
        else:
            frame, populated = result
            header, start, _ = self.row_parameters()
            self.show_frame(frame, header=header is not None, start=start + 1 + (0 if header is None else header + 1))
            self.set_available_columns(populated)
            self.message.setText("预览前 200 行，可滚动查看其他列。")
            self.preview_valid = True
            self.update_import_button()

    def show_error(self, error):
        self.preview_model.clear()
        self.set_available_columns(set())
        if self.preview.currentWidget() is not self.raw_preview:
            self.raw_preview.clear()
        self.message.setText(f"预览失败 · {error}")
        self.preview_valid = False
        self.update_import_button()

    def update_import_button(self):
        self.import_button.setEnabled(self.preview_valid and (not self.excel or bool(self.sheets.selectedItems())))
        self.import_button.setText("追加所选列" if self.selected_append_columns() else "导入")

    def selected_append_columns(self):
        columns = [index for index, button in enumerate(self.append_columns) if button.isChecked()]
        if self.custom_column is not None:
            columns.append(self.custom_column)
        return tuple(columns)

    def set_available_columns(self, populated):
        self.available_columns = populated
        for index, button in enumerate(self.append_columns):
            button.setEnabled(index in populated)
            if index not in populated:
                with QtCore.QSignalBlocker(button):
                    button.setChecked(False)
        self.custom_columns.setEnabled(any(index >= len(self.append_columns) for index in populated))
        if self.custom_column not in populated:
            self.select_custom_column(None)

    def populate_custom_columns(self):
        self.custom_menu.clear()
        clear = self.custom_menu.addAction("不选")
        clear.triggered.connect(lambda: self.select_custom_column(None))
        for index in range(len(self.append_columns), self.preview_model.columnCount()):
            title = self.preview_model.horizontalHeaderItem(index)
            name = "" if title is None or title.text() == letters(index) else f" · {title.text()}"
            action = self.custom_menu.addAction(letters(index) + name)
            action.setEnabled(index in self.available_columns)
            action.setCheckable(True)
            action.setChecked(index == self.custom_column)
            action.triggered.connect(lambda checked=False, column=index: self.select_custom_column(column))

    def select_custom_column(self, column):
        self.custom_column = column
        self.custom_columns.setText("自定义" if column is None else letters(column))
        self.update_import_button()

    def delimited_columns_ready(self, revision, columns, error):
        if revision != self.revision:
            return
        if error:
            self.show_error(error)
            return
        self.set_available_columns(columns)
        self.preview_valid = True
        self.update_import_button()

    def show_preview(self):
        try:
            header, start, _ = self.row_parameters()
            if self.excel:
                item = self.sheets.currentItem()
                if item is not None:
                    self.message.setText("正在读取预览…")
                    self.launch_workbook(item.text())
                else:
                    self.message.setText("当前文件没有可预览的工作表。")
                return
            format = self.get_format_parameters()
            raw = bool(self.preview_choice.currentIndex())
            if raw:
                with self.filename.open(encoding=format.encoding) as stream:
                    self.raw_preview.setPlainText("".join(itertools.islice(stream, PREVIEW_ROWS)))
                self.preview.setCurrentWidget(self.raw_preview)
            frame = csv_preview(self.filename, format)
            self.show_frame(frame, header=header is not None, start=start + 1 + (0 if header is None else header + 1))
            if raw:
                self.preview.setCurrentWidget(self.raw_preview)
            numeric = convert_import_columns(frame)
            invalid = int((numeric.isna() & frame.notna()).sum().sum())
            self.message.setText(f"预览前 200 行 · {invalid} 个无效数值会留空，纯文字列会保留。")
        except (OSError, ValueError) as exc:
            self.show_error(str(exc))
        else:
            populated = populated_columns(numeric)
            if len(frame) == PREVIEW_ROWS and len(populated) < len(frame.columns):
                self.preview_valid = False
                self.update_import_button()
                QtCore.QThreadPool.globalInstance().start(
                    DelimitedColumns(self.filename, format, self.revision, self.column_signals)
                )
                return
            self.set_available_columns(populated)
            self.preview_valid = True
            self.update_import_button()


def csv_preview(path, format):
    source = path
    if format.skipfooter:
        limit = PREVIEW_ROWS + format.skiprows + (format.header or 0) + 2
        with path.open(encoding=format.encoding) as stream:
            lines = list(itertools.islice(stream, limit))
            remaining = sum(1 for _ in itertools.islice(stream, format.skipfooter))
        trimmed = max(0, format.skipfooter - remaining)
        if trimmed:
            source = io.StringIO("".join(lines[:max(0, len(lines) - trimmed)]))
    return pd.read_csv(
        source, delimiter=resolve_delimiter(path, format), decimal=format.decimal,
        thousands=format.thousands, header=format.header, skiprows=format.skiprows,
        nrows=PREVIEW_ROWS, encoding=format.encoding, engine="c", skipinitialspace=True,
    )
