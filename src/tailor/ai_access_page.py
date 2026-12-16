"""AI connection settings with compact ACP Mode and MCP Mode tabs."""

from pathlib import Path

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid

from tailor.ai.acp_client import acp_manager
from tailor.ai.acp_guides import ACP_AGENTS, show_acp_guide_dialog
from tailor.ai.client_probe import test_connection
from tailor.ai.client_setup import Client, ConnectionError, JSON_CLIENTS, default_output
from tailor.app_preferences import preferences
from tailor.compact_controls import CheckButton
from tailor.settings_pages import button, card, page, row

OUTPUT_KEY = "ai/project_output_directory"
GUIDANCE_KEY = "ai/client_guidance"
SAVE_CHAT_KEY = "ai/save_chat_in_project"
CLIENT_GUIDANCE = (
    "优先调用 curve_list_themes / curve_apply_theme / curve_apply_palette 使用内置高审美主题与科学色板，"
    "避免手写高饱和原色和多余重网格。每次创建或修改图表后，必须通过 return_preview=True 或 "
    "curve_preview_project 获取真实渲染截图与 layout_warnings，检查文字重叠、裁切、图例遮挡、"
    "留白与对比度；发现问题必须批量修正并复检后再交付。所有优化留在原项目，仅在用户明确要求时保存或导出。"
)
CLIENTS = (
    ("codex", "Codex"),
    ("claude_code", "Claude Code"),
    ("claude_desktop", "Claude Desktop"),
    ("antigravity", "Antigravity"),
    ("cursor", "Cursor"),
    ("gemini_cli", "Gemini CLI"),
    ("dsh", "DeepSeek Harness"),
    ("workbuddy", "WorkBuddy"),
    ("opencode", "OpenCode"),
)
GUIDE = (
    "<b>MCP 模式（外部 AI 客户端调用 Curve）</b>"
    "<p>在「MCP 模式」页对已安装的客户端点击「配置」与「测试」，然后重启客户端即可调用 Curve 16 个原生工具（含主题/配色与视觉自检闭环）。</p>"
    "<b>ACP 模式（Curve 内置 AI 对话面板）</b>"
    "<p>点击 Curve 窗口右上角「AI」按钮展开内置 AI 面板；在「ACP 模式」或通道下拉中连接本机已安装的 ACP 客户端。"
    "若尚未配置 ACP，点击「连接指引」复制英文指令发给对应 AI，由它自动安装与配置。</p>"
    "<b>视觉自检与高审美主题</b>"
    "<p>两种模式均内置 20 套出版/演示主题、8 套专业色板及视觉自检规范，AI 会自动看图检查重叠、裁切与图例遮挡并迭代修正。</p>"
)


class Task(QtCore.QRunnable):
    class Signals(QtCore.QObject):
        finished = QtCore.Signal(object, str)

    def __init__(self, callback):
        super().__init__()
        self.callback = callback
        self.signals = self.Signals()

    def run(self):
        result, message = None, ""
        try:
            result = self.callback()
        except ConnectionError as error:
            message = str(error)
        except (OSError, ValueError) as error:
            message = f"无法访问客户端或配置目录（{type(error).__name__}）。"
        except Exception as error:
            message = f"客户端操作失败（{type(error).__name__}）。"
        if isValid(self.signals):
            try:
                self.signals.finished.emit(result, message)
            except RuntimeError:
                if isValid(self.signals):
                    raise


def ai_access_page():
    widget, layout = page(
        "AI 接入",
        "支持外部客户端通过 MCP 调用 Curve，或在 Curve 内置 AI 模式通过 ACP 连接主流 AI。",
    )
    store = preferences().store
    mode_tabs = QtWidgets.QTabWidget()
    mode_tabs.setObjectName("inspectorTabs")
    mode_tabs.setStyleSheet(
        "QTabWidget#inspectorTabs::tab-bar { left: 0px; }"
        "QTabWidget#inspectorTabs::pane { border: 0; border-top: 1px solid palette(mid); }"
    )
    mode_tabs.tabBar().setExpanding(False)
    layout.addWidget(mode_tabs, 1)

    # ---------------- Tab 2: MCP 模式 ----------------
    mcp_tab = QtWidgets.QWidget()
    mcp_layout = QtWidgets.QVBoxLayout(mcp_tab)
    mcp_layout.setContentsMargins(0, 10, 0, 0)
    mcp_layout.setSpacing(10)

    output = QtWidgets.QLineEdit(str(store.value(OUTPUT_KEY, str(default_output()))))
    output.setReadOnly(True)
    output.setToolTip(output.text())
    controls = []
    in_flight = None
    statuses = {}
    verified = {}

    def choose_output():
        directory = QtWidgets.QFileDialog.getExistingDirectory(widget, "选择默认工程输出目录", output.text())
        if directory:
            store.setValue(OUTPUT_KEY, directory)
            output.setText(directory)
            output.setToolTip(directory)
            verified.clear()
            refresh_mcp()

    locations = card(mcp_layout, "工程输出")
    location_button = button("选择目录…", choose_output)
    controls.append(location_button)
    locations.addRow("保存目录", row(output, location_button))

    for client_name, title in CLIENTS:
        form = card(mcp_layout, title)
        status = QtWidgets.QLabel("待检测")
        status.setTextFormat(QtCore.Qt.PlainText)
        status.setWordWrap(True)
        status.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        statuses[client_name] = status
        form.addRow(status)
        actions = (("配置", "setup"), ("测试", "test"), ("修复", "repair"), ("移除", "remove"))
        buttons = [
            button(label, lambda name=client_name, action=action: launch(name, action))
            for label, action in actions
        ]
        controls.extend(buttons)
        form.addRow(row(*buttons))

    def launch(name=None, action="status"):
        nonlocal in_flight
        if in_flight is not None:
            return
        path = Path(output.text())
        affected = (name,) if name else tuple(statuses)
        saved_paths = {key: str(store.value(f"ai/client_path/{key}", "")) for key in affected}
        for key in affected:
            statuses[key].setText("正在测试…" if action == "test" else "正在读取配置…")
        for control in controls:
            control.setEnabled(False)

        def work():
            results = {}
            for key in affected:
                try:
                    executable = saved_paths.get(key) or ""
                    if executable and Path(executable).is_file():
                        client = Client(key, path, executable=executable)
                    else:
                        client = Client(key, path)
                    if action == "test":
                        value = test_connection(client)
                    elif action in {"setup", "repair", "remove"}:
                        value = client.setup(remove=action == "remove")
                    else:
                        value = client.refresh()
                    results[key] = (value, "")
                except ConnectionError as error:
                    results[key] = (None, str(error))
                except (OSError, ValueError) as error:
                    results[key] = (None, f"无法访问客户端或配置目录（{type(error).__name__}）。")
            return results

        def done(results, error):
            nonlocal in_flight
            in_flight = None
            if not isValid(widget):
                return
            for control in controls:
                control.setEnabled(True)
            titles = dict(CLIENTS)
            for key in affected:
                value, detail = results[key] if results is not None else (None, error)
                if detail:
                    verified.pop(key, None)
                    statuses[key].setText(detail)
                else:
                    if action != "status" or not value.current:
                        verified.pop(key, None)
                    if value.verified:
                        verified[key] = value
                    state = verified.get(key, value)
                    if state.verified and key in JSON_CLIENTS:
                        statuses[key].setText(f"本地 MCP 绘图与重开通过 · 请在 {titles[key]} 中确认连接")
                    else:
                        statuses[key].setText(state.message)

        in_flight = Task(work)
        in_flight.signals.finished.connect(done, QtCore.Qt.QueuedConnection)
        QtCore.QThreadPool.globalInstance().start(in_flight)

    def refresh_mcp():
        launch()

    def show_guide():
        dialog = QtWidgets.QDialog(widget)
        dialog.setWindowTitle("Curve AI 使用指南")
        dialog.resize(580, 380)
        box = QtWidgets.QVBoxLayout(dialog)
        guide = QtWidgets.QTextBrowser()
        guide.setHtml(GUIDE)
        box.addWidget(guide)
        box.addWidget(button("关闭", dialog.accept))
        dialog.exec()

    def edit_guidance():
        dialog = QtWidgets.QDialog(widget)
        dialog.setWindowTitle("AI 客户端绘图指引")
        dialog.resize(540, 310)
        box = QtWidgets.QVBoxLayout(dialog)
        hint = QtWidgets.QLabel("Curve MCP 已内置审美规范与自检工作流；如需给外部客户端补充自定义要求，可在此编辑。")
        hint.setWordWrap(True)
        editor = QtWidgets.QPlainTextEdit(str(store.value(GUIDANCE_KEY, CLIENT_GUIDANCE)))
        box.addWidget(hint)
        box.addWidget(editor)
        box.addWidget(row(
            button("恢复默认", lambda: editor.setPlainText(CLIENT_GUIDANCE)),
            button("保存", dialog.accept),
        ))
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            store.setValue(GUIDANCE_KEY, editor.toPlainText())

    refresh_mcp_btn = button("刷新检测", refresh_mcp)
    controls.append(refresh_mcp_btn)
    mcp_layout.addWidget(row(refresh_mcp_btn, button("使用指南", show_guide), button("绘图指引", edit_guidance)))
    mcp_layout.addStretch()

    # ---------------- Tab 1: ACP 模式 ----------------
    acp_tab = QtWidgets.QWidget()
    acp_layout = QtWidgets.QVBoxLayout(acp_tab)
    acp_layout.setContentsMargins(0, 10, 0, 0)
    acp_layout.setSpacing(10)

    save_chat_card = card(acp_layout, "工程上下文")
    save_chat_check = CheckButton("保存 .cur 工程时同步保存 AI 对话上下文")
    save_chat_check.setMinimumHeight(30)
    saved_pref = store.value(SAVE_CHAT_KEY, True)
    save_chat_check.setChecked(saved_pref in (True, "true", "1", 1))
    save_chat_check.toggled.connect(lambda checked: store.setValue(SAVE_CHAT_KEY, bool(checked)))
    save_chat_note = QtWidgets.QLabel("仅保存纯文本对话与工具摘要，不写入凭据或原始大图。")
    save_chat_note.setProperty("muted", True)
    save_chat_note.setWordWrap(True)
    save_chat_card.addRow(save_chat_check)
    save_chat_card.addRow(save_chat_note)

    mgr = acp_manager()
    acp_rows = {}

    for spec in ACP_AGENTS:
        form = card(acp_layout, spec.name)
        st_label = QtWidgets.QLabel("待检测")
        st_label.setTextFormat(QtCore.Qt.PlainText)
        st_label.setWordWrap(True)
        st_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        form.addRow(st_label)
        conn_btn = button("连接", lambda sid=spec.id: toggle_acp(sid))
        probe_btn = button("检测", lambda: mgr.refresh_discovery())
        guide_btn = button("连接指引", lambda sid=spec.id: show_acp_guide_dialog(widget, focus_agent=sid))
        form.addRow(row(conn_btn, probe_btn, guide_btn))
        acp_rows[spec.id] = (st_label, conn_btn)

    def toggle_acp(agent_id):
        if mgr.active_agent_id == agent_id:
            mgr.disconnect_agent()
        else:
            mgr.connect_agent(agent_id)

    def sync_acp():
        if not isValid(widget):
            return
        snap = mgr.snapshot()
        for agent_id, (label, conn_btn) in acp_rows.items():
            info = snap.get(agent_id, {})
            if info.get("connected"):
                full = f"已连接 · 模型：{mgr.active_model or '默认'} · {info.get('executable') or ''}"
                label.setText(full)
                label.setToolTip(full)
                conn_btn.setText("断开")
                conn_btn.setEnabled(not mgr.is_busy)
            elif info.get("found"):
                full = f"已找到 · {info.get('executable')}"
                label.setText(full)
                label.setToolTip(full)
                conn_btn.setText("连接")
                conn_btn.setEnabled(not mgr.is_busy)
            else:
                label.setText("未检测到 ACP 可执行文件 · 点击「连接指引」获取英文安装指令")
                label.setToolTip("")
                conn_btn.setText("连接")
                conn_btn.setEnabled(False)
        if mgr.last_error:
            active_err_label.setText(mgr.last_error)
            active_err_label.show()
        else:
            active_err_label.hide()

    active_err_label = QtWidgets.QLabel()
    active_err_label.setWordWrap(True)
    active_err_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    active_err_label.setProperty("muted", True)
    active_err_label.hide()
    acp_layout.addWidget(active_err_label)
    acp_layout.addWidget(row(
        button("刷新检测", lambda: mgr.refresh_discovery()),
        button("连接指引", lambda: show_acp_guide_dialog(widget)),
    ))
    acp_layout.addStretch()

    mgr.stateChanged.connect(sync_acp)
    widget.destroyed.connect(lambda *_: mgr.stateChanged.disconnect(sync_acp) if isValid(mgr) else None)
    sync_acp()

    mode_tabs.addTab(acp_tab, "ACP 模式")
    mode_tabs.addTab(mcp_tab, "MCP 模式")

    def refresh():
        refresh_mcp()
        mgr.refresh_discovery()
        sync_acp()

    widget.mode_tabs = mode_tabs
    widget.refresh = refresh
    return widget
