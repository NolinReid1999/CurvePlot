"""Native multi-curve fit dialog and guarded publication of worker results."""

from PySide6 import QtCore, QtWidgets

from tailor.fit_results import fit_token, prepare_fit_output, publish_result, restore_settings, settings, snapshot_source_hash


class BatchFitJob(QtCore.QThread):
    def __init__(self, snapshots, mode, shared, reseed, parent):
        super().__init__(parent)
        self.snapshots = snapshots
        self.mode = mode
        self.shared = shared
        self.reseed = reseed
        self.results = None
        self.prepared = []
        self.error = ""

    def run(self):
        try:
            from tailor.batch_fit import execute

            self.results = execute(self.snapshots, self.mode, self.shared,
                                   lambda *args, **kwargs: self.isInterruptionRequested(),
                                   reseed=self.reseed)
            for model, result in zip(self.snapshots, self.results):
                if self.isInterruptionRequested():
                    return
                digest = getattr(model, "_fit_direct_digest", None) or snapshot_source_hash(model)
                self.prepared.append((prepare_fit_output(model, result), digest))
        except Exception as error:  # Relay the worker error to the GUI thread.
            self.error = str(error)


class BatchFitControls(QtCore.QObject):
    def __init__(self, router):
        super().__init__(router)
        self.router = router
        self.job = None
        self._stopping = False
        self._published = 0
        self._results = None
        self.button = QtWidgets.QPushButton("批量拟合…")
        self.button.setToolTip("使用当前选中曲线的模型和参数设置来拟合多条曲线")
        self.button.clicked.connect(self.open)

    def open(self):
        owner = self.router.graph.main_window
        if self.job is not None:
            self._stopping = True
            self.job.requestInterruption()
            self.button.setEnabled(False)
            self.button.setText("正在取消…")
            return
        if owner.data_operation_busy():
            owner.statusBar().showMessage("请等待当前后台操作结束或取消。")
            return
        template = self.router.choice.currentData()
        if not template or not template.preset_controls.can_execute():
            owner.statusBar().showMessage("请先选择一条曲线并设置有效的拟合模型。")
            return
        if template.preset_controls.manual_family:
            owner.statusBar().showMessage("手动选峰需要分别为每条曲线选峰。")
            return
        dialog = QtWidgets.QDialog(self.router)
        dialog.setWindowTitle("批量拟合")
        layout = QtWidgets.QFormLayout(dialog)
        summary = QtWidgets.QLabel("沿用当前曲线的模型、约束和拟合范围。各曲线保留各自的 X、Y 和误差列。")
        summary.setWordWrap(True)
        layout.addRow(summary)
        curves = QtWidgets.QListWidget()
        curve_choice = self.router.choice
        for index in range(1, curve_choice.count()):
            item = QtWidgets.QListWidgetItem(curve_choice.itemText(index), curves)
            item.setData(QtCore.Qt.UserRole, index)
            item.setCheckState(QtCore.Qt.Checked)
        layout.addRow("拟合曲线", curves)
        mode = QtWidgets.QComboBox()
        mode.addItem("各曲线独立拟合", "independent")
        mode.addItem("指定参数共享，其余分别拟合", "shared")
        mode.addItem("合并数据，拟合同一组参数", "concatenate")
        layout.addRow("拟合方式", mode)
        reseed = QtWidgets.QCheckBox("逐条估计初值")
        reseed.setChecked(True)
        reseed.setToolTip("保留固定值和上下界。取消后使用当前曲线给出的初值。")
        layout.addRow(reseed)
        parameters = QtWidgets.QListWidget()
        parameters.setMaximumHeight(140)
        from tailor.fit_results import parameter_label
        for name in template.model._parameters:
            item = QtWidgets.QListWidgetItem(parameter_label(name, template.model.fit_preset_key), parameters)
            item.setData(QtCore.Qt.UserRole, name)
            item.setCheckState(QtCore.Qt.Unchecked)
        layout.addRow("共享参数", parameters)

        def sync():
            reseed.setVisible(mode.currentData() == "independent" and bool(template.model.fit_preset_key))
            visible = mode.currentData() == "shared"
            parameters.setVisible(visible)
            layout.labelForField(parameters).setVisible(visible)

        mode.currentIndexChanged.connect(sync)
        sync()
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        layout.addRow(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        dialog.resize(440, dialog.sizeHint().height())
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        selected = [curve_choice.itemData(index) for index in self.checked(curves)]
        try:
            self.start(template, selected, mode.currentData(), self.checked(parameters),
                       reseed=reseed.isVisibleTo(dialog) and reseed.isChecked())
        except (ValueError, KeyError, IndexError, RuntimeError) as error:
            owner.statusBar().showMessage(f"无法开始批量拟合：{error}")

    @staticmethod
    def checked(widget):
        return [widget.item(i).data(QtCore.Qt.UserRole) for i in range(widget.count())
                if widget.item(i).checkState() == QtCore.Qt.Checked]

    def start(self, template, selected, mode, shared, *, reseed=False):
        if len(selected) < 2:
            raise ValueError("请至少选择两条曲线。")
        if mode == "shared" and not shared:
            raise ValueError("请选择至少一个共享参数。")
        owner = self.router.graph.main_window
        if self.job is not None or owner.data_operation_busy():
            raise ValueError("已有后台操作正在执行。")
        if not template.commit_parameter_edits():
            raise ValueError("请检查当前曲线的拟合参数。")
        from tailor.batch_fit import fit_snapshot_for

        self.inputs = [(source, fit_token(source.model)) for source in selected]
        snapshots = [fit_snapshot_for(source.model, template.model) for source in selected]
        for source in selected:
            source.preset_controls.live_fit.clear()
        self._stopping = False
        self._published = 0
        self._verified_revision = owner._project_revision
        self.job = BatchFitJob(snapshots, mode, shared, reseed, owner)
        self.job.finished.connect(self.finish)
        self.button.setText("取消批量拟合")
        owner._fit_busy = True
        owner.statusBar().showMessage(f"正在后台拟合 {len(selected)} 条曲线…")
        self.job.start()

    def finish(self):
        job = self.job
        graph = self.router.graph
        if self._stopping or job.isInterruptionRequested():
            self.complete("批量拟合已取消，原有结果已保留。")
            return
        try:
            if job.error:
                raise ValueError(job.error)
            if getattr(graph, "_graph_disposed", False) or any(
                source not in graph.model._plots for source, _ in self.inputs
            ):
                raise ValueError("源数据或拟合设置已变化，请重新执行。")
            owner = graph.main_window
            if owner._project_revision != self._verified_revision:
                if any(fit_token(source.model) != token for source, token in self.inputs):
                    raise ValueError("源数据或拟合设置已变化，请重新执行。")
                self._verified_revision = owner._project_revision
            self._results = iter(zip(self.inputs, job.snapshots, job.results, job.prepared, strict=True))
        except Exception as error:  # Keep already published results available for undo.
            return self.complete(f"批量拟合未写入结果：{error}")
        self.publish_next()

    def publish_next(self):
        graph = self.router.graph
        if self._stopping:
            return self.complete(f"批量拟合已停止，已写入的 {self._published} 个结果可撤销。")
        try:
            next_result = next(self._results, None)
            if next_result is not None:
                (source, token), snapshot, result, (prepared, digest) = next_result
                pending = self.inputs[self._published:]
                if (getattr(graph, "_graph_disposed", False)
                        or any(candidate not in graph.model._plots for candidate, _ in pending)
                        or (graph.main_window._project_revision != self._verified_revision and
                            any(fit_token(candidate.model) != expected for candidate, expected in pending))):
                    raise ValueError("源数据或拟合设置已变化，请重新执行。")
                self.publish_one(source, snapshot, result, prepared, digest)
                if not source.data_sheet.model.result_dependencies():
                    self._verified_revision = graph.main_window._project_revision
        except Exception as error:
            return self.complete(f"批量拟合已写入 {self._published} 个结果，操作停止：{error}")
        if next_result is None:
            return self.complete(f"批量拟合完成，已生成 {self._published} 个结果。")
        self._published += 1
        graph.main_window.statusBar().showMessage(f"正在写入拟合结果 {self._published}/{len(self.inputs)}…")
        QtCore.QTimer.singleShot(16, self, self.publish_next)

    def publish_one(self, source, snapshot, result, prepared, digest):
        model = source.model
        previous = settings(model)
        previous_fit, previous_checksum = model.best_fit, model._fit_data_checksum
        actions = source.fit_actions
        previous_modify, previous_current = actions.modify_id, actions.current_id
        source._fit_host = self.router.graph
        configuration = settings(snapshot)
        configuration["fit_options"] = dict(configuration.get("fit_options", {}),
                                             batch_mode=self.job.mode,
                                             shared_parameters=list(self.job.shared))
        try:
            restore_settings(source, {"settings": configuration})
            actions.modify_id = None
            publish_result(source, result, prepared=prepared, digest=digest)
        except Exception:
            restore_settings(source, {"settings": previous})
            model.best_fit, model._fit_data_checksum = previous_fit, previous_checksum
            actions.modify_id, actions.current_id = previous_modify, previous_current
            raise
        model.best_fit = result
        model._fit_data_checksum = model.hash_data(snapshot.get_data_in_fit_domain())
        source.plot_best_fit()
        source.update_info_box()
        actions.sync()

    def complete(self, message):
        job, self.job = self.job, None
        self.inputs = []
        self._results = None
        job.deleteLater()
        graph = self.router.graph
        owner = graph.main_window
        owner._fit_busy = False
        self.button.setText("批量拟合…")
        self.button.setEnabled(True)
        if self._published:
            graph.refresh_fit_results()
        owner.statusBar().showMessage(message)
