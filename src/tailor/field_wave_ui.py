"""Build a Curve document for a Field waveform and return only explicitly selected XY pairs."""

from functools import partial
import json
from pathlib import Path
from uuid import uuid4
import weakref

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

from tailor.field_exchange import AXES, TOOLS, read_message, read_request, write_message


def prepare(path):
    import numpy as np
    import pandas as pd
    from tailor.ai.contracts import CurveOptions, ProjectRequest
    from tailor.single_sheet import from_dataframe

    request = read_request(path)
    frame = pd.read_csv(path.with_name("source.csv"), float_precision="round_trip")
    if (not 2 <= frame.shape[1] <= 6 or not 3 <= len(frame) <= 20_000_000
            or not np.isfinite(frame.to_numpy(dtype=float)).all()):
        raise ValueError("Field 波形必须包含有限的 X、Y 数值和至少 3 个采样点。")
    frame.columns = [AXES[request["axis"]], *frame.columns[1:]]
    plot = ProjectRequest(plot_type="line", x_title=AXES[request["axis"]], y_title="电压 (V)",
                          legend=frame.shape[1] > 2)
    pairs = [(0, index, CurveOptions(name=name)) for index, name in enumerate(frame.columns) if index]
    return request, (plot, from_dataframe(frame), pairs, request["name"], None)


def show(transport, peer, payload):
    from tailor.ai.inspection import InputError
    from tailor.ai.project_worker import install_plot

    path = Path(payload["request_file"])

    def complete(value, error):
        if error is not None or not transport.transport.connected(peer):
            if error is not None:
                transport.respond(peer, error=InputError("field_wave", str(error)))
            return
        request, data = value
        owner = None
        try:
            owner = transport.projects.project_type(projects=transport.projects)
            link = owner._field_wave = FieldWave(owner, path, request)
            owner._live_ai_building = True
            owner._defer_inspector = True
            try:
                graph, _, pairs, _ = install_plot(owner, data, request["name"], fresh=True)
            finally:
                owner._live_ai_building = False
                owner._defer_inspector = False
            sheet = owner.get_data_sheets()[0]
            keys = list(sheet.model.columnLabels())
            x = pairs[0][0]
            sheet.model.set_column_metadata(keys.index(x), _record_edit=False,
                                            source=json.dumps({"field_x": request["token"]}),
                                            unit={"us": "µs", "mhz": "MHz", "point": ""}.get(request["axis"], request["axis"]))
            for _, y in pairs:
                sheet.model.set_column_metadata(keys.index(y), _record_edit=False, unit="V")
            link.original = {key: sheet.model.data_model._data[key].to_numpy(copy=True) for _, key in pairs}
            link.original_x = sheet.model.data_model._data[x].to_numpy(copy=True)
            link.sheet = weakref.ref(sheet)
            link.attach(graph)
            transport.projects.activate(owner)
            transport.ready(peer, owner, lambda: positioned(owner, graph))
        except (ValueError, OSError, KeyError, RuntimeError) as problem:
            if owner is not None and isValid(owner):
                owner.mark_project_dirty(False)
                transport.projects.closed(owner)
            transport.respond(peer, error=InputError("field_wave", str(problem)))

    def positioned(owner, graph):
        if not isValid(graph):
            transport.respond(peer, error=InputError("field_wave", "Field 波形图已关闭。"))
            return
        choice = TOOLS[owner._field_wave.request["tool"]]
        if choice:
            category, method = choice
            controls = graph.processing_controls
            graph.property_tabs.setCurrentWidget(controls)
            controls.select_category(category)
            picker = controls.methods[category]
            picker.setCurrentIndex(picker.findData(method))
        else:
            tabs = graph.property_tabs
            request = owner._field_wave.request
            if request.get("panel") == "fit":
                panel = getattr(graph, "fit_router", None) or getattr(getattr(graph, "fit_actions", None), "page", None)
                if panel is not None and tabs.indexOf(panel) >= 0:
                    tabs.setCurrentWidget(panel)
                else:
                    tabs.setCurrentIndex(next((i for i in range(tabs.count()) if tabs.tabText(i) == "拟合"), 0))
            else:
                tabs.setCurrentIndex(next((i for i in range(tabs.count()) if tabs.tabText(i) == "图形"), 0))
        transport.respond(peer, {"ok": True})

    transport.background(peer, lambda: prepare(path), complete)


class FieldWave(QtCore.QObject):
    def __init__(self, owner, path, request):
        super().__init__(owner)
        self.owner = owner
        self.path = path
        self.request = request
        self.sheet = lambda: None
        self.original = {}
        self.original_x = None
        self.busy = False
        self.finished = False
        self.timer = QtCore.QTimer(self, interval=180)
        self.timer.timeout.connect(self.poll_ack)
        self.buttons = weakref.WeakSet()

    def attach(self, graph):
        from tailor.native_panels import show_document

        self.owner.ui.tabWidget.currentChanged.connect(self.show_action)
        show_document(self.owner, graph)
        self.show_action()

    def show_action(self, *_):
        graph = self.owner.ui.tabWidget.currentWidget()
        if graph is None:
            return
        controls = getattr(graph, "processing_controls", None)
        signals = getattr(controls, "methods", {}).get("信号分析")
        if signals is not None:
            for i in reversed(range(signals.count())):
                if str(signals.itemData(i)).startswith("fft_"):
                    signals.removeItem(i)
        if getattr(graph, "presentation", None) is None or getattr(graph, "_inset_parent", None):
            return
        button = getattr(graph, "_field_return_button", None)
        if button is None:
            button = graph._field_return_button = QtWidgets.QPushButton("传回 Field", graph)
            button.clicked.connect(self.prompt)
            button.setToolTip("选择要传回原 Field 工程和页面的曲线")
            graph.ui.verticalLayout_5.insertWidget(0, button, 0, QtCore.Qt.AlignmentFlag.AlignRight)
            self.buttons.add(button)
        self.refresh_buttons()

    def refresh_buttons(self):
        for button in self.buttons:
            if isValid(button):
                button.setEnabled(not self.busy and not self.finished)

    def choices(self):
        from tailor.column_titles import letters
        from tailor.document_names import sources
        from tailor.column_analysis import MATHEMATICS, PREPROCESS, SIGNALS
        from tailor.envelope_analysis import ENVELOPES
        import numpy as np

        sheet = self.sheet()
        if sheet is None or not isValid(sheet) or sheet not in self.owner.get_data_sheets():
            raise ValueError("Field 的原工作表已关闭。")
        model = sheet.model
        keys = list(model.columnLabels())
        marker = json.dumps({"field_x": self.request["token"]})
        matches = [key for i, key in enumerate(keys) if model.column_metadata(i)["source"] == marker]
        if len(matches) != 1:
            raise ValueError("Field 的原 X 列已删除或被替换。请撤销相关修改后再传回。")
        x = matches[0]
        frame = model.data_model._data
        x_values = frame[x].to_numpy(dtype=float, copy=True)
        axis_changed = not np.array_equal(x_values, self.original_x, equal_nan=True)
        labels = {key: label for label, key in [*MATHEMATICS, *PREPROCESS, *SIGNALS, *ENVELOPES]}
        drawn = {}
        tabs = self.owner.ui.tabWidget
        for i in range(tabs.count()):
            graph = tabs.widget(i)
            if not hasattr(graph, "presentation"):
                continue
            for series in sources(graph):
                if series.data_sheet is sheet:
                    drawn.setdefault(series.model.y_col, set()).add(series.model.x_col)
        result = []
        for index, key in enumerate(keys):
            if key == x:
                continue
            meta = model.column_metadata(index)
            try:
                source = json.loads(meta["source"] or "{}")
            except (TypeError, ValueError):
                source = {}
            if not isinstance(source, dict):
                source = {}
            method = source.get("type", "")
            if key not in drawn and key not in self.original and not method:
                continue
            if meta["role"] in {"X", "XErr", "YErr"} or source.get("scalar"):
                continue
            reason = ""
            if str(method).startswith("fft_"):
                reason = "频谱无法作为 Field 波形传回"
            elif (key in drawn and x not in drawn[key]) or source.get("result_x", source.get("x", x)) != x:
                reason = "曲线使用了另一列 X"
            values = frame[key].to_numpy(copy=True)
            title = meta["comment"] or model.columnName(index)
            change = labels.get(method) or (str(method) if method else "")
            if not change:
                original = self.original.get(key)
                change = ("新增曲线" if original is None else
                          "修改波形" if not np.array_equal(values, original, equal_nan=True) else "原始波形")
            if axis_changed:
                change += " · X 数值或范围已调整"
            result.append((letters(index), title.split("；")[0], change, values, reason))
        return letters(keys.index(x)), x_values, result

    def prompt(self):
        from tailor.dialogs import CurveDialog, warning

        if self.busy or self.finished:
            return
        if not self.path.is_file():
            warning(self.owner, "无法传回 Field", "原 Field 会话已关闭，请从 Field 重新打开波形。")
            return
        if self.owner.data_operation_busy():
            self.owner.statusBar().showMessage("请等待 Curve 中正在执行的操作完成。", 3500)
            return
        try:
            letter, _, curves = self.choices()
        except (ValueError, TypeError) as error:
            warning(self.owner, "无法传回 Field", str(error))
            return
        dialog = CurveDialog(self.owner, "传回 Field", minimum_width=550)
        dialog.add_text(f"目标 · {self.request['page']}\nX 已锁定为原列（目前为 {letter}）。勾选要保存的曲线，再指定当前使用的 Y。")
        dialog.add_text("处理预览需先在「处理」中生成结果列。")
        listing = QtWidgets.QListWidget()
        pick = QtWidgets.QComboBox()
        mode = QtWidgets.QComboBox()
        mode.addItem("保留原文件 · 新文件加后缀", False)
        if self.request["can_overwrite"]:
            mode.addItem("覆盖工程内原文件 · 仅当前 Y", True)
        checked = QtCore.Qt.CheckState.Checked
        unchecked = QtCore.Qt.CheckState.Unchecked
        for column, title, operation, _, reason in curves:
            item = QtWidgets.QListWidgetItem(f"{column}  ·  {title}  ·  {operation}" +
                                             (f"  ·  {reason}" if reason else ""), listing)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(unchecked)
            if reason:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEnabled)
        dialog.body.addWidget(listing)
        form = QtWidgets.QFormLayout()
        form.addRow("当前波形 Y", pick)
        form.addRow("文件处理", mode)
        dialog.body.addLayout(form)
        dialog.add_action("取消", dialog.reject)
        send = dialog.add_action("传回 Field", dialog.accept, primary=True)

        def selected():
            return [i for i in range(listing.count()) if listing.item(i).checkState() == checked]

        def refresh(*_):
            old = pick.currentData()
            with QtCore.QSignalBlocker(pick):
                pick.clear()
                pick.addItem("请选择一列", None)
                for i in selected():
                    pick.addItem(f"{curves[i][0]} · {curves[i][1]}", i)
                if old in selected():
                    pick.setCurrentIndex(pick.findData(old))
            send.setEnabled(pick.currentData() is not None)

        listing.itemChanged.connect(refresh)
        pick.currentIndexChanged.connect(lambda _: send.setEnabled(pick.currentData() is not None))
        refresh()
        try:
            if dialog.exec():
                self.submit(selected(), pick.currentData(), mode.currentData())
        finally:
            dialog.deleteLater()

    def submit(self, selected, primary, overwrite):
        from tailor.ai.live_ui import Background
        try:
            _, x, curves = self.choices()
            results = [curves[i] for i in selected]
            if primary not in selected or any(row[-1] for row in results):
                raise ValueError("曲线或 X 列已经变更，请重新选择。")
        except (IndexError, TypeError, ValueError) as error:
            self.owner.statusBar().showMessage(str(error), 6000)
            return
        self.busy = True
        self.refresh_buttons()
        self.owner.statusBar().showMessage("正在准备传回 Field…")
        self.attempt = uuid4().hex
        self.write_task = Background(partial(write_curves, self.path, self.attempt, self.request, x, results,
                                             selected.index(primary), overwrite))
        self.write_task.signals.ready.connect(self.written, QtCore.Qt.QueuedConnection)
        QtCore.QThreadPool.globalInstance().start(self.write_task)

    def written(self, _, error):
        self.write_task = None
        if error is None:
            self.timer.start()
        else:
            self.complete(str(error))

    def poll_ack(self):
        try:
            if not self.path.is_file():
                self.complete("原 Field 会话已结束，请在 Field 重新打开波形。")
                return
            ack = self.path.with_name("ack.json")
            if ack.is_file():
                result = read_message(ack)
                if result.get("attempt") == self.attempt:
                    self.complete(None if result.get("ok") else result.get("message", "Field 未能保存结果。"))
        except (OSError, ValueError) as error:
            self.complete(str(error))

    def complete(self, error):
        self.timer.stop()
        self.busy = False
        self.finished = error is None
        self.refresh_buttons()
        self.owner.statusBar().showMessage(error or "已传回原 Field 页面。", 7000)

    def closed(self):
        if self.finished or not self.path.is_file():
            return
        try:
            write_message(self.path.with_name("closed.json"), {"token": self.request["token"]})
        except OSError:
            pass


def write_curves(path, attempt, request, x, curves, primary, overwrite):
    import numpy as np
    import pandas as pd

    root = path.parent
    files = []
    try:
        for index, (column, title, operation, values, _) in enumerate(curves):
            y = np.asarray(values, dtype=float)
            valid = np.isfinite(x) & np.isfinite(y)
            if np.count_nonzero(valid) < 3 or np.min(x[valid]) >= np.max(x[valid]):
                raise ValueError(f"{column} 列与原 X 配对的有效点不足。")
            filename = f"{attempt}-{index}.csv"
            files.append({"file": filename, "column": column, "name": title[:120], "change": operation[:120]})
            pd.DataFrame({f"curve_x_{request['axis']}": x[valid], "curve_y_v": y[valid]}).to_csv(
                root / filename, index=False, float_format="%.17g", lineterminator="\n")
        write_message(root / "return.json", {"token": request["token"], "attempt": attempt,
                      "primary": primary, "overwrite": bool(overwrite), "curves": files})
    except Exception:
        for entry in files:
            (root / entry["file"]).unlink(missing_ok=True)
        raise
