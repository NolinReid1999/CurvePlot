"""Qt-side live AI sessions and nonblocking import/save on the native graph."""

import hashlib
import os
import tempfile
from threading import Event
import weakref
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

from tailor.ai.inspection import InputError


class JobSignals(QtCore.QObject):
    ready = QtCore.Signal(object, object)


class Background(QtCore.QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.signals = JobSignals()

    def run(self):
        try:
            value = self.work()
        except Exception as error:
            self.signals.ready.emit(None, error)
        else:
            self.signals.ready.emit(value, None)


class LiveProjects(QtCore.QObject):
    def __init__(self, transport):
        super().__init__(transport)
        self.transport = transport
        self.projects = transport.projects
        self.windows = weakref.WeakValueDictionary()
        self.tasks = {}
        self.cancellations = {}

    def cancel(self, peer):
        cancel = self.cancellations.pop(peer, None)
        if cancel:
            cancel()

    def respond(self, peer, result=None, error=None):
        self.tasks.pop(peer, None)
        if error is None:
            self.cancellations.pop(peer, None)
        else:
            self.cancel(peer)
        if not self.transport.connected(peer):
            return
        if error is not None:
            result = {"ok": False, "error": {
                "code": error.code if isinstance(error, InputError) else "live_failed",
                "message": str(error) if isinstance(error, InputError) else f"Curve 实时操作失败（{type(error).__name__}）。",
            }}
        self.transport.reply(peer, "live_result", result=result)
        self.transport.finish(peer)

    @staticmethod
    def _flush_live_view(owner, doc):
        """Force the live graph tab into focus and repaint immediately so the user sees live steps."""
        if owner is not None and isValid(owner) and doc is not None and isValid(doc):
            tabs = getattr(getattr(owner, "ui", None), "tabWidget", None)
            if tabs is not None and isValid(tabs) and tabs.indexOf(doc) >= 0 and tabs.currentWidget() is not doc:
                tabs.setCurrentWidget(doc)
        if doc is not None and isValid(doc) and hasattr(doc, "ui") and hasattr(doc.ui, "plot_widget"):
            doc.ui.plot_widget.viewport().repaint()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)

    @staticmethod
    def _is_empty_ai_placeholder(owner) -> bool:
        if owner is None or not isValid(owner) or owner._project_filename is not None:
            return False
        if not getattr(getattr(owner, "ai_mode", None), "enabled", False):
            return False
        sheets = owner.get_data_sheets()
        return (
            len(owner.get_plots()) == 0
            and len(sheets) == 1
            and bool(getattr(sheets[0], "_initial_placeholder", False))
        )

    def background(self, peer, work, complete):
        task = Background(work)
        self.tasks[peer] = task

        def completed(value, error):
            self.tasks.pop(peer, None)
            complete(value, error)

        task.signals.ready.connect(completed, QtCore.Qt.QueuedConnection)
        QtCore.QThreadPool.globalInstance().start(task)

    def create(self, peer, payload):
        from tailor.ai.contracts import ProjectRequest
        from tailor.ai.project_worker import install_plot, prepare_data

        requested_at = monotonic()
        request = ProjectRequest.model_validate(payload["request"])
        previous = self.projects.active
        overlay = None
        if request.session_id or request.placement == "overlay":
            try:
                session = request.session_id or (self.bind(previous) if previous is not None else None)
                previous, _, overlay = self.find({"session_id": session, "graph": request.graph})
                if request.placement == "overlay" and (overlay is None or getattr(overlay, "_inset_parent", None)):
                    raise InputError("unknown_graph", "请指定原工程中的普通二维图 ID。")
            except InputError as error:
                self.respond(peer, error=error)
                return
        if request.placement != "overlay":
            overlay = None
        source = payload.get("source")
        from tailor.ai.project_session import identity

        source_token = (source, identity(Path(source))) if source else None
        same_file = (source_token and previous is not None and not request.header and payload.get("sheet") is None
                     and getattr(previous, "_ai_active_source", None) == source_token)
        reuse_placeholder = bool(
            source and not same_file and request.placement in {"auto", "current"}
            and self._is_empty_ai_placeholder(previous)
        )
        use_existing_data = not source or bool(same_file and request.placement != "new")
        new_project = request.placement == "new" or (
            source and not same_file and request.placement == "auto" and not reuse_placeholder
        )
        notice = getattr(previous, "_notice", None)
        token = ("live-ai", uuid4().hex)
        if notice is not None:
            notice.begin(token, "AI 正在准备绘图数据…")

        def finish_notice():
            if notice is not None and isValid(notice):
                notice.finish(token)

        self.cancellations[peer] = finish_notice

        def finish(data, error):
            if (not error and not new_project and previous is not None and isValid(previous)
                    and previous.graph_initialization_busy() and self.transport.connected(peer)):
                self.ready(peer, previous, lambda: finish(data, None))
                return
            finish_notice()
            if error or not self.transport.connected(peer):
                self.respond(peer, error=error)
                return
            loaded_ms = (monotonic() - requested_at) * 1000
            owner = None
            try:
                owner = self.projects.project_type(projects=self.projects) if new_project else previous
                if owner is None or not isValid(owner) or owner not in self.projects.windows:
                    raise InputError("live_closed", "需要一个已打开的 Curve 工程。")
                if not new_project and owner.data_operation_busy():
                    raise InputError("live_busy", "当前工程有正在执行的操作，请等它完成。")
                if overlay is not None and (not isValid(overlay) or owner.ui.tabWidget.indexOf(overlay) < 0):
                    raise InputError("unknown_graph", "叠加目标在数据读取期间已关闭。")
                owner._live_ai_building = True
                deferred = getattr(owner, "_defer_inspector", False)
                owner._defer_inspector = True
                try:
                    if new_project and not source:
                        data = self.current_data(previous, request, copy_data=True)
                        doc, _, _, info = install_plot(owner, data, payload["project_name"])
                    elif new_project or reuse_placeholder:
                        doc, _, _, info = install_plot(owner, data, payload["project_name"], append=False)
                        if reuse_placeholder:
                            owner.get_data_sheets()[0]._initial_placeholder = False
                    else:
                        doc, info = self.continue_project(owner, request, data, overlay=overlay)
                finally:
                    owner._defer_inspector = deferred
                    owner._live_ai_building = False
                if (new_project or reuse_placeholder) and source:
                    owner._ai_active_source = source_token
            except Exception as problem:
                if new_project and owner is not None:
                    owner.mark_project_dirty(False)
                    self.projects.closed(owner)
                self.respond(peer, error=problem)
                return
            session = self.bind(owner)
            if new_project or request.session_id or self.projects.active is owner:
                self.projects.activate(owner)
                if not new_project and doc is not owner.ui.tabWidget.currentWidget():
                    owner.ui.tabWidget.setCurrentWidget(doc)
            from tailor.ai.live_graph import graph_id

            def shown():
                if isValid(doc):
                    self._flush_live_view(owner, doc)
                    payload_out = {
                        **info,
                        **self.state(owner, session),
                        "graph": graph_id(doc),
                        "saved": False,
                        "open_status": "displayed",
                        "load_ms": round(loaded_ms, 2),
                        "first_frame_ms": round((monotonic() - requested_at) * 1000, 2),
                    }
                    if request.return_preview:
                        from tailor.ai import live_graph as _lg

                        snap = _lg.preview(doc, payload_out["version"], preset=request.preview_preset)
                        for k in ("png", "image_px", "image_bytes", "layout_meta", "layout_warnings", "visual_ok"):
                            if k in snap:
                                payload_out[k] = snap[k]
                    self.respond(peer, payload_out)
                else:
                    self.respond(peer, error=InputError("live_closed", "绘图窗口已关闭。"))
            QtCore.QTimer.singleShot(0, self, shown)

        if use_existing_data:
            QtCore.QTimer.singleShot(0, self, lambda: finish(None, None))
        else:
            self.background(peer, lambda: prepare_data(payload), finish)

    def bind(self, owner):
        for key, project in self.windows.items():
            if project is owner:
                return key
        session = "live:" + uuid4().hex
        self.windows[session] = owner
        owner._ai_live_project = True
        return session

    def current_data(self, owner, request, *, copy_data=False):
        from types import SimpleNamespace

        from pandas.api.types import is_numeric_dtype
        from tailor.ai.contracts import resolve_pairs
        from tailor.single_sheet import from_dataframe

        if owner is None or not isValid(owner):
            raise InputError("live_closed", "请先打开包含数据的项目。")
        model = owner.get_data_sheets()[0].model.data_model
        frame = model._data
        names = [model.get_column_name(column) for column in frame.columns]
        numeric = [index for index, dtype in enumerate(frame.dtypes) if is_numeric_dtype(dtype)]
        if not numeric:
            raise InputError("no_current_data", "当前表没有数值列，请提供数据文件。")
        pairs = resolve_pairs(SimpleNamespace(width=len(names), frame=frame.set_axis(range(len(names)), axis="columns", copy=False), numeric_columns=numeric), names, request)
        if copy_data:
            return request, from_dataframe(frame.set_axis(names, axis="columns")), pairs, owner.project_name, None
        return pairs

    def continue_project(self, owner, request, prepared, *, overlay):
        from tailor.ai.project_worker import draw_pairs, install_plot
        from tailor.element_actions import combine, rollback
        from tailor.spreadsheet_model import Edit

        sheet = owner.get_data_sheets()[0]
        model = sheet.model
        history = list(model._history[:model._cursor])
        tabs = owner.ui.tabWidget
        was_current = tabs.currentWidget()
        try:
            if prepared is not None:
                doc, _, _, info = install_plot(owner, prepared, owner.project_name, append=True, overlay=overlay)
            else:
                pairs = self.current_data(owner, request)
                keys = list(model.columnLabels())
                actual = []
                for x, y, _ in pairs:
                    if x is None:
                        import numpy as np

                        if not model.append_column(np.arange(model.rowCount(), dtype=float),
                                                   name="Row", role="X", source="生成行号"):
                            raise InputError("insert_x_failed", "无法添加行号。")
                        x_key = list(model.columnLabels())[-1]
                    else:
                        x_key = keys[x]
                    actual.append((x_key, keys[y]))
                doc, _ = draw_pairs(owner, sheet, actual, pairs, request, overlay=overlay)
                info = {"curve_count": len(actual), "imported_rows": model.rowCount()}
        except Exception:
            rollback(model, history)
            owner._drawing_mode = None
            raise

        if overlay is None:
            index, name = tabs.indexOf(doc), doc.name

            def hide():
                owner.window_mode.forget(doc)
                tabs.removeTab(tabs.indexOf(doc))
                doc.hide()
                if was_current is not None and tabs.indexOf(was_current) >= 0:
                    tabs.setCurrentWidget(was_current)
                owner.refresh_project_tree()

            def show():
                tabs.insertTab(index, doc, name)
                tabs.setCurrentWidget(doc)
                owner.refresh_project_tree()

            model._record(Edit("AI 添加绘图", hide, show, 4096))
        combine(model, history, "AI 绘图")
        return doc, info

    def state(self, owner, session):
        version = hashlib.sha256(f"{session}:{owner._project_revision}".encode()).hexdigest()
        return {"ok": True, "session_id": session, "version": version,
                "dirty": owner._is_dirty, "name": owner.project_name,
                "editable": not owner.graph_initialization_busy(),
                "project_path": str(owner._project_filename) if owner._project_filename else None}

    def find(self, request):
        from tailor.ai.live_graph import graph_id

        session = request["session_id"]
        owner = self.windows.get(session) if session else None
        if owner is None or not isValid(owner) or owner not in self.projects.windows:
            raise InputError("live_closed", "原实时会话已关闭。请打开原工程并重新获取会话和图形 ID。")
        documents = [
            owner.ui.tabWidget.widget(i) for i in range(owner.ui.tabWidget.count())
            if hasattr(owner.ui.tabWidget.widget(i), "presentation")
            and not owner.ui.tabWidget.widget(i).presentation.extra_settings.get("advanced")
        ]
        query = request.get("graph")
        if query and query.startswith("inset:"):
            from tailor.ai.live_insets import collection

            key = query.split(":", 1)[1]
            for candidate in documents:
                group = collection(candidate)
                if group and any(r["id"] == key and r.get("enabled") for r in group.records):
                    return owner, session, group.controllers[key].inset_doc
            return owner, session, None
        if query:
            documents = [doc for doc in documents if query in (doc.name, graph_id(doc))]
        active_doc = owner.ui.tabWidget.currentWidget()
        doc = documents[0] if len(documents) == 1 else active_doc if not query and active_doc in documents else None
        return owner, session, doc

    @staticmethod
    def _inspector_failure(owner) -> str | None:
        tabs = getattr(getattr(owner, "ui", None), "tabWidget", None)
        if tabs is None or not isValid(tabs):
            return None
        for i in range(tabs.count()):
            w = tabs.widget(i)
            err = getattr(w, "_inspector_error", None)
            if err:
                return str(err)
            for src in getattr(getattr(w, "model", None), "_plots", ()):
                serr = getattr(src, "_inspector_error", None)
                if serr:
                    return str(serr)
        return None

    def ready(self, peer, owner, callback):
        deadline = monotonic() + 50

        def check():
            if not self.transport.connected(peer):
                return
            if not isValid(owner) or owner not in self.projects.windows:
                self.respond(peer, error=InputError("live_closed", "此实时工程已关闭。"))
            elif (err := self._inspector_failure(owner)):
                self.respond(peer, error=InputError("graph_init_failed", f"图形编辑组件初始化失败：{err}"))
            elif not owner.graph_initialization_busy():
                callback()
            elif monotonic() < deadline:
                QtCore.QTimer.singleShot(25, self, check)
            else:
                self.respond(peer, error=InputError("graph_timeout", "编辑组件初始化超时。"))
        check()

    def command(self, peer, operation, request):
        if operation == "field_wave":
            from tailor.field_wave_ui import show

            show(self, peer, request)
            return
        from tailor.ai import live_graph
        from tailor.ai.edit_contracts import ModifyRequest

        if operation == "create":
            self.create(peer, request)
            return
        if operation == "attach":
            try:
                source = request.get("file_path")
                owner = self.projects.active
                if owner is None:
                    raise InputError("no_current_project", "Curve 当前没有打开的项目。")
                if not source:
                    session = self.bind(owner)
                    self.respond(peer, self.state(owner, session))
                    return
                path = Path(source)
                if request.get("existing_only"):
                    owner = next((p for p in self.projects.windows if p._project_filename
                                  and Path(p._project_filename).resolve() == path), None)
                    if owner is None:
                        raise InputError("project_not_open", "目标工程当前未在 Curve 窗口打开。")
                    self.respond(peer, self.state(owner, self.bind(owner)))
                    return
                owner = owner.open_project_dialog(filename=path)
                if owner is None:
                    raise InputError("open_failed", "Curve 无法打开指定工程。")
                session = self.bind(owner)
                self.ready(peer, owner, lambda: self.respond(peer, self.state(owner, session)))
            except Exception as error:
                self.respond(peer, error=error)
            return
        try:
            owner, session, doc = self.find(request)
        except Exception as error:
            self.respond(peer, error=error)
            return

        def execute():
            try:
                state = self.state(owner, session)
                expected = request.get("version")
                if expected and expected != state["version"]:
                    from tailor.ai.project_session import identity

                    baseline = getattr(owner, "_ai_saved_file", None)
                    from_disk = (operation in {"modify", "inset", "process", "apply_theme", "apply_palette", "fit", "analysis_overlay"} and baseline and not owner._is_dirty
                                 and expected == baseline[2] and identity(baseline[0]) == baseline[1])
                    if not from_disk:
                        raise InputError("stale_project", "原窗口的工程版本已更新，请检查同一个实时会话后重试。")
                if operation == "state":
                    self.respond(peer, state)
                    return
                if operation == "save":
                    self.save(peer, owner, session, request)
                    return
                if operation == "process":
                    self.process(peer, owner, session, doc, request)
                    return
                if operation == "inspect" and not (request.get("graph") or request.get("target")):
                    result = live_graph.describe_project(owner, state["version"],
                                                         request.get("offset", 0), request.get("limit", 25))
                    self.respond(peer, {**result, **state})
                    return
                if doc is None:
                    raise InputError("unknown_graph", "请指定要操作的普通二维图 ID。")
                if operation == "modify":
                    patch = ModifyRequest.model_validate(request)
                    result = live_graph.modify(doc, patch)
                    result.update(self.state(owner, session), saved=False, graph=live_graph.graph_id(doc))
                    self._flush_live_view(owner, doc)
                    if patch.return_preview:
                        snap = live_graph.preview(doc, result["version"], preset=patch.preview_preset)
                        for k in ("png", "image_px", "image_bytes", "layout_meta", "layout_warnings", "visual_ok"):
                            if k in snap:
                                result[k] = snap[k]
                elif operation == "apply_theme":
                    result = live_graph.apply_theme(doc, request["theme"])
                    result.update(self.state(owner, session), saved=False, graph=live_graph.graph_id(doc))
                    self._flush_live_view(owner, doc)
                    if request.get("return_preview", True):
                        snap = live_graph.preview(doc, result["version"], preset=request.get("preview_preset", "compact"))
                        for k in ("png", "image_px", "image_bytes", "layout_meta", "layout_warnings", "visual_ok"):
                            if k in snap:
                                result[k] = snap[k]
                elif operation == "apply_palette":
                    result = live_graph.apply_palette(doc, request["palette"], focus_index=request.get("focus_index"))
                    result.update(self.state(owner, session), saved=False, graph=live_graph.graph_id(doc))
                    self._flush_live_view(owner, doc)
                    if request.get("return_preview", True):
                        snap = live_graph.preview(doc, result["version"], preset=request.get("preview_preset", "compact"))
                        for k in ("png", "image_px", "image_bytes", "layout_meta", "layout_warnings", "visual_ok"):
                            if k in snap:
                                result[k] = snap[k]
                elif operation == "fit":
                    result = self.fit_live(owner, doc, session, request)
                    self._flush_live_view(owner, doc)
                elif operation == "analysis_overlay":
                    result = self.overlay_live(owner, doc, session, request)
                    self._flush_live_view(owner, doc)
                elif operation == "preview":
                    result = {
                        **live_graph.preview(
                            doc,
                            state["version"],
                            preset=request.get("preset", "standard"),
                            max_width=request.get("max_width"),
                            max_height=request.get("max_height"),
                            include_image=request.get("include_image", True),
                        ),
                        **state,
                    }
                elif operation == "inspect":
                    result = {**live_graph.describe_graph(doc, state["version"], request.get("target"),
                                                                  request.get("offset", 0), request.get("limit", 25)), **state}
                elif operation == "export":
                    result = self.export_graph(doc, request)
                elif operation == "image":
                    try:
                        key = doc.annotations.add_image(request["path"], points=request.get("points"))
                    except ValueError as error:
                        raise InputError("invalid_image", str(error)) from error
                    result = {**self.state(owner, session), "annotation_id": "annotation:" + key,
                              "saved": False, "graph": live_graph.graph_id(doc)}
                elif operation == "inset":
                    from tailor.ai.live_insets import InsetRequest, edit

                    result = edit(doc, InsetRequest.model_validate(request))
                    result.update(self.state(owner, session), saved=False, graph=live_graph.graph_id(doc))
                else:
                    raise InputError("invalid_query", "此实时工程操作不可用。")
                self.respond(peer, result)
            except Exception as error:
                self.respond(peer, error=error)

        # The plot can be photographed as soon as it is visible. Editing and
        # native capture wait for the existing deferred panels to finish.
        if operation in {"inspect", "preview", "state"}:
            execute()
        else:
            self.ready(peer, owner, execute)

    def process(self, peer, owner, session, doc, payload):
        from tailor.ai.analysis_contracts import ProcessRequest
        from tailor.ai.analysis_work import prepare_processing, processing_results
        from tailor.ai.edit_project import Graph
        from tailor.ai.live_graph import graph_id, projection

        request = ProcessRequest.model_validate(payload)
        if request.file_path:
            opened = owner._project_filename
            if not opened or Path(opened).resolve() != Path(request.file_path).resolve():
                raise InputError("unknown_session", "指定的文件与当前 Curve 工程不一致。")
        if owner.data_operation_busy():
            raise InputError("live_busy", "此工程正在处理数据，请等待当前操作完成。")
        adapter = None
        if request.graph:
            if doc is None or getattr(doc, "_inset_parent", None):
                raise InputError("unknown_graph", "请指定原工程中的普通二维图 ID。")
            model, record, key = projection(doc)
            adapter = Graph(model, key, record)
        else:
            doc = None
        control, category, options, columns, scopes = prepare_processing(owner, doc, adapter, request)

        def finish(outcome):
            control.operationFinished.disconnect(finish)
            try:
                results = processing_results(outcome, control)
                graph = getattr(doc, "_visible_graph_document", doc) if doc is not None else None
                self.respond(peer, {**self.state(owner, session), "saved": False,
                                    "results": results, "graph": graph_id(graph) if graph is not None else None})
            except Exception as error:
                self.respond(peer, error=error)

        control.operationFinished.connect(finish)
        try:
            control.launch(request.method, options, True, category, scopes=scopes, x_columns=columns,
                           targets=columns, draw=request.draw)
        except Exception:
            control.operationFinished.disconnect(finish)
            raise
        if control.job is None:
            finish({})
        else:
            self.cancellations[peer] = control.cancel_job

    def fit_live(self, owner, doc, session, payload):
        from PySide6 import QtWidgets
        from tailor.ai.analysis_contracts import FitRequest
        from tailor.ai.analysis_work import fit as run_fit
        from tailor.ai.edit_project import Graph
        from tailor.ai.live_graph import graph_id, projection

        request = FitRequest.model_validate(payload)
        if getattr(doc, "_inset_parent", None):
            raise InputError("unknown_graph", "请指定原工程中的普通二维图 ID。")
        model, record, key = projection(doc)
        adapter = Graph(model, key, record)
        app = QtWidgets.QApplication.instance()
        results = run_fit(app, doc, adapter, request)
        owner.mark_project_dirty()
        return {**self.state(owner, session), "saved": False, "graph": graph_id(doc), "results": results}

    def overlay_live(self, owner, doc, session, payload):
        from tailor.ai.analysis_contracts import OverlayRequest
        from tailor.ai.analysis_work import configure_bands, configure_errors, select_sources
        from tailor.ai.edit_project import Graph
        from tailor.ai.live_graph import graph_id, projection

        request = OverlayRequest.model_validate(payload)
        if getattr(doc, "_inset_parent", None):
            raise InputError("unknown_graph", "请指定原工程中的普通二维图 ID。")
        model, record, key = projection(doc)
        adapter = Graph(model, key, record)
        sources = select_sources(adapter, doc, [request.curve])
        source = sources[0]
        configure_errors(doc, source, request.error_bars)
        if request.confidence is not None or request.prediction is not None:
            fit_rec = None
            if request.fit_id:
                fit_rec = next((r for r in source.fit_records if f"fit:{source.id}:{r['id']}" == request.fit_id), None)
            elif source.fit_records:
                fit_rec = source.fit_records[-1]
            if fit_rec is None:
                raise InputError("unknown_fit", "找不到对应的拟合结果。")
            configure_bands(doc, source, fit_rec, request.confidence, request.prediction)
        owner.mark_project_dirty()
        return {**self.state(owner, session), "saved": False, "graph": graph_id(doc), "updated": True}

    def export_graph(self, doc, request):
        from tailor.ai.edit_contracts import ExportRequest

        parsed = ExportRequest.model_validate({k: v for k, v in request.items() if k != "destination"})
        path = Path(request["destination"])
        if parsed.format not in {"png", "svg", "pdf"}:
            raise InputError("live_unsupported", "实时图支持 PNG、SVG、PDF。导出数据或拟合结果请使用 Curve 导出页，或先保存工程。")
        if parsed.background is not None or parsed.fits is not None:
            raise InputError("live_unsupported", "实时导出沿用 Curve 的背景设置。")
        with tempfile.TemporaryDirectory(prefix=".curve-export-", dir=path.parent) as folder:
            staged = Path(folder) / path.name
            doc.export_graph(staged, parsed.dpi)
            if not staged.is_file() or not staged.stat().st_size:
                raise InputError("export_failed", "Curve 未生成可用的图形文件。")
            try:
                os.link(staged, path)
            except FileExistsError:
                raise InputError("output_exists", "指定的导出文件已经存在。") from None
        return {"ok": True, "export_path": str(path), "saved": True}

    def save(self, peer, owner, session, request):
        from tailor.ai.project_session import digest, identity
        from tailor.project_files import capture_project_snapshot
        from tailor.project_writer import write_snapshot

        if owner.project_save_busy():
            raise InputError("save_busy", "此工程正在保存。")
        path = Path(request["destination"])
        previous = Path(owner._project_filename).resolve() if owner._project_filename else None
        replace = not request.get("save_as") and previous is not None and previous == path.resolve()
        path = previous if replace else path
        original = identity(path)
        guard = getattr(owner, "_ai_saved_file", None)
        if replace and (guard is None or guard[0] != path or original is None):
            raise InputError("project_file_changed", "找不到原工程文件的加载基线。当前修改仍在窗口，请确认原文件后再处理。")
        revision = owner._project_revision
        snapshot = capture_project_snapshot(owner)
        notice = owner._notice
        token = ("live-save", session)
        notice.begin(token, "正在保存 AI 绘图工程…")
        owner._ai_live_saving = True
        cancelled = Event()

        def cancel():
            cancelled.set()
            if isValid(notice):
                notice.finish(token)
        self.cancellations[peer] = cancel

        def write():
            if replace and guard[1] != original:
                if digest(path) != guard[2] or identity(path) != original:
                    raise InputError("project_file_changed", "磁盘原工程已改变。当前修改仍在原窗口，请让用户确认如何处理原文件。")
            with tempfile.TemporaryDirectory(prefix=".curve-save-", dir=path.parent) as folder:
                staged = Path(folder) / path.name
                write_snapshot(snapshot, staged, cancelled.is_set)
                if cancelled.is_set():
                    raise InputError("cancelled", "已取消保存，当前修改继续保留。")
                checksum = digest(staged)
                if replace:
                    if original != identity(path):
                        raise InputError("project_file_changed", "磁盘原工程在保存期间被修改，当前窗口保留修改。")
                    os.replace(staged, path)
                else:
                    try:
                        os.link(staged, path)
                    except FileExistsError:
                        raise InputError("output_exists", "指定的工程文件已存在。") from None
            return path, identity(path), checksum

        def done(saved_fingerprint, error):
            if isValid(notice):
                notice.finish(token)
            if not isValid(owner) or owner not in self.projects.windows:
                self.respond(peer, error=InputError("live_closed", "保存期间工程窗口已关闭。"))
                return
            owner._ai_live_saving = False
            if error is None:
                owner._set_project_path(path)
                owner._ai_saved_file = saved_fingerprint
                owner.update_recent_files(str(path))
                if revision == owner._project_revision:
                    owner.mark_project_dirty(False)
            self.respond(peer, {**self.state(owner, session), "saved": error is None}, error)

        self.background(peer, write, done)
