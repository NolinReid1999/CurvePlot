"""Built-in Curve AI Mode (Version B minimal stream) powered by ACP + live Curve MCP."""

from __future__ import annotations

import copy
import math
import re
from collections import OrderedDict
from datetime import datetime
from uuid import uuid4

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid

from tailor.ai.acp_client import acp_manager
from tailor.ai.acp_guides import show_acp_guide_dialog
from tailor.appearance import manager as appearance_manager
from tailor.ui_theme import action_icon

QUICK_PROMPTS = (
    "应用 Nature/Science 期刊风主题并视觉自检排版",
    "套用色盲友好配色板并优化图例位置",
    "对当前主曲线执行高斯拟合并检查残差",
    "检查当前图是否存在文字重叠或裁切问题",
)

_LEVEL_ORDER = {
    "none": 0,
    "off": 1,
    "fast": 2,
    "minimal": 3,
    "low": 4,
    "medium": 5,
    "med": 5,
    "default": 6,
    "auto": 6,
    "high": 7,
    "xhigh": 8,
    "extra": 9,
    "max": 10,
    "thinking": 11,
}

_LEVEL_LABELS = {
    "none": "None（关闭思考）",
    "off": "Off（关闭思考）",
    "fast": "Fast（快速）",
    "minimal": "Minimal（极简思考）",
    "low": "Low（低思考）",
    "medium": "Medium（中思考）",
    "med": "Medium（中思考）",
    "high": "High（高思考）",
    "xhigh": "XHigh（极高思考）",
    "extra": "Extra（超强思考）",
    "max": "Max（最高思考）",
    "thinking": "Thinking（深度思考）",
    "auto": "Auto（自动）",
}

_PAREN_LEVEL_RE = re.compile(
    r"^(?P<base>.+?)\s*\((?P<level>none|off|fast|minimal|low|medium|med|high|xhigh|extra|max|thinking|auto)\)\s*$",
    re.IGNORECASE,
)
_SUFFIX_LEVEL_RE = re.compile(
    r"^(?P<base>.+?)[-_ ](?P<level>none|off|fast|minimal|low|medium|med|high|xhigh|extra|max|thinking)\s*$",
    re.IGNORECASE,
)


def parse_model_thinking(entry: dict[str, str] | str) -> tuple[str, str | None, str, str]:
    """Return (base_name, level_key_or_None, model_id, display_name) for submenu grouping."""
    if isinstance(entry, str):
        model_id = entry.strip()
        display_name = model_id
    else:
        model_id = str(entry.get("id") or entry.get("name") or "").strip()
        display_name = str(entry.get("name") or model_id).strip()
    m = _PAREN_LEVEL_RE.match(display_name)
    if m:
        return m.group("base").strip(), m.group("level").strip().lower(), model_id, display_name
    m = _SUFFIX_LEVEL_RE.match(display_name)
    if m:
        return m.group("base").strip(), m.group("level").strip().lower(), model_id, display_name
    m = _SUFFIX_LEVEL_RE.match(model_id)
    if m:
        return m.group("base").strip(), m.group("level").strip().lower(), model_id, display_name
    return display_name, None, model_id, display_name


def group_models_by_thinking(entries: list[dict[str, str] | str]) -> list[dict]:
    """Group model variants by base model so thinking levels form a 2-level submenu."""
    grouped: OrderedDict[str, list[dict]] = OrderedDict()
    for entry in entries:
        base, level, model_id, display_name = parse_model_thinking(entry)
        if not model_id:
            continue
        grouped.setdefault(base, []).append({
            "id": model_id,
            "name": display_name,
            "level": level,
            "level_label": _LEVEL_LABELS.get(level, level.title()) if level else display_name,
        })
    result = []
    for base, items in grouped.items():
        has_levels = len(items) >= 2 and any(it["level"] is not None for it in items)
        if has_levels:
            items.sort(key=lambda it: (_LEVEL_ORDER.get(it["level"] or "", 99), it["name"]))
        result.append({"base": base, "is_group": has_levels, "items": items})
    return result


def _now_str() -> str:
    return datetime.now().strftime("%H:%M")


def _iso_now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _dot_icon(color_hex: str, size: int = 8) -> QtGui.QIcon:
    pix = QtGui.QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pix)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(color_hex))
    painter.drawEllipse(QtCore.QRectF(1, 1, size - 2, size - 2))
    painter.end()
    return QtGui.QIcon(pix)


def _history_icon(color_hex: str) -> QtGui.QIcon:
    from PySide6.QtSvg import QSvgRenderer

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<g fill="none" stroke="{color_hex}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></g></svg>'
    )
    pix = QtGui.QPixmap(36, 36)
    pix.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QtGui.QIcon(pix)


class _AutoWrapText(QtWidgets.QTextEdit):
    """Read-only auto-height wrapped text widget that reflows cleanly on every viewport resize."""

    def __init__(self, text: str = "", *, role_prop: str = "aiAssistantText", parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setWordWrapMode(QtGui.QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setProperty(role_prop, True)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.document().setDocumentMargin(2)
        self.document().documentLayout().documentSizeChanged.connect(self._sync_height)
        self.setPlainText(text)
        self._sync_height()

    def set_text(self, text: str):
        self.setPlainText(text)
        self._sync_height()

    def text(self) -> str:
        return self.toPlainText()

    def reflow(self, width_hint: int | None = None):
        if not isValid(self):
            return
        margins = self.contentsMargins()
        target = width_hint if width_hint is not None else self.viewport().width()
        if target <= 16:
            target = max(120, self.width() - margins.left() - margins.right())
        self.document().setTextWidth(max(80, float(target)))
        self._sync_height()

    def _sync_height(self, *_):
        if not isValid(self):
            return
        margins = self.contentsMargins()
        vw = self.viewport().width()
        if vw > 16 and abs(self.document().textWidth() - vw) > 1.0:
            self.document().setTextWidth(float(vw))
        doc_h = self.document().size().height()
        total = max(22, int(math.ceil(doc_h)) + margins.top() + margins.bottom() + 4)
        if self.height() != total or self.minimumHeight() != total:
            self.setFixedHeight(total)
            self.updateGeometry()

    def resizeEvent(self, event: QtGui.QResizeEvent):
        super().resizeEvent(event)
        self.reflow(self.viewport().width())


class _CollapsibleBlock(QtWidgets.QFrame):
    """Default-collapsed disclosure block for model thinking and MCP tool calls."""

    def __init__(self, title: str, body: str = "", *, collapsed: bool = True, kind: str = "tool", parent=None):
        super().__init__(parent)
        self.setProperty("aiCollapseCard", True)
        self.setProperty("aiCollapseKind", kind)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self._base_title = title
        self._collapsed = collapsed

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(4)

        self.toggle_button = QtWidgets.QPushButton(self)
        self.toggle_button.setFlat(True)
        self.toggle_button.setProperty("aiCollapseHeader", True)
        self.toggle_button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.toggle_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.toggle_button.clicked.connect(self.toggle)
        lay.addWidget(self.toggle_button)

        self.body_view = _AutoWrapText(body, role_prop="aiCollapseBody", parent=self)
        self.body_view.setVisible(not collapsed)
        lay.addWidget(self.body_view)
        self._update_header()

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def set_title(self, title: str):
        self._base_title = title
        self._update_header()

    def set_body(self, body: str):
        self.body_view.set_text(body)

    def set_collapsed(self, collapsed: bool):
        self._collapsed = bool(collapsed)
        self.body_view.setVisible(not self._collapsed)
        self._update_header()
        if not self._collapsed:
            self.body_view.reflow()

    def toggle(self):
        self.set_collapsed(not self._collapsed)

    def reflow(self, width_hint: int | None = None):
        if not self._collapsed and isValid(self.body_view):
            inner = max(80, (width_hint or self.width()) - 20) if width_hint else None
            self.body_view.reflow(inner)

    def _update_header(self):
        arrow = "▸" if self._collapsed else "▾"
        self.toggle_button.setText(f"{arrow}  {self._base_title}")


def _format_tools_summary(tools: list[dict]) -> tuple[str, str]:
    """Return (header_title, detail_body) for collapsed MCP tool call disclosure."""
    count = len(tools)
    if count == 0:
        return "MCP 工具调用", ""
    latest = tools[-1].get("title") or "Curve MCP"
    done_count = sum(1 for t in tools if str(t.get("status", "")).lower() in {"completed", "done", "success"})
    if done_count == count:
        header = f"MCP 工具调用（{count} 项 · 已完成）"
    else:
        header = f"MCP 工具调用（{count} 项 · {latest}）"
    lines = []
    for idx, tool in enumerate(tools, 1):
        status = str(tool.get("status", "done")).lower()
        mark = "✓" if status in {"completed", "done", "success"} else ("✕" if status in {"failed", "error"} else "…")
        title = str(tool.get("title") or "Curve MCP")
        detail = str(tool.get("detail") or "").strip()
        lines.append(f"{idx}. [{mark}] {title}")
        if detail:
            lines.append(f"   {detail}")
    return header, "\n".join(lines)


class _PromptInput(QtWidgets.QPlainTextEdit):
    submitted = QtCore.Signal()
    typingChanged = QtCore.Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._placeholder = "输入绘图、主题排版或拟合指令（Enter 发送，Shift+Enter 换行）…"
        self._has_preedit = False
        self._was_typing = False
        self.setPlaceholderText(self._placeholder)
        self.setFixedHeight(58)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.textChanged.connect(self._sync_typing_state)

    def _sync_typing_state(self):
        typing = bool(self.toPlainText()) or self._has_preedit
        target_ph = "" if typing else self._placeholder
        if self.placeholderText() != target_ph:
            self.setPlaceholderText(target_ph)
        if typing != self._was_typing:
            self._was_typing = typing
            self.typingChanged.emit(typing)

    def inputMethodEvent(self, event: QtGui.QInputMethodEvent):
        self._has_preedit = bool(event.preeditString())
        super().inputMethodEvent(event)
        self._sync_typing_state()

    def keyPressEvent(self, event: QtGui.QKeyEvent):
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and not (
            event.modifiers() & QtCore.Qt.ShiftModifier
        ):
            event.accept()
            self.submitted.emit()
            return
        if event.text() and not (event.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.MetaModifier)):
            if self.placeholderText():
                self.setPlaceholderText("")
        super().keyPressEvent(event)
        self._sync_typing_state()


class AiModePanel(QtWidgets.QWidget):
    """Version B (minimal full-bleed stream) AI panel filling the right inspector area."""

    def __init__(self, controller: "AiMode", parent=None):
        super().__init__(parent)
        self.controller = controller
        self.mgr = acp_manager()
        self.setObjectName("curveAiModePanel")
        self.setMinimumWidth(300)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Top single-row toolbar (2 separate buttons on left + 2 icon buttons on right) ----
        self.top_bar = QtWidgets.QFrame(self)
        self.top_bar.setObjectName("aiModeTopBar")
        self.top_bar.setFixedHeight(42)
        top = QtWidgets.QHBoxLayout(self.top_bar)
        top.setContentsMargins(10, 6, 10, 6)
        top.setSpacing(6)

        self.channel_button = QtWidgets.QToolButton(self.top_bar)
        self.channel_button.setObjectName("aiChannelButton")
        self.channel_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.channel_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.channel_button.setFixedHeight(28)
        self.channel_button.setToolTip("选择 ACP 连接通道（已连接 / 已找到 / 连接指引）")
        self.channel_menu = QtWidgets.QMenu(self.channel_button)
        self.channel_menu.aboutToShow.connect(self._populate_channel_menu)
        self.channel_button.setMenu(self.channel_menu)

        self.model_button = QtWidgets.QToolButton(self.top_bar)
        self.model_button.setObjectName("aiModelButton")
        self.model_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        self.model_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.model_button.setFixedHeight(28)
        self.model_button.setMaximumWidth(210)
        self.model_button.setToolTip("选择当前 ACP 通道的模型与思考程度")
        self.model_menu = QtWidgets.QMenu(self.model_button)
        self.model_menu.aboutToShow.connect(self._populate_model_menu)
        self.model_button.setMenu(self.model_menu)

        self.new_chat_button = QtWidgets.QToolButton(self.top_bar)
        self.new_chat_button.setObjectName("aiNewChatButton")
        self.new_chat_button.setFixedSize(28, 28)
        self.new_chat_button.setToolTip("新建对话")
        self.new_chat_button.setAccessibleName("新建对话")
        self.new_chat_button.clicked.connect(self.controller.new_session)

        self.history_button = QtWidgets.QToolButton(self.top_bar)
        self.history_button.setObjectName("aiHistoryButton")
        self.history_button.setFixedSize(28, 28)
        self.history_button.setToolTip("会话历史与工程上下文")
        self.history_button.setAccessibleName("会话历史")
        self.history_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.history_menu = QtWidgets.QMenu(self.history_button)
        self.history_menu.aboutToShow.connect(self._populate_history_menu)
        self.history_button.setMenu(self.history_menu)

        top.addWidget(self.channel_button, 0)
        top.addWidget(self.model_button, 0)
        top.addStretch(1)
        top.addWidget(self.new_chat_button, 0)
        top.addWidget(self.history_button, 0)
        root.addWidget(self.top_bar, 0)

        # ---- Middle full-bleed stream area ----
        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setObjectName("aiModeScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.stream_host = QtWidgets.QWidget()
        self.stream_host.setObjectName("aiStreamHost")
        self.stream_host.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.stream_layout = QtWidgets.QVBoxLayout(self.stream_host)
        self.stream_layout.setContentsMargins(12, 12, 12, 12)
        self.stream_layout.setSpacing(10)
        self.stream_layout.addStretch(1)
        self.scroll.setWidget(self.stream_host)
        self.scroll.viewport().installEventFilter(self)
        root.addWidget(self.scroll, 1)

        # ---- Bottom Curve-native card composer ----
        composer_wrap = QtWidgets.QWidget(self)
        composer_wrap.setObjectName("aiComposerWrap")
        wrap_layout = QtWidgets.QVBoxLayout(composer_wrap)
        wrap_layout.setContentsMargins(10, 8, 10, 10)
        wrap_layout.setSpacing(0)

        self.composer = QtWidgets.QFrame(composer_wrap)
        self.composer.setObjectName("aiComposerBox")
        self.composer.setProperty("foldCard", True)
        self.composer.setAttribute(QtCore.Qt.WA_StyledBackground)
        comp_layout = QtWidgets.QVBoxLayout(self.composer)
        comp_layout.setContentsMargins(10, 8, 10, 8)
        comp_layout.setSpacing(8)

        self.input_box = _PromptInput(self.composer)
        self.input_box.submitted.connect(self._on_send_clicked)
        self.input_box.typingChanged.connect(self._on_input_typing_changed)
        comp_layout.addWidget(self.input_box)

        bottom_row = QtWidgets.QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(8)

        self.context_pill = QtWidgets.QLabel("@项目1", self.composer)
        self.context_pill.setObjectName("aiContextPill")
        self.status_hint = QtWidgets.QLabel("", self.composer)
        self.status_hint.setProperty("muted", True)
        self.status_hint.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)

        self.send_button = QtWidgets.QPushButton("发送", self.composer)
        self.send_button.setObjectName("aiSendButton")
        self.send_button.setProperty("intent", "primary")
        self.send_button.setFixedHeight(28)
        self.send_button.setMinimumWidth(64)
        self.send_button.setToolTip("发送指令（Enter）")
        self.send_button.clicked.connect(self._on_send_clicked)

        bottom_row.addWidget(self.context_pill)
        bottom_row.addWidget(self.status_hint, 1)
        bottom_row.addWidget(self.send_button)
        comp_layout.addLayout(bottom_row)
        wrap_layout.addWidget(self.composer)
        root.addWidget(composer_wrap, 0)

        self._empty_state_box: QtWidgets.QWidget | None = None
        self._streaming_text: _AutoWrapText | None = None
        self._streaming_thought_block: _CollapsibleBlock | None = None
        self._streaming_tool_block: _CollapsibleBlock | None = None
        self._streaming_holder_layout: QtWidgets.QVBoxLayout | None = None
        self._pending_thought: list[str] = []
        self._pending_tools: list[dict] = []

        self.mgr.stateChanged.connect(self.sync_header)
        self.mgr.streamChunk.connect(self._on_stream_chunk)
        self.mgr.thoughtChunk.connect(self._on_thought_chunk)
        self.mgr.toolEvent.connect(self._on_tool_event)
        self.mgr.promptFinished.connect(self._on_prompt_finished)
        appearance_manager().changed.connect(self.apply_theme)
        self.destroyed.connect(self._cleanup_signals)

        self.apply_theme()
        self.sync_header()
        self.rebuild_messages()

    def eventFilter(self, obj, event):
        if obj is self.scroll.viewport() and event.type() == QtCore.QEvent.Resize:
            self._reflow_stream()
        return super().eventFilter(obj, event)

    def _reflow_stream(self):
        if not isValid(self) or not isValid(self.scroll) or not isValid(self.stream_host):
            return
        vw = self.scroll.viewport().width()
        if vw <= 40:
            return
        if self.stream_host.minimumWidth() != vw or self.stream_host.maximumWidth() != vw:
            self.stream_host.setFixedWidth(vw)
        inner_w = max(120, vw - 28)
        for text_widget in self.stream_host.findChildren(_AutoWrapText):
            if text_widget.property("aiUserBubble"):
                text_widget.reflow(max(100, inner_w - 32))
            elif text_widget.property("aiCollapseBody"):
                text_widget.reflow(max(100, inner_w - 20))
            else:
                text_widget.reflow(inner_w)
        self.stream_host.adjustSize()

    def _cleanup_signals(self):
        for sig, slot in (
            (self.mgr.stateChanged, self.sync_header),
            (self.mgr.streamChunk, self._on_stream_chunk),
            (self.mgr.thoughtChunk, self._on_thought_chunk),
            (self.mgr.toolEvent, self._on_tool_event),
            (self.mgr.promptFinished, self._on_prompt_finished),
        ):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        try:
            appearance_manager().changed.disconnect(self.apply_theme)
        except (RuntimeError, TypeError):
            pass

    def apply_theme(self):
        if not isValid(self):
            return
        dark = appearance_manager().dark()
        window_bg = "#000000" if dark else "#f4f6f8"
        base_bg = "#000000" if dark else "#ffffff"
        alt_bg = "#101820" if dark else "#f7f9fc"
        border = "#343a43" if dark else "#d5dce5"
        card_border = "#303640" if dark else "#dfe4eb"
        text = "#e9edf4" if dark else "#303b49"
        muted = "#a6b1c0" if dark else "#6f7c8a"
        pill_bg = "#122a43" if dark else "#e4edf9"
        pill_fg = "#70b4ff" if dark else "#246fc2"
        hover_bg = "#10243a" if dark else "#f0f5fb"
        hover_bd = "#59a5f1" if dark else "#b6c7dc"
        user_bg = "#122a43" if dark else "#e4edf9"

        self.setStyleSheet(f"""
            QWidget#curveAiModePanel, QWidget#aiComposerWrap {{
                background: {window_bg}; color: {text};
            }}
            QWidget#aiStreamHost, QScrollArea#aiModeScroll {{
                background: {base_bg}; color: {text};
            }}
            QFrame#aiModeTopBar {{
                background: {window_bg}; border: 0; border-bottom: 1px solid {card_border};
            }}
            QToolButton#aiChannelButton, QToolButton#aiModelButton {{
                background: {base_bg}; border: 1px solid {border}; border-radius: 5px;
                padding: 0 22px 0 9px; color: {text}; font-size: 13px; font-weight: 500;
            }}
            QToolButton#aiChannelButton:hover, QToolButton#aiModelButton:hover {{
                background: {hover_bg}; border-color: {hover_bd};
            }}
            QToolButton#aiNewChatButton, QToolButton#aiHistoryButton {{
                background: {base_bg}; border: 1px solid {border}; border-radius: 5px; padding: 0;
            }}
            QToolButton#aiHistoryButton::menu-indicator {{
                image: none; width: 0px;
            }}
            QToolButton#aiNewChatButton:hover, QToolButton#aiHistoryButton:hover {{
                background: {hover_bg}; border-color: {hover_bd};
            }}
            QFrame#aiComposerBox {{
                background: {base_bg}; border: 1px solid {card_border}; border-radius: 8px;
            }}
            QPlainTextEdit {{
                background: transparent; border: 0; color: {text}; padding: 0; font-size: 13px;
            }}
            QLabel#aiContextPill {{
                background: {pill_bg}; color: {pill_fg}; border-radius: 5px;
                padding: 3px 8px; font-size: 12px; font-weight: 500;
            }}
            QPushButton#aiSendButton {{
                border-radius: 5px; padding: 0 14px; font-size: 13px; font-weight: 600;
            }}
            QTextEdit[aiUserBubble="true"] {{
                background: {user_bg}; color: {text}; border: 0; border-radius: 8px;
                padding: 6px 10px; font-size: 13px;
            }}
            QTextEdit[aiAssistantText="true"] {{
                background: transparent; color: {text}; border: 0;
                padding: 0px; font-size: 13px;
            }}
            QFrame[aiCollapseCard="true"] {{
                background: {alt_bg}; border: 1px solid {card_border}; border-radius: 6px;
            }}
            QPushButton[aiCollapseHeader="true"] {{
                background: transparent; border: 0; color: {muted};
                text-align: left; font-size: 12px; font-weight: 500; padding: 2px 4px;
            }}
            QPushButton[aiCollapseHeader="true"]:hover {{
                color: {text}; background: transparent;
            }}
            QTextEdit[aiCollapseBody="true"] {{
                background: transparent; color: {muted}; border: 0;
                padding: 2px 2px 0 12px; font-size: 12px;
            }}
            QPushButton[aiQuickPrompt="true"] {{
                text-align: left; background: {base_bg}; color: {text};
                border: 1px solid {border}; border-radius: 5px; padding: 7px 10px; font-size: 13px;
            }}
            QPushButton[aiQuickPrompt="true"]:hover {{
                border-color: {hover_bd}; background: {hover_bg};
            }}
        """)
        icon_color = "#a6b1c0" if dark else "#637080"
        self.new_chat_button.setIcon(action_icon("plus", self.new_chat_button, icon_color))
        self.new_chat_button.setIconSize(QtCore.QSize(15, 15))
        self.history_button.setIcon(_history_icon(icon_color))
        self.history_button.setIconSize(QtCore.QSize(15, 15))
        self._sync_send_button()

    def _sync_send_button(self):
        busy = self.mgr.is_busy
        self.send_button.setText("停止" if busy else "发送")
        self.send_button.setProperty("intent", "destructive" if busy else "primary")
        self.send_button.setToolTip("停止生成" if busy else "发送指令（Enter）")
        self.send_button.style().unpolish(self.send_button)
        self.send_button.style().polish(self.send_button)
        self.send_button.update()

    @staticmethod
    def _ellipsize(text: str, limit: int = 24) -> str:
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def sync_header(self):
        if not isValid(self):
            return
        if self.mgr.is_connected and self.mgr.active_agent:
            self.channel_button.setIcon(_dot_icon("#22a06b"))
            self.channel_button.setText(self.mgr.active_agent.name)
            label = self.mgr.active_model_label or (self.mgr.available_models[0] if self.mgr.available_models else "默认模型")
            self.model_button.setText(self._ellipsize(label, 22))
            self.model_button.setToolTip(f"当前模型：{label}\n点击展开模型与思考程度二级菜单")
            self.model_button.setEnabled(True)
            self.status_hint.setText("正在响应…" if self.mgr.is_busy else "ACP + MCP 已就绪")
        else:
            self.channel_button.setIcon(_dot_icon("#9aa5b1"))
            self.channel_button.setText("连接通道")
            self.model_button.setText("选择模型")
            self.model_button.setToolTip("连接 ACP 通道后可选择模型与思考程度")
            self.model_button.setEnabled(False)
            self.status_hint.setText(self.mgr.last_error or "未连接 ACP")
        self._sync_send_button()
        self.sync_context_pill()

    def sync_context_pill(self):
        tab = self.controller.owner.ui.tabWidget.currentWidget()
        name = getattr(tab, "name", None) or self.controller.owner.project_name
        self.context_pill.setText(f"@{name}")

    def _populate_channel_menu(self):
        self.channel_menu.clear()
        snap = self.mgr.snapshot()
        connected = [info for info in snap.values() if info["connected"]]
        found = [info for info in snap.values() if info["found"] and not info["connected"]]

        self.channel_menu.addSection("已连接")
        if connected:
            for info in connected:
                spec = info["spec"]
                act = self.channel_menu.addAction(_dot_icon("#22a06b"), f"{spec.name}（已连接）")
                act.setCheckable(True)
                act.setChecked(True)
                act.setEnabled(False)
                disc = self.channel_menu.addAction("断开当前连接")
                disc.triggered.connect(lambda _=False: self.mgr.disconnect_agent())
        else:
            none_act = self.channel_menu.addAction("暂无已连接通道")
            none_act.setEnabled(False)

        self.channel_menu.addSection("已找到")
        if found:
            for info in found:
                spec = info["spec"]
                act = self.channel_menu.addAction(_dot_icon("#3b82f6"), f"连接 {spec.name}")
                act.triggered.connect(lambda _=False, sid=spec.id: self._connect_channel(sid))
        else:
            none_found = self.channel_menu.addAction("未检测到本机 ACP 客户端")
            none_found.setEnabled(False)

        self.channel_menu.addSection("连接指引")
        guide_act = self.channel_menu.addAction("查看主流 AI 的 ACP 配置指引（英文）…")
        guide_act.triggered.connect(lambda _=False: show_acp_guide_dialog(self))
        refresh_act = self.channel_menu.addAction("刷新本机检测")
        refresh_act.triggered.connect(lambda _=False: self.mgr.refresh_discovery())

    def _connect_channel(self, agent_id: str):
        self.controller.ensure_live_bridge()
        session = self.controller.active_session()
        resume_id = session.get("acp_session_id") if session and session.get("agent_id") == agent_id else None
        self.mgr.connect_agent(agent_id, resume_session_id=resume_id)

    def _populate_model_menu(self):
        self.model_menu.clear()
        self._model_submenus = []
        current = self.mgr.active_model
        groups = group_models_by_thinking(self.mgr.available_model_entries)
        for group in groups:
            items = group["items"]
            if group["is_group"]:
                active_in_group = next((it for it in items if it["id"] == current), None)
                sub_title = (
                    f"{group['base']}（{active_in_group['level'].title()}）"
                    if active_in_group and active_in_group.get("level")
                    else group["base"]
                )
                sub = QtWidgets.QMenu(sub_title, self.model_menu)
                self.model_menu.addMenu(sub)
                self._model_submenus.append(sub)
                if active_in_group is not None:
                    sub.setIcon(_dot_icon("#22a06b"))
                for item in items:
                    act = sub.addAction(item["level_label"])
                    act.setCheckable(True)
                    act.setChecked(item["id"] == current)
                    act.triggered.connect(lambda _=False, mid=item["id"]: self.mgr.set_model(mid))
            else:
                item = items[0]
                act = self.model_menu.addAction(item["name"])
                act.setCheckable(True)
                act.setChecked(item["id"] == current)
                act.triggered.connect(lambda _=False, mid=item["id"]: self.mgr.set_model(mid))

    def _populate_history_menu(self):
        self.history_menu.clear()
        sessions = self.controller.sessions
        active_id = self.controller.active_session_id
        if sessions:
            self.history_menu.addSection("本工程对话历史")
            for item in reversed(sessions[-15:]):
                title = item.get("title") or "新对话"
                count = len(item.get("messages", []))
                act = self.history_menu.addAction(f"{title}（{count} 条）")
                act.setCheckable(True)
                act.setChecked(item["id"] == active_id)
                act.triggered.connect(lambda _=False, sid=item["id"]: self.controller.select_session(sid))
        else:
            empty = self.history_menu.addAction("暂无历史会话")
            empty.setEnabled(False)
        self.history_menu.addSeparator()
        clear_act = self.history_menu.addAction("清空本工程 AI 对话记录")
        clear_act.triggered.connect(lambda _=False: self.controller.clear_sessions())

    def _clear_stream(self):
        self._empty_state_box = None
        self._streaming_text = None
        self._streaming_thought_block = None
        self._streaming_tool_block = None
        self._streaming_holder_layout = None
        while self.stream_layout.count():
            item = self.stream_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def rebuild_messages(self):
        if not isValid(self):
            return
        self._clear_stream()
        session = self.controller.active_session()
        messages = session.get("messages", []) if session else []
        if not messages:
            self._render_empty_state()
        else:
            for msg in messages:
                self._append_message_widget(msg)
        self.stream_layout.addStretch(1)
        QtCore.QTimer.singleShot(0, self, self._after_stream_change)

    def _after_stream_change(self):
        self._reflow_stream()
        self._scroll_to_bottom()

    def _render_empty_state(self):
        box = QtWidgets.QWidget(self.stream_host)
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(6, 24, 6, 12)
        lay.setSpacing(10)

        title = QtWidgets.QLabel(
            "Curve AI 助手已就绪" if self.mgr.is_connected else "连接 ACP Agent 开始绘图"
        )
        title.setProperty("cardTitle", True)
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)

        sub = QtWidgets.QLabel(
            "已接入 20 套高审美主题与视觉自检闭环；用自然语言描述目标即可实时修改当前图。"
            if self.mgr.is_connected
            else "点击左上角「连接通道」选择本机已找到的 Antigravity / Claude Code / Codex / Gemini CLI / DeepSeek Harness 等 ACP 客户端。"
        )
        sub.setWordWrap(True)
        sub.setProperty("muted", True)
        sub.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(sub)

        if not self.mgr.is_connected:
            guide_btn = QtWidgets.QPushButton("查看 ACP 配置指引（英文）")
            guide_btn.setProperty("intent", "primary")
            guide_btn.clicked.connect(lambda: show_acp_guide_dialog(self))
            lay.addWidget(guide_btn, 0, QtCore.Qt.AlignCenter)

        lay.addSpacing(6)
        for text in QUICK_PROMPTS:
            btn = QtWidgets.QPushButton(text)
            btn.setProperty("aiQuickPrompt", True)
            btn.clicked.connect(lambda _=False, t=text: self.send_text(t))
            lay.addWidget(btn)
        self._empty_state_box = box
        if bool(self.input_box.toPlainText()) or self.input_box._has_preedit:
            box.hide()
        self.stream_layout.addWidget(box)

    def _on_input_typing_changed(self, is_typing: bool):
        if self._empty_state_box is not None and isValid(self._empty_state_box):
            self._empty_state_box.setVisible(not is_typing)

    def _append_message_widget(self, msg: dict):
        role = msg.get("role", "assistant")
        if role == "user":
            holder = QtWidgets.QWidget(self.stream_host)
            row = QtWidgets.QHBoxLayout(holder)
            row.setContentsMargins(24, 0, 0, 0)
            bubble = _AutoWrapText(msg.get("text", ""), role_prop="aiUserBubble", parent=holder)
            row.addWidget(bubble, 1)
            self.stream_layout.addWidget(holder)
        else:
            holder = QtWidgets.QWidget(self.stream_host)
            lay = QtWidgets.QVBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
            thought = str(msg.get("thought") or "").strip()
            if thought:
                t_block = _CollapsibleBlock(
                    f"思考过程（{len(thought)} 字）",
                    thought,
                    collapsed=True,
                    kind="thought",
                    parent=holder,
                )
                lay.addWidget(t_block)
            tools = list(msg.get("tools") or [])
            if tools:
                header, detail = _format_tools_summary(tools)
                tool_block = _CollapsibleBlock(
                    header,
                    detail,
                    collapsed=True,
                    kind="tool",
                    parent=holder,
                )
                lay.addWidget(tool_block)
            body = _AutoWrapText(msg.get("text", ""), role_prop="aiAssistantText", parent=holder)
            lay.addWidget(body)
            self.stream_layout.addWidget(holder)

    def _scroll_to_bottom(self):
        if isValid(self) and isValid(self.scroll):
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _on_send_clicked(self):
        if self.mgr.is_busy:
            self.mgr.cancel_prompt()
            return
        text = self.input_box.toPlainText().strip()
        if not text:
            return
        self.input_box.clear()
        self.send_text(text)

    def send_text(self, text: str):
        text = text.strip()
        if not text:
            return
        if not self.mgr.is_connected:
            self.status_hint.setText("请先在左上角「连接通道」连接 ACP Agent")
            return
        self.controller.ensure_live_bridge()
        session = self.controller.ensure_active_session(first_prompt=text)
        session["agent_id"] = self.mgr.active_agent_id or ""
        session["model"] = self.mgr.active_model
        session["acp_session_id"] = self.mgr._remote_session_id or ""
        session["updated_at"] = _iso_now()
        session["messages"].append({
            "role": "user",
            "text": text,
            "time": _now_str(),
            "graph": self.controller.active_graph_id(),
        })
        self.controller.mark_chat_dirty()
        self.rebuild_messages()

        # Insert streaming placeholder before the bottom stretch
        stretch_index = max(0, self.stream_layout.count() - 1)
        holder = QtWidgets.QWidget(self.stream_host)
        lay = QtWidgets.QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._streaming_holder_layout = lay
        self._streaming_thought_block = None
        self._streaming_tool_block = None
        self._streaming_text = _AutoWrapText("正在思考并调用 Curve 工具…", role_prop="aiAssistantText", parent=holder)
        lay.addWidget(self._streaming_text)
        self.stream_layout.insertWidget(stretch_index, holder)
        self._pending_thought = []
        self._pending_tools = []
        QtCore.QTimer.singleShot(0, self, self._after_stream_change)

        ctx = self.controller.build_context_summary(session)
        self.mgr.send_prompt(session["id"], text, context_prefix=ctx)

    def _on_thought_chunk(self, session_id: str, delta: str):
        if not isValid(self) or session_id != self.controller.active_session_id:
            return
        if not delta:
            return
        self._pending_thought.append(delta)
        combined = "".join(self._pending_thought)
        if self._streaming_thought_block is None and self._streaming_holder_layout is not None:
            self._streaming_thought_block = _CollapsibleBlock(
                f"思考过程（{len(combined)} 字）",
                combined,
                collapsed=True,
                kind="thought",
                parent=self.stream_host,
            )
            self._streaming_holder_layout.insertWidget(0, self._streaming_thought_block)
        elif self._streaming_thought_block is not None and isValid(self._streaming_thought_block):
            self._streaming_thought_block.set_title(f"思考过程（{len(combined)} 字）")
            self._streaming_thought_block.set_body(combined)
        self._scroll_to_bottom()

    def _on_stream_chunk(self, session_id: str, delta: str):
        if not isValid(self) or session_id != self.controller.active_session_id:
            return
        if self._streaming_text is not None and isValid(self._streaming_text):
            current = self._streaming_text.text()
            if current == "正在思考并调用 Curve 工具…":
                current = ""
            self._streaming_text.set_text(current + delta)
            self._scroll_to_bottom()

    def _on_tool_event(self, session_id: str, info: dict):
        if not isValid(self) or session_id != self.controller.active_session_id:
            return
        tool_id = str(info.get("id") or "")
        existing = next((t for t in self._pending_tools if tool_id and t.get("id") == tool_id), None)
        if existing is not None:
            if info.get("title"):
                existing["title"] = str(info["title"])
            if info.get("status"):
                existing["status"] = str(info["status"])
            if info.get("detail"):
                existing["detail"] = str(info["detail"])
        else:
            self._pending_tools.append({
                "id": tool_id or uuid4().hex[:8],
                "title": str(info.get("title") or "Curve MCP"),
                "status": str(info.get("status") or "in_progress"),
                "detail": str(info.get("detail") or ""),
            })
        header, detail = _format_tools_summary(self._pending_tools)
        if self._streaming_tool_block is None and self._streaming_holder_layout is not None:
            insert_at = 1 if self._streaming_thought_block is not None else 0
            self._streaming_tool_block = _CollapsibleBlock(
                header,
                detail,
                collapsed=True,
                kind="tool",
                parent=self.stream_host,
            )
            self._streaming_holder_layout.insertWidget(insert_at, self._streaming_tool_block)
        elif self._streaming_tool_block is not None and isValid(self._streaming_tool_block):
            self._streaming_tool_block.set_title(header)
            self._streaming_tool_block.set_body(detail)
        self._scroll_to_bottom()

    def _on_prompt_finished(self, session_id: str, full_text: str, error: str):
        if not isValid(self) or session_id != self.controller.active_session_id:
            return
        session = self.controller.active_session()
        if session is None:
            return
        reply_text = full_text or (f"请求失败：{error}" if error else "已完成。")
        thought_text = "".join(self._pending_thought).strip()
        # Mark any in-progress tools completed once the turn succeeded without error
        tools_final = []
        for tool in self._pending_tools:
            item = dict(tool)
            if not error and item.get("status") == "in_progress":
                item["status"] = "completed"
            tools_final.append(item)
        entry = {
            "role": "assistant",
            "text": reply_text,
            "tools": tools_final,
            "time": _now_str(),
            "graph": self.controller.active_graph_id(),
        }
        if thought_text:
            entry["thought"] = thought_text
        session["messages"].append(entry)
        session["updated_at"] = _iso_now()
        self._pending_thought = []
        self._pending_tools = []
        self.controller.mark_chat_dirty()
        self.rebuild_messages()


class AiMode(QtCore.QObject):
    """Per-project AI Mode controller: mounts the AI panel into the active document's right inspector slot."""

    def __init__(self, owner, button: QtWidgets.QToolButton):
        super().__init__(owner)
        self.owner = owner
        self.button = button
        self.enabled = False
        self.sessions: list[dict] = []
        self.active_session_id: str | None = None
        self._mounted: dict = {}  # doc -> (splitter, container, original_widget)
        self._waiting_ready: set[int] = set()
        self._park = QtWidgets.QWidget(owner)
        self._park.hide()
        self.panel = AiModePanel(self, self._park)

        self.button.setCheckable(True)
        self.button.setToolTip("AI 模式：通过 ACP 连接主流 AI，在右侧功能区协同绘图与自检")
        self.button.setAccessibleName("AI")
        self.button.toggled.connect(self.toggle)
        owner.ui.tabWidget.currentChanged.connect(self.changed)

    def ensure_live_bridge(self):
        from tailor.ai.delivery_ui import ensure_live_socket

        sock = ensure_live_socket(self.owner)
        if sock is not None:
            acp_manager().set_live_socket(sock)

    def active_live_session_id(self) -> str:
        delivery = getattr(self.owner.projects, "_ai_delivery", None) or getattr(self.owner.projects, "_acp_delivery", None)
        live = getattr(delivery, "live", None)
        if live is not None:
            try:
                return live.bind(self.owner)
            except Exception:
                return ""
        return ""

    def active_graph_id(self) -> str:
        tab = self.owner.ui.tabWidget.currentWidget()
        if tab is not None and hasattr(tab, "presentation"):
            from tailor.ai.live_graph import graph_id

            return graph_id(tab)
        return ""

    def build_context_summary(self, session: dict) -> str:
        tab = self.owner.ui.tabWidget.currentWidget()
        lines = [f"Project: {self.owner.project_name}"]
        live_sid = self.active_live_session_id()
        if live_sid:
            lines.append(f"Live session_id: {live_sid} (reuse this live window directly)")
        if self.owner._project_filename:
            lines.append(f"Project file: {self.owner._project_filename}")
        gid = self.active_graph_id()
        if gid:
            lines.append(f"Active graph: {gid} ({getattr(tab, 'name', '')})")
        elif tab is not None:
            lines.append(f"Active tab: {getattr(tab, 'name', '')} (worksheet)")
        prior = session.get("messages", [])[:-1]
        if prior and not session.get("_replayed_summary"):
            recap = "\n".join(f"- {m.get('role')}: {str(m.get('text', ''))[:200]}" for m in prior[-6:])
            lines.append("Recent conversation history from saved .cur project:\n" + recap)
            session["_replayed_summary"] = True
        return "\n".join(lines)

    def active_session(self) -> dict | None:
        if not self.active_session_id:
            return None
        return next((s for s in self.sessions if s["id"] == self.active_session_id), None)

    def ensure_active_session(self, *, first_prompt: str = "") -> dict:
        existing = self.active_session()
        if existing is not None:
            if existing.get("title") in {"", "新对话"} and first_prompt:
                existing["title"] = first_prompt[:24]
            return existing
        item = {
            "id": uuid4().hex[:16],
            "title": (first_prompt[:24] if first_prompt else "新对话"),
            "agent_id": acp_manager().active_agent_id or "",
            "model": acp_manager().active_model or "",
            "acp_session_id": "",
            "created_at": _iso_now(),
            "updated_at": _iso_now(),
            "messages": [],
        }
        self.sessions.append(item)
        self.active_session_id = item["id"]
        return item

    def new_session(self):
        self.active_session_id = None
        self.panel.rebuild_messages()

    def select_session(self, session_id: str):
        if any(s["id"] == session_id for s in self.sessions):
            self.active_session_id = session_id
            self.panel.rebuild_messages()

    def clear_sessions(self):
        if not self.sessions:
            return
        self.sessions = []
        self.active_session_id = None
        self.mark_chat_dirty()
        self.panel.rebuild_messages()

    def mark_chat_dirty(self):
        self.owner.mark_project_dirty(True)

    def _find_inspector(self, doc):
        """Locate the document's horizontal splitter and right-side inspector widget."""
        if doc is None or not isValid(doc):
            return None, None
        from tailor.inspector_slots import InspectorSlot, splitter_for

        candidates = [
            getattr(doc, "preferences", None),
            getattr(doc, "_preference_container", None),
            getattr(doc, "property_tabs", None),
        ]
        for candidate in candidates:
            if candidate is None or not isValid(candidate):
                continue
            parent = splitter_for(candidate)
            if isinstance(parent, QtWidgets.QSplitter) and parent.orientation() == QtCore.Qt.Horizontal:
                return parent, candidate
        for splitter in doc.findChildren(QtWidgets.QSplitter):
            if splitter.orientation() == QtCore.Qt.Horizontal and splitter.count() >= 2:
                last = splitter.widget(splitter.count() - 1)
                if last is not None and not isinstance(last, QtWidgets.QSplitter):
                    if isinstance(last, InspectorSlot):
                        return splitter, last.currentWidget() or last
                    return splitter, last
        return None, None

    def _unmount_all(self):
        for doc, (splitter, container, original) in list(self._mounted.items()):
            if isValid(container) and isValid(splitter):
                sizes = splitter.sizes()
                if isValid(original) and container.indexOf(original) >= 0:
                    container.setCurrentWidget(original)
                if isValid(self.panel) and container.indexOf(self.panel) >= 0:
                    container.removeWidget(self.panel)
                if sizes:
                    splitter.setSizes(sizes)
        self._mounted.clear()
        if isValid(self.panel) and isValid(self._park):
            self.panel.setParent(self._park)
            self.panel.hide()

    def _mount_on(self, doc):
        from tailor.inspector_slots import prepare

        if not self.enabled or doc is None or not isValid(doc):
            return
        # Never wrap a graph's splitter slot in InspectorSlot before its deferred
        # inspector setup completes; wait for inspector_ready (same invariant as graph_focus.py).
        if getattr(doc, "_inspector_initializing", False) and hasattr(doc, "inspector_ready"):
            doc_key = id(doc)
            if doc_key not in self._waiting_ready:
                self._waiting_ready.add(doc_key)

                def _on_ready(target=doc, key=doc_key):
                    self._waiting_ready.discard(key)
                    if (
                        self.enabled
                        and isValid(target)
                        and isValid(self.owner)
                        and self.owner.ui.tabWidget.currentWidget() is target
                    ):
                        self._mount_on(target)

                doc.inspector_ready.connect(_on_ready, QtCore.Qt.SingleShotConnection)
            return
        if doc in self._mounted:
            splitter, container, _ = self._mounted[doc]
            if isValid(container) and container.currentWidget() is self.panel:
                self.panel.sync_context_pill()
                self.panel._reflow_stream()
                return
        self._unmount_all()
        splitter, inspector = self._find_inspector(doc)
        if splitter is None or inspector is None:
            return
        sizes = splitter.sizes()
        slot_index = splitter.count() - 1
        anchor = splitter.widget(slot_index)
        original = anchor.currentWidget() if hasattr(anchor, "currentWidget") else anchor
        container = prepare(splitter, slot_index, self.panel, anchor=anchor)
        container.setCurrentWidget(self.panel)
        self.panel.show()
        self.panel.sync_header()
        if sizes:
            splitter.setSizes(sizes)
        self._mounted[doc] = (splitter, container, original)
        QtCore.QTimer.singleShot(0, self.panel, self.panel._reflow_stream)

    def toggle(self, checked: bool):
        self.enabled = bool(checked)
        with QtCore.QSignalBlocker(self.button):
            self.button.setChecked(self.enabled)
        if self.enabled:
            self.ensure_live_bridge()
            self._mount_on(self.owner.ui.tabWidget.currentWidget())
        else:
            self._unmount_all()

    def changed(self, *args):
        if self.enabled:
            self._mount_on(self.owner.ui.tabWidget.currentWidget())
        elif isValid(self.panel):
            self.panel.sync_context_pill()

    def forget(self, doc):
        if doc in self._mounted:
            self._unmount_all()

    def reset(self):
        self._unmount_all()
        self.enabled = False
        self.sessions = []
        self.active_session_id = None
        with QtCore.QSignalBlocker(self.button):
            self.button.setChecked(False)
        if isValid(self.panel):
            self.panel.rebuild_messages()

    def snapshot(self) -> dict:
        """Serialize AI chat sessions for .cur persistence (no images or credentials)."""
        from tailor.ai_access_page import SAVE_CHAT_KEY
        from tailor.app_preferences import preferences

        enabled_pref = preferences().store.value(SAVE_CHAT_KEY, True)
        if enabled_pref in (False, "false", "0", 0):
            return {}
        if not self.sessions:
            return {}
        cleaned_sessions = []
        for item in self.sessions[-30:]:
            msgs = []
            for m in item.get("messages", [])[-200:]:
                entry = {
                    "role": str(m.get("role", "assistant")),
                    "text": str(m.get("text", ""))[:16000],
                    "time": str(m.get("time", "")),
                    "graph": str(m.get("graph", "")),
                }
                if m.get("thought"):
                    entry["thought"] = str(m["thought"])[:8000]
                if m.get("tools"):
                    entry["tools"] = [
                        {
                            "title": str(t.get("title", ""))[:200],
                            "status": str(t.get("status", "done")),
                            "detail": str(t.get("detail", ""))[:500],
                        }
                        for t in m["tools"][:20]
                    ]
                msgs.append(entry)
            cleaned_sessions.append({
                "id": str(item.get("id", uuid4().hex[:16])),
                "title": str(item.get("title", "新对话"))[:120],
                "agent_id": str(item.get("agent_id", "")),
                "model": str(item.get("model", "")),
                "acp_session_id": str(item.get("acp_session_id", "")),
                "created_at": str(item.get("created_at", "")),
                "updated_at": str(item.get("updated_at", "")),
                "messages": msgs,
            })
        return {
            "version": 1,
            "active_session_id": self.active_session_id,
            "sessions": cleaned_sessions,
        }

    def restore(self, state: dict):
        """Restore saved AI chat sessions from .cur view_state without marking dirty."""
        if not isinstance(state, dict) or not state.get("sessions"):
            self.sessions = []
            self.active_session_id = None
        else:
            self.sessions = copy.deepcopy(state.get("sessions", []))
            active = state.get("active_session_id")
            if active and any(s.get("id") == active for s in self.sessions):
                self.active_session_id = active
            else:
                self.active_session_id = self.sessions[-1].get("id") if self.sessions else None
        if isValid(self.panel):
            self.panel.rebuild_messages()
