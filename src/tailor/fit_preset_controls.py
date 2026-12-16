"""Thin preset and result controls around Tailor's existing fitting workflow."""

from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets

from tailor.fit_presets import get_preset, guess_parameters, list_presets
from tailor.parameter_history import configuration_edit


class FitPresetControls(QtCore.QObject):
    @property
    def manual_family(self):
        return self.plot.presentation.extra_settings.get('fit_manual_family')

    @manual_family.setter
    def manual_family(self,value):
        extra=self.plot.presentation.extra_settings
        if value is None:extra.pop('fit_manual_family',None)
        else:extra['fit_manual_family']=value

    def __init__(self, plot):
        super().__init__(plot)
        self.plot = plot
        self._custom_selected=False
        self.seed_values = {}
        self.seed_context = None
        from tailor.live_fit import LiveFit
        self.live_fit=LiveFit(self)
        group = QtWidgets.QGroupBox("常见拟合模型", plot)
        self.group = group
        self.export_buttons = []
        form = QtWidgets.QVBoxLayout(group)
        self.selector = QtWidgets.QComboBox(group)
        from tailor.choice_state import MODEL_EMPTY
        self.selector.addItem('—',MODEL_EMPTY)
        self.selector.addItem("自定义公式", None)
        for preset in list_presets():
            if preset.key == 'quadratic':
                self.selector.addItem('多项式', 'polynomial')
            if (preset.key == 'quadratic' or preset.key.startswith(('polynomial_', 'double_', 'smoothing_spline_'))):
                continue
            if preset.key in {'gaussian', 'lorentzian'}:
                self.selector.addItem('高斯 Gaussian' if preset.key == 'gaussian' else '洛伦兹 Lorentzian', preset.key)
                continue
            self.selector.addItem(preset.title, preset.key)
        self.selector.addItem('平滑样条', 'smoothing_spline')
        self.variant = QtWidgets.QComboBox(group)
        self.variant_label = QtWidgets.QLabel(group)
        from tailor.graph_controls import row
        self.variant_row = row(self.variant_label, self.variant)
        self.variant_row.setProperty('alignedParameterColumns',True)
        from tailor.fit_parameter_layout import label_width,SPACING
        self.variant_label.setFixedWidth(label_width(self.variant_label))
        self.variant_row.layout().setContentsMargins(0,0,0,0)
        self.variant_row.layout().setSpacing(SPACING)
        self.variant_row.layout().setProperty('compactSpacing',SPACING)
        self.variant.setMinimumWidth(0)
        self.variant.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
        self.variant_row.hide()
        self.variant.currentIndexChanged.connect(self.select_variant)
        from tailor.manual_peaks import ManualPeaks

        self.manual_peaks = ManualPeaks(self)
        from tailor.compact_controls import toggle_button
        from tailor.fold_panel import stack

        self.linear_enabled = toggle_button("强制过点")
        self.linear_enabled.setToolTip("输入原始数据的 X、Y 坐标，可与任一截距组合。")
        self.linear_coords = [QtWidgets.QLineEdit("0"), QtWidgets.QLineEdit("0")]
        self.linear_slope = toggle_button("固定斜率")
        self.slope_field = QtWidgets.QLineEdit("0")
        self.linear_slope.clicked.connect(lambda checked: self.commit_linear("slope", checked))
        self.slope_field.editingFinished.connect(lambda: self.commit_linear("slope", self.linear_slope.isChecked()))
        self.linear_buttons = {axis: toggle_button(title) for axis, title in
                               (("x", "固定横轴截距"), ("y", "固定纵轴截距"))}
        self.linear_fields = {axis: QtWidgets.QLineEdit("0") for axis in self.linear_buttons}
        for field in (*self.linear_coords, *self.linear_fields.values(), self.slope_field):
            field.setMinimumWidth(0)
            field.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            field.setPlaceholderText("0")
        for field in self.linear_coords:
            field.editingFinished.connect(lambda: self.commit_linear("point", self.linear_enabled.isChecked()))
        self.linear_enabled.clicked.connect(lambda checked: self.commit_linear("point", checked))
        for axis, button in self.linear_buttons.items():
            button.clicked.connect(lambda checked, key=axis: self.commit_linear(key, checked))
            self.linear_fields[axis].editingFinished.connect(
                lambda key=axis: self.commit_linear(key, self.linear_buttons[key].isChecked()))
        self.linear_row = stack(
            row(self.linear_slope, self.slope_field),
            row(self.linear_enabled, "X", self.linear_coords[0], "Y", self.linear_coords[1]),
            *(row(self.linear_buttons[axis], self.linear_fields[axis]) for axis in self.linear_buttons),
        )
        from tailor.popup_controls import HelpPopup

        self.help_popup = HelpPopup(group)
        help_button = QtWidgets.QToolButton(group)
        self.help_button = help_button
        help_button.setText("?")
        help_button.setFixedSize(28, 28)
        help_button.setToolTip("模型说明")
        help_button.clicked.connect(lambda: self.help_popup.open_at(help_button))
        selector_row = QtWidgets.QHBoxLayout()
        selector_row.addWidget(self.selector, 1)
        selector_row.addWidget(help_button)
        form.addLayout(selector_row)
        self.guess_button = QtWidgets.QPushButton("重新估计初值", group)
        from tailor.fit_initial import InitialEstimate
        self.initial = InitialEstimate(self)
        self.guess_button.clicked.connect(
            lambda: self.estimate_initial(reset_bounds=False, interactive=True)
        )
        self.solver_button = QtWidgets.QPushButton("拟合设置…", group)
        self.solver_button.clicked.connect(self.edit_solver)
        form.addWidget(row(self.guess_button, self.solver_button))
        self.description = self.help_popup.label
        row = QtWidgets.QHBoxLayout()
        for text, callback in (
            ("打开结果页", self.open_result),
            ("另存为新拟合", self.new_result),
        ):
            button = QtWidgets.QPushButton(text, group)
            button.clicked.connect(callback)
            row.addWidget(button)
        form.addLayout(row)
        self.selector.currentIndexChanged.connect(self.select_current)
        plot.ui.model_func.textChanged.connect(self.sync_execute)
        plot.ui.verticalLayout_2.insertWidget(0, group)
        actions = QtWidgets.QHBoxLayout()
        for label, callback in (
            ("复制结果", self.copy_result),
            ("参数 CSV", self.export_parameters),
            ("残差 CSV", self.export_residuals),
        ):
            button = QtWidgets.QPushButton(label, plot)
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.export_buttons.append(button)
        plot.ui.verticalLayout_2.addLayout(actions)
        self.clear_button = QtWidgets.QPushButton("撤销拟合", plot)
        self.clear_button.setProperty("intent", "destructive")
        self.clear_button.setToolTip(
            "清除当前图的全部拟合记录、结果页、拟合曲线和专属输出列；保留原始数据和模型设置。"
        )
        self.clear_button.clicked.connect(self.clear_fit)
        self.clear_button.hide()
        self.sync_model()

    def clear_fit(self):
        from tailor.fit_results import clear_fits

        clear_fits(self.plot)

    def open_result(self):
        from tailor.fit_results import show_result

        show_result(self.plot)

    def new_result(self):
        if self.plot.main_window.data_operation_busy():
            return
        self.plot.active_fit_id = None
        self.plot.perform_fit()

    def commit_linear(self, kind, enabled):
        from tailor.plot_model import linear_constraints

        model = self.plot.model
        if model.fit_preset_key != "linear":
            return
        before = (model.linear_point, model.linear_intercept, model.linear_slope)
        point, crossing, slope = before
        try:
            if kind == "point":
                point = tuple(float(field.text()) for field in self.linear_coords) if enabled else None
                values = point
            elif kind == "slope":
                slope = float(self.slope_field.text()) if enabled else None
                values = (slope,) if slope is not None else None
            else:
                crossing = (kind, float(self.linear_fields[kind].text())) if enabled else (
                    None if crossing and crossing[0] == kind else crossing)
                values = (crossing[1],) if crossing else None
            if values and not np.isfinite(values).all():
                raise ValueError("请输入有限的坐标或截距。")
            linear_constraints(point, crossing, slope)
        except ValueError as error:
            self.plot.main_window.statusBar().showMessage(str(error), 8000)
            self.sync_linear()
            return
        after = (point, crossing, slope)
        if before == after:
            return

        def apply(plot, state):
            point, crossing, slope = state
            plot.model.linear_slope = slope
            plot.presentation.extra_settings["linear_slope"] = slope
            plot.model.linear_point = point
            plot.model.linear_intercept = crossing
            plot.presentation.extra_settings["linear_point"] = point
            plot.presentation.extra_settings["linear_intercept"] = crossing
            plot.preset_controls.sync_linear()
            plot.update_model_curves()
            plot.main_window.mark_project_dirty()

        apply(self.plot, after)
        from tailor.text_style_controls import record_view_edit
        record_view_edit(self.plot, "设置线性拟合约束", before, after, apply)

    def sync_linear(self):
        model = self.plot.model
        self.linear_row.setVisible(model.fit_preset_key == "linear")
        slope = model.linear_slope
        with QtCore.QSignalBlocker(self.linear_slope):
            self.linear_slope.setChecked(slope is not None)
        estimate = model._parameters.get("slope")
        self.slope_field.setText(f"{slope if slope is not None else estimate.value if estimate else 0:.12g}")
        anchor, crossing = model.linear_point, model.linear_intercept
        with QtCore.QSignalBlocker(self.linear_enabled):
            self.linear_enabled.setChecked(anchor is not None)
        for field, value in zip(self.linear_coords, anchor or (0, 0)):
            field.setText(f"{value:.12g}")
        for axis, button in self.linear_buttons.items():
            checked = bool(crossing and crossing[0] == axis)
            with QtCore.QSignalBlocker(button):
                button.setChecked(checked)
            self.linear_fields[axis].setText(f"{crossing[1] if checked else 0:.12g}")
        self.apply_linear_editor()

    def apply_linear_editor(self):
        row = self.plot._params.get("intercept")
        if row is None:
            return
        model = self.plot.model
        constrained = model.fit_preset_key == "linear" and (
            model.linear_point is not None or model.linear_intercept is not None)
        slope_row = self.plot._params.get("slope")
        if slope_row is not None:
            for name in ("value", "is_fixed"):
                widget = slope_row.findChild(QtWidgets.QWidget, name)
                if widget is not None:
                    widget.setEnabled(model.linear_slope is None)
            slope_row._sync_fixed_indicator()
        for name in ("value", "min", "max", "is_fixed"):
            widget = row.findChild(QtWidgets.QWidget, name)
            if widget:
                widget.setEnabled(not constrained)
        row._sync_fixed_indicator()
        field = row.findChild(QtWidgets.QWidget, "value")
        if field:
            field.setToolTip("由当前线性约束确定，关闭约束后可编辑。" if constrained else "")

    def edit_solver(self):
        from tailor.cst_names import rename_variables

        from copy import deepcopy
        from tailor.fit_setup import peak_expression
        from tailor.fit_setup_dialog import FitSetupDialog
        from tailor.text_style_controls import record_view_edit

        if not self.plot.commit_parameter_edits():
            return
        dialog = FitSetupDialog(self.plot)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        plot, model = self.plot, self.plot.model
        change = dialog.change
        self.initial.clear()

        def capture():
            return (deepcopy(model.fit_options), dict(model.fit_solver), model.fit_preset_key,
                    model._model_expression, deepcopy(model._parameters), self.manual_family)

        def apply(target, state):
            options, solver, key, expression, parameters, manual = state
            editor = target.preset_controls
            editor.live_fit.clear()
            editor.manual_family = manual
            fit = target.model
            fit.fit_options, fit.fit_solver, fit.fit_preset_key = deepcopy(options), dict(solver), key
            fit.update_model_expression(expression, use_column_ids=True)
            fit._parameters = deepcopy(parameters)
            target.presentation.extra_settings.update(fit_options=deepcopy(options), fit_solver=dict(solver))
            target.update_model_widget()
            target.update_params_ui_values_from_model()
            editor.sync_model()
            target.update_model_curves()

        before = capture()
        baseline_changed = (model.fit_options.get("baseline", "constant")
                            != change["options"].get("baseline", "constant"))
        model.fit_options = change["options"]
        model.fit_solver = change["solver"]
        try:
            if "peak_count" in change:
                family = self.manual_family or self.family(model.fit_preset_key)
                count = change["peak_count"]
                key = family if count == 1 else "double_" + family if count == 2 else f"multi_{family}_{count}"
                self.manual_family = None
                self.manual_peaks.reset()
                model.fit_preset_key = key
                expression = peak_expression(get_preset(key), model.fit_options)
                model.update_model_expression(rename_variables(expression, {"x": model.x_col}), use_column_ids=True)
                x, y, _, _ = model.get_data_in_fit_domain()
                for name, (value, low, high) in guess_parameters(key, x, y).items():
                    param = model._parameters[name]
                    param.value, param.min, param.max, param.vary = value, low, high, True
            elif baseline_changed and model.fit_preset_key and get_preset(model.fit_preset_key).peak:
                expression = peak_expression(get_preset(model.fit_preset_key), model.fit_options)
                model.update_model_expression(rename_variables(expression, {"x": model.x_col}), use_column_ids=True)
            if baseline_changed and "baseline_slope" in model._parameters:
                model._parameters["baseline_slope"].value = 0.
            if "frequency" in change:
                freq = model._parameters["frequency"]
                freq.value, freq.vary = change["frequency"]
                freq.manual = change.get("manual_frequency", freq.manual)
            if model.is_model_valid():
                model.fit_parameters()
        except (ValueError, TypeError, np.linalg.LinAlgError) as error:
            apply(plot, before)
            plot.main_window.statusBar().showMessage(str(error), 8000)
            return
        after = capture()
        if before != after:
            apply(plot, after)
            record_view_edit(plot, "修改拟合设置", before, after, apply)

    def sync_model(self):
        key = self.plot.model.fit_preset_key
        from tailor.choice_state import MODEL_EMPTY
        selected=MODEL_EMPTY if key is None and not self.plot.model._model_expression.strip() and not self._custom_selected else key
        family = self.manual_family or self.family(key)
        index = self.selector.findData(family if family else selected)
        blocked = self.selector.blockSignals(True)
        self.selector.setCurrentIndex(max(0, index))
        self.selector.blockSignals(blocked)
        self.plot.ui.model_func.setReadOnly(key is not None or self.manual_family is not None)
        self.guess_button.setEnabled(key is not None or bool(
            self._custom_selected and self.plot.model.is_model_valid()
        ))
        self.solver_button.setEnabled(self.can_execute() or family is not None)
        self.sync_variant(key, family)
        self.sync_linear()
        detail = (
            f"自定义公式使用当前X列变量 {self.plot.model.get_x_col_name()}，"
            f"例如 a*{self.plot.model.get_x_col_name()}+b；其余符号作为待拟合参数。"
            "下方可设置初值、上下界和固定参数；参数单位需根据公式自行判断。"
        )
        if key is not None:
            preset = get_preset(key)
            detail = (
                "x 表示源 X 列。自动初值用于开始求解，手输参数按输入值执行。"
            )
            if preset.peak:
                width = "标准差" if "gaussian" in key else "半高半宽"
                detail += f" amplitude 为峰面积，sigma 为{width}；拟合后显示 FWHM。"
        if key in {"sine", "damped_sine"}:
            detail += " frequency 为角频率（rad/X单位），shift 为相位（rad）；结果页同时给出普通频率和周期。"
        if key == "sine":
            detail += " A 是振幅，理论峰峰值为 2|A|。"
        if key == "damped_sine":
            detail += " A₀ 是参考原点的包络振幅；局部峰峰值随区间改变。 origin 为时间原点，默认固定在拟合区间起点。"
        if family == 'smoothing_spline':
            detail = ('平滑样条按原始数据拟合光滑线，不改变源数据。三次使用 Cubic Smoothing Spline，'
                      'smooth 是归一化后的 λ；二/四/五次使用 B 样条，smooth 是每点允许的归一化平方残差。'
                      '0 表示插值，增大可增强平滑。偶数次不推荐极小的平滑值。'
                      '预览最多使用1000个采样点；正式执行使用所选范围的全部有效点。X 必须互异；不提供参数置信带。')
        if self.manual_family:detail='多峰模式由图中手动点选的峰顶决定数量。点击结束选峰保留当前选择；执行拟合后才保存结果。'
        self.description.setText(detail)
        self.manual_peaks.sync()
        self.sync_execute()

    def sync_execute(self,*args):
        if getattr(self.plot,'_fit_job',None) is None:
            self.plot.ui.fit_button.setEnabled(self.can_execute())
        if hasattr(self, "solver_button"):
            self.solver_button.setEnabled(self.can_execute() or self.manual_family is not None)

    def can_execute(self):
        return self.plot.model.is_model_valid() or bool(self.manual_family and self.manual_peaks.centers)

    def select_current(self, *args):
        key = self.selector.currentData()
        self.choose({'polynomial': 'quadratic', 'smoothing_spline': 'smoothing_spline_3'}.get(key, key),
                    interactive=True, preview=key in {'polynomial', 'gaussian', 'lorentzian'})

    @staticmethod
    def family(key):
        if key == 'quadratic' or (key or '').startswith('polynomial_'):return 'polynomial'
        for family in ('gaussian', 'lorentzian'):
            if key == family or key == 'double_'+family or (key or '').startswith('multi_'+family+'_'):return family
        if (key or '').startswith('smoothing_spline_'):return 'smoothing_spline'
        return None

    def sync_variant(self, key, family):
        with QtCore.QSignalBlocker(self.variant):
            self.variant.clear()
            if family == 'polynomial':
                self.variant_label.setText('次数选择')
                for degree, label in enumerate("二三四五六七八九", 2):
                    title = f"{label}次"
                    self.variant.addItem(title, 'quadratic' if degree == 2 else f'polynomial_{degree}')
            elif family in ('gaussian', 'lorentzian'):
                self.variant_label.setText('峰型选择')
                self.variant.addItem('单峰',family)
                self.variant.addItem('双峰','double_'+family)
                self.variant.addItem('多峰','manual:'+family)
                if self.manual_family or (key or '').startswith('multi_'):key='manual:'+family
            elif family == 'smoothing_spline':
                self.variant_label.setText('样条次数')
                for n,title in ((2,'二次'),(3,'三次 Cubic'),(4,'四次'),(5,'五次')):
                    self.variant.addItem(title, f'smoothing_spline_{n}')
            self.variant.setCurrentIndex(max(0,self.variant.findData(key)))
        self.variant_row.setVisible(family is not None)

    def select_variant(self, *args):
        key = self.variant.currentData()
        if key:
            self.choose(key, interactive=True, preview=not key.startswith(('manual:', 'smoothing_spline_')))
            if key.startswith('manual:'):self.manual_peaks.button.setChecked(True)

    @configuration_edit
    def choose(self, key, *, interactive=False, preview=False):
        from tailor.cst_names import rename_variables

        model = self.plot.model
        self.initial.clear()
        self.live_fit.clear()
        self.seed_values.clear()
        self.manual_family=None
        from tailor.choice_state import MODEL_EMPTY
        if (key or '').startswith('manual:'):
            self.manual_family=key.split(':',1)[1]
            self._custom_selected=False
            model.fit_preset_key=None;model.update_model_expression('')
            self.sync_model();self.plot.update_model_widget();self.plot.update_model_curves()
            self.plot.main_window.mark_project_dirty()
            return
        if key==MODEL_EMPTY:
            self._custom_selected=False
            model.fit_preset_key=None
            model.update_model_expression('')
            self.manual_peaks.arm(False)
            self.sync_model()
            self.plot.update_model_widget();self.plot.update_model_curves()
            self.plot.main_window.mark_project_dirty()
            return
        if key is None:
            self._custom_selected=True
            model.fit_preset_key = None
            model.update_model_expression('')
            self.manual_peaks.arm(False)
            self.sync_model()
            self.plot.update_model_widget()
            self.plot.update_model_curves()
            self.plot.main_window.mark_project_dirty()
            return
        preset = get_preset(key)
        self._custom_selected=False
        model.fit_preset_key = key
        from tailor.fit_setup import peak_expression
        expression = peak_expression(preset, model.fit_options) if preset.peak else preset.expression
        canonical = rename_variables(expression, {"x": model.x_col})
        model.update_model_expression(canonical, use_column_ids=True)
        if key.startswith('smoothing_spline_'):
            parameter=model._parameters['smooth']
            parameter.value,parameter.min,parameter.max,parameter.vary=0.01,0.,1e6,False
        self.sync_model()
        self.plot.update_model_widget()
        self.plot.main_window.mark_project_dirty()
        if key.startswith('smoothing_spline_'):
            self.plot.ui.show_initial_fit.setChecked(True)
            self.plot.update_params_ui_values_from_model()
            self.plot.update_model_curves()
        else:
            self.estimate_initial(reset_bounds=True, interactive=interactive, preview=preview)

    def prepare_manual_model(self):
        from tailor.cst_names import rename_variables

        """Called only by the explicit Fit command after all picks are made."""
        from tailor.fit_presets import peak_seeds
        family=self.manual_family
        centers=self.manual_peaks.centers
        if not family or not centers:return
        x,y,_,_=self.plot.model.get_data_in_fit_domain()
        count=len(centers)
        key=family if count==1 else f'multi_{family}_{count}'
        seeds=peak_seeds(key,x,y,sorted(centers))
        model=self.plot.model
        model.fit_preset_key=key
        from tailor.fit_setup import peak_expression
        expression = peak_expression(get_preset(key), model.fit_options)
        model.update_model_expression(rename_variables(expression, {'x': model.x_col}), use_column_ids=True)
        for name,(value,low,high) in seeds.items():
            if name in model._parameters:
                parameter=model._parameters[name]
                parameter.value,parameter.min,parameter.max,parameter.vary=value,low,high,True
        model.best_fit=None
        self.sync_model();self.plot.update_model_widget();self.plot.update_params_ui_values_from_model()
        with QtCore.QSignalBlocker(self.manual_peaks.button):self.manual_peaks.button.setChecked(False)
        self.manual_peaks.button.setText('手动选峰')

    def estimate_initial(self, reset_bounds=False, *, interactive=False, preview=False):
        model = self.plot.model
        key = model.fit_preset_key
        if key is None:
            if self._custom_selected and model.is_model_valid():
                self.apply_initial({name: (1., parameter.min, parameter.max)
                                    for name, parameter in model._parameters.items()}, reset_bounds)
            return
        from tailor.fit_initial import LARGE_FIT_ROWS

        self.live_fit.clear()
        if interactive and self.plot.data_sheet.model.rowCount() >= LARGE_FIT_ROWS:
            self.plot.update_params_ui_values_from_model()
            self.refresh_seed_view()
            self.initial.queue(reset_bounds, preview=preview)
            return
        try:
            x, y, _, _ = model.get_data_in_fit_domain()
            self.apply_initial(guess_parameters(key, x, y), reset_bounds)
            if preview:
                self.live_fit.request()
        except (ValueError, TypeError, KeyError, FloatingPointError, np.linalg.LinAlgError) as error:
            self.plot.update_model_curves()
            self.plot.main_window.statusBar().showMessage(f"未能估计初值：{error}")

    def apply_initial(self, seeds, reset_bounds):
        from copy import deepcopy

        model = self.plot.model
        before = deepcopy(model._parameters) if not reset_bounds else None
        self.seed_values = dict(seeds)
        self.seed_context = self.automatic_parameter_context()
        for name, (value, lower, upper) in seeds.items():
            parameter = model._parameters.get(name)
            if parameter is None:
                continue
            if reset_bounds:
                parameter.min, parameter.max, parameter.vary = lower, upper, name != "origin"
            if parameter.manual or (not reset_bounds and name not in {"origin", "smooth"}):
                parameter.manual = False
                parameter.vary = name != "origin"
            if parameter.vary or reset_bounds or name == "smooth":
                parameter.value = float(np.clip(value, parameter.min, parameter.max))
        self.plot.update_params_ui_values_from_model()
        self.refresh_seed_view()
        self.plot.main_window.mark_project_dirty()
        if not reset_bounds:
            from tailor.text_style_controls import record_view_edit

            def restore(plot, parameters):
                plot.model._parameters = deepcopy(parameters)
                plot.update_params_ui_values_from_model()
                plot.update_model_curves()

            record_view_edit(self.plot, "重新估计初值", before, deepcopy(model._parameters), restore)
            self.plot.main_window.statusBar().showMessage("已重新估计拟合初值。")

    def automatic_parameter_context(self):
        model = self.plot.model
        return (model.fit_preset_key, getattr(self.plot, "_fit_source_revision", 0),
                model.get_fit_domain(), model.get_fit_domain_enabled())

    def automatic_parameter_value(self, name):
        model = self.plot.model
        parameter = model._parameters[name]
        default = 0.01 if name == "smooth" else 1.0
        if self.seed_context == self.automatic_parameter_context() and name in self.seed_values:
            default = self.seed_values[name][0]
        elif model.fit_preset_key:
            try:
                x, y, *_ = model.get_data_in_fit_domain()
                self.seed_values = guess_parameters(model.fit_preset_key, x, y)
                self.seed_context = self.automatic_parameter_context()
                default = self.seed_values.get(name, (default,))[0]
            except (ValueError, TypeError, KeyError, np.linalg.LinAlgError):
                pass
        return float(np.clip(default, parameter.min, parameter.max))

    def refresh_seed_view(self):
        plot = self.plot
        if plot.fit_records or plot.fit_plot.xData is not None or plot.model.best_fit is not None:
            plot.update_model_curves()
        elif plot.ui.show_initial_fit.isChecked():
            plot.plot_initial_model()

    def current_fit(self):
        model = self.plot.model
        model.verify_best_fit_data()
        if model.best_fit is None:
            self.plot.update_info_box()
            self.plot.main_window.statusBar().showMessage(
                "请先拟合；数据或设置改变后需重新拟合。"
            )
        return model.best_fit

    def derived_values(self):
        model = self.plot.model
        if model.best_fit is None or model.fit_preset_key is None:
            return {}
        preset = get_preset(model.fit_preset_key)
        if not preset.peak:
            return {}
        from tailor.fit_metrics import peak_features

        return peak_features(
            preset.key, {k: v.value for k, v in model.best_fit.params.items()}
        )

    def result_summary(self):
        model = self.plot.model
        fit = model.best_fit
        if fit is None:
            return ""
        title = (
            get_preset(model.fit_preset_key).title
            if model.fit_preset_key
            else "自定义公式"
        )
        text = f"\n模型：{title}\n有效点：{fit.ndata}；加权：{'Y 误差 (1/σ)' if model.y_err_col else '未加权'}\n"
        if model.x_err_col is not None:
            text += "本次最小二乘未将 X 误差纳入权重。\n"
        value = getattr(fit, "rsquared", None)
        if value is not None and np.isfinite(value):
            text += f"R²：{value:.8g}\n"
        values = self.derived_values()
        if values:
            for prefix in (
                tuple(
                    f"p{i}_"
                    for i in range(1, int(model.fit_preset_key.rsplit("_", 1)[1]) + 1)
                )
                if model.fit_preset_key.startswith("multi_")
                else ("p1_", "p2_")
                if model.fit_preset_key.startswith("double_")
                else ("",)
            ):
                text += f"{prefix}FWHM：{values[prefix + 'fwhm']:.10g}；峰高：{values[prefix + 'height']:.10g}\n"
            text += "宽度使用 X 单位；峰高使用 Y 单位；派生值暂未传播标准误。\n"
        if not fit.errorbars:
            text += "参数标准误不可用；请检查数据与参数是否可辨识。\n"
        return text

    def copy_result(self):
        if self.current_fit() is not None:
            QtWidgets.QApplication.clipboard().setText(
                self.plot.ui.result_box.toPlainText()
            )

    def write_result_csv(self, columns):
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self.plot, "导出拟合结果", "", "CSV (*.csv)"
        )
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".csv")
        self.plot.main_window.start_csv_snapshot_export(
            {key: np.asarray(values).copy() for key, values in columns.items()}, path
        )

    def export_parameters(self):
        fit = self.current_fit()
        if fit is None:
            return
        values = {name: parameter.value for name, parameter in fit.params.items()}
        values.update(self.derived_values())
        from tailor.analysis_units import parameter_unit
        sheet=self.plot.data_sheet.model
        from tailor.column_titles import unit
        units = {axis: unit(sheet, key) for axis, key in
                 (('x', self.plot.model.x_col), ('y', self.plot.model.y_col))}
        self.write_result_csv(
            {
                "parameter": list(values),
                "value": list(values.values()),
                "unit": [parameter_unit(self.plot.model.fit_preset_key,k,units) for k in values],
                "stderr": [
                    fit.params[name].stderr
                    if name in fit.params and fit.params[name].stderr is not None
                    else np.nan
                    for name in values
                ],
            }
        )

    def export_residuals(self):
        fit = self.current_fit()
        if fit is None:
            return
        model = self.plot.model
        frame = model._get_data_as_dataframe()
        if model.get_fit_domain_enabled():
            lower, upper = model.get_fit_domain()
            frame = frame[frame["x"].between(lower, upper, inclusive="both")]
        self.write_result_csv(
            {
                "source_row": frame.index.to_numpy() + 1,
                "x": frame["x"].to_numpy(),
                "y": frame["y"].to_numpy(),
                "y_fit": fit.best_fit,
                "residual_y_minus_fit": frame["y"].to_numpy() - fit.best_fit,
            }
        )
