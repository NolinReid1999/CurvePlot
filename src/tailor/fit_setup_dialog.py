"""Pre-fit controls shared by the native single-fit inspector."""

import copy
import math

from PySide6 import QtCore, QtWidgets

from tailor.compact_controls import card, equal_row, toggle_button
from tailor.dialogs import CurveDialog
from tailor.fold_panel import normalize_control_heights
from tailor.graph_controls import combo
from tailor.ui_widgets import InspectorTabs


def read_numbers(fields, message):
    try:
        values = [float(field.text()) for field in fields]
    except ValueError:
        raise ValueError(message) from None
    if not all(map(math.isfinite, values)):
        raise ValueError(message)
    return values


class FitSetupDialog(CurveDialog):
    def __init__(self, plot):
        super().__init__(plot, "拟合设置", caption="拟合", minimum_width=520)
        self.resize(560, 460)
        self.plot = plot
        model = plot.model
        self.options = copy.deepcopy(model.fit_options)
        self.solver = dict(model.fit_solver)
        self.tabs = InspectorTabs(order_scope="")
        self.body.addWidget(self.tabs, 1)
        pages = []

        def page(title):
            widget = QtWidgets.QWidget()
            widget.setProperty("inspectorContent", True)
            self.tabs.addTab(widget, title)
            form = QtWidgets.QFormLayout()
            pages.append((widget, form))
            return form

        def note(text):
            label = QtWidgets.QLabel(text)
            label.setWordWrap(True)
            label.setProperty("muted", True)
            return label

        data = page("数据与权重")
        self.rows_enabled = toggle_button("按原工作表行号筛选")
        self.rows_enabled.setChecked(bool(self.options.get("rows")))
        self.first, self.last = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        maximum = max(1, plot.data_sheet.model.rowCount())
        self.first.setRange(1, maximum)
        self.last.setRange(0, maximum)
        self.last.setSpecialValueText("末行")
        first, last = self.options.get("rows", (1, None))
        self.first.setValue(first)
        self.last.setValue(last or 0)
        self.first.setEnabled(self.rows_enabled.isChecked())
        self.last.setEnabled(self.rows_enabled.isChecked())
        self.rows_enabled.toggled.connect(self.first.setEnabled)
        self.rows_enabled.toggled.connect(self.last.setEnabled)
        data.addRow(self.rows_enabled)
        data.addRow("起始行", self.first)
        data.addRow("结束行", self.last)
        data.addRow(note("行号从 1 开始。启用 X 范围时，两个范围同时生效。"))
        modes = [("沿用 Y 误差关联", "auto"), ("不加权", "none"),
                 ("Y 误差（仪器加权）", "instrumental"), ("直接权重列", "direct")]
        if not (model.fit_preset_key or "").startswith("smoothing_spline_"):
            modes.append(("X/Y 误差（正交距离回归）", "xy"))
        self.weight = combo(modes)
        self.weight.setCurrentIndex(max(0, self.weight.findData(self.options.get("weight", "auto"))))
        from tailor.column_titles import display

        sheet = plot.data_sheet.model
        self.weight_column = combo([("—", None)] + [(display(sheet, key), key) for key in sheet.columnLabels()])
        self.weight_column.setCurrentIndex(max(0, self.weight_column.findData(self.options.get("weight_column"))))
        self.weight.currentIndexChanged.connect(self.update_weight)
        self.update_weight()
        data.addRow("权重方式", self.weight)
        data.addRow("直接权重列", self.weight_column)

        output = page("求解与输出")
        self.limit = QtWidgets.QSpinBox()
        self.limit.setRange(0, 1000000)
        self.limit.setSpecialValueText("自动")
        self.limit.setValue(self.solver.get("max_evaluations", 0))
        self.tolerance = QtWidgets.QLineEdit()
        if self.solver.get("tolerance"):
            self.tolerance.setText(f"{self.solver['tolerance']:.8g}")
        self.tolerance.setPlaceholderText("自动")
        self.points = QtWidgets.QSpinBox()
        self.points.setRange(0, 60000)
        self.points.setSpecialValueText("自动")
        self.points.setValue(self.options.get("output_points", 0))
        self.use_output_range = toggle_button("指定绘制的 X 范围")
        self.use_output_range.setChecked("output_range" in self.options)
        lo, hi = self.options.get("output_range", (0, 1))
        self.output_range = [QtWidgets.QLineEdit(f"{value:.12g}") for value in (lo, hi)]
        for field in self.output_range:
            field.setEnabled(self.use_output_range.isChecked())
            self.use_output_range.toggled.connect(field.setEnabled)
        self.limit.setEnabled(not (model.fit_preset_key or "").startswith("smoothing_spline_"))
        self.tolerance.setEnabled(self.limit.isEnabled())
        output.addRow("求解上限", self.limit)
        output.addRow("求解容差", self.tolerance)
        output.addRow("曲线采样点数", self.points)
        output.addRow(self.use_output_range)
        output.addRow("绘制范围下限", self.output_range[0])
        output.addRow("绘制范围上限", self.output_range[1])
        output.addRow(note("绘制范围与数据拟合范围分别设置。置信带和预测带在原面板中设置。"))

        self.constraints, self.baseline, self.period = None, None, None
        family = plot.preset_controls.manual_family or plot.preset_controls.family(model.fit_preset_key)
        if family == "polynomial":
            specific = page("多项式约束")
            self.constraints = QtWidgets.QTableWidget(0, 3)
            self.constraints.setHorizontalHeaderLabels(("条件", "X", "目标值"))
            self.constraints.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
            self.constraints.verticalHeader().setDefaultSectionSize(34)
            self.constraints.setMinimumHeight(130)
            for condition in self.options.get("polynomial", ()):
                self.add_constraint(*condition)
            add = QtWidgets.QPushButton("添加约束")
            add.clicked.connect(lambda: self.add_constraint())
            remove = QtWidgets.QPushButton("删除所选约束")
            remove.clicked.connect(lambda: self.constraints.removeRow(self.constraints.currentRow()))
            specific.addRow(self.constraints)
            specific.addRow(equal_row(add, remove))
            specific.addRow(note("在参数表中固定常数项，即可固定纵截距。"))
        elif family in {"gaussian", "lorentzian"}:
            specific = page("峰与基线")
            self.baseline = combo([("常数基线", "constant"), ("零基线", "zero"), ("拟合直线基线", "linear")])
            self.baseline.setCurrentIndex(self.baseline.findData(self.options.get("baseline", "constant")))
            self.direction = combo([("自动", "auto"), ("正峰", "positive"), ("负峰", "negative")])
            self.direction.setCurrentIndex(self.direction.findData(self.options.get("peak_direction", "auto")))
            self.shared_width = toggle_button("各峰共享宽度")
            self.shared_width.setChecked(bool(self.options.get("share_peak_width")))
            self.peak_count = QtWidgets.QSpinBox()
            self.peak_count.setRange(0, 128)
            self.peak_count.setSpecialValueText("沿用当前")
            specific.addRow("基线", self.baseline)
            specific.addRow("峰方向", self.direction)
            specific.addRow("自动选峰数量", self.peak_count)
            specific.addRow(self.shared_width)
            specific.addRow(note("可在现有图形中手动选峰。峰位、宽度和面积的初值、固定值及上下界在参数表中设置。"))
        elif model.fit_preset_key in {"sine", "damped_sine"}:
            specific = page("正弦参数")
            frequency = model._parameters["frequency"]
            self.period = QtWidgets.QLineEdit(f"{2*math.pi/frequency.value:.12g}" if frequency.value > 0 else "")
            self.original_period = self.period.text()
            self.fix_frequency = toggle_button("固定周期")
            self.fix_frequency.setChecked(not frequency.vary or frequency.manual)
            specific.addRow("周期（X 单位）", self.period)
            specific.addRow(self.fix_frequency)
            specific.addRow(note("输入周期即按该值拟合，并换算为角频率。清空周期恢复自动。"))

        for widget, form in pages:
            layout = QtWidgets.QVBoxLayout(widget)
            layout.setContentsMargins(0, 8, 0, 0)
            layout.addWidget(card(None, form))
            layout.addStretch()
        self.message = self.add_text("")
        self.message.hide()
        self.tabs.currentChanged.connect(self.message.hide)
        self.cancel_button = self.add_action("取消", self.reject)
        self.accept_button = self.add_action("确定", self.accept, primary=True, default=True)
        normalize_control_heights(self)
        self.change = {}

    def update_weight(self):
        self.weight_column.setEnabled(self.weight.currentData() == "direct")

    def add_constraint(self, kind="point", x=0., target=0.):
        table = self.constraints
        row = table.rowCount()
        table.insertRow(row)
        choice = combo([("通过指定点", "point"), ("指定 X 处斜率", "slope")])
        choice.setCurrentIndex(choice.findData(kind))
        table.setCellWidget(row, 0, choice)
        table.setCellWidget(row, 1, QtWidgets.QLineEdit(f"{x:.12g}"))
        table.setCellWidget(row, 2, QtWidgets.QLineEdit(f"{target:.12g}"))
        table.setCurrentCell(row, 1)

    def accept(self):
        try:
            self.collect()
        except ValueError as error:
            self.message.setText(str(error))
            self.message.show()
            return
        super().accept()

    def collect(self):
        for field in self.findChildren(QtWidgets.QSpinBox):
            if field.isEnabled():
                field.interpretText()
        fit = self.plot.model
        options, solver = copy.deepcopy(self.options), dict(self.solver)
        for key in ("rows", "weight", "weight_column", "output_range", "output_points"):
            options.pop(key, None)
        if self.rows_enabled.isChecked():
            first, last = self.first.value(), self.last.value()
            if last and last < first:
                raise ValueError("结束行必须大于或等于起始行。")
            options["rows"] = [first, last or None]
        mode = self.weight.currentData()
        if mode != "auto":
            options["weight"] = mode
        if mode == "direct":
            key = self.weight_column.currentData()
            if key is None:
                raise ValueError("请选择直接权重列。")
            options["weight_column"] = key
        if mode == "instrumental" and fit.y_err_col is None:
            raise ValueError("请先通过误差棒关联 Y 误差列。")
        if mode == "xy" and (fit.x_err_col is None or fit.y_err_col is None):
            raise ValueError("请先通过误差棒关联 X 和 Y 误差列。")
        if self.use_output_range.isChecked():
            low, high = read_numbers(self.output_range, "请输入有限的绘制范围。")
            if low >= high:
                raise ValueError("绘制范围上限须大于下限。")
            options["output_range"] = [low, high]
        if self.points.value() == 1:
            raise ValueError("绘制曲线至少需要 2 个采样点。")
        if self.points.value():
            options["output_points"] = self.points.value()
        if self.limit.isEnabled():
            solver = {}
            if self.limit.value():
                solver["max_evaluations"] = self.limit.value()
            if self.tolerance.text().strip():
                value, = read_numbers([self.tolerance], "请输入有限的求解容差。")
                if not 0 < value < 1:
                    raise ValueError("求解容差须在 0 和 1 之间。")
                solver["tolerance"] = value
        if self.constraints is not None:
            conditions = []
            for row in range(self.constraints.rowCount()):
                table = self.constraints
                x, value = read_numbers([table.cellWidget(row, 1), table.cellWidget(row, 2)],
                                        "请为多项式约束输入有限的 X 和目标值。")
                conditions.append([table.cellWidget(row, 0).currentData(), x, value])
            options["polynomial"] = conditions
            from tailor.fit_setup import polynomial_constraints

            params = fit._model.make_params(**{
                name: dict(value=p.value, min=p.min, max=p.max, vary=p.vary)
                for name, p in fit._parameters.items()
            })
            polynomial_constraints(params, fit.fit_preset_key, conditions)
        self.change = {"options": options, "solver": solver}
        if self.baseline is not None:
            options.update(baseline=self.baseline.currentData(), peak_direction=self.direction.currentData(),
                           share_peak_width=self.shared_width.isChecked())
            count = self.peak_count.value()
            if count:
                self.change["peak_count"] = count
        if self.period is None:
            return
        period = self.period.text().strip()
        if not period and self.original_period:
            self.change["frequency"] = (self.plot.preset_controls.automatic_parameter_value("frequency"), True)
            self.change["manual_frequency"] = False
        elif period:
            value, = read_numbers([self.period], "请输入正的周期。")
            if value <= 0:
                raise ValueError("周期必须大于零。")
            omega = 2 * math.pi / value
            p = fit._parameters["frequency"]
            if not p.min <= omega <= p.max:
                raise ValueError("周期对应的角频率超出参数表上下界。")
            current = p.value
            self.change["frequency"] = (current if math.isclose(omega, current, rel_tol=1e-11)
                                        else omega, not self.fix_frequency.isChecked())
            if period != self.original_period:
                self.change["manual_frequency"] = True
            elif p.manual:
                self.change["manual_frequency"] = self.fix_frequency.isChecked()
