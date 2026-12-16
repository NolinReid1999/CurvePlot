"""Project switcher, colored documents and native title-toolbar history."""

from PySide6 import QtCore, QtGui, QtWidgets

from tailor.data_sheet import DataSheet
from tailor.document_tabs import DocumentTabBar


class ProjectControls(QtWidgets.QWidget):
    def sizeHint(self):
        # QTabWidget positions its corner from the hint, not the fixed height.
        size = super().sizeHint()
        size.setHeight(DocumentTabBar.ROW_HEIGHT)
        return size


class TabControls(QtCore.QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.connected = set()
        box = ProjectControls(owner.ui.tabWidget)
        box.setObjectName("projectControls")
        row = QtWidgets.QHBoxLayout(box)
        inset = DocumentTabBar.VERTICAL_INSET
        button_height = DocumentTabBar.ROW_HEIGHT - 2 * inset
        row.setContentsMargins(2, inset, 8, inset)
        row.setSpacing(4)
        self.new_project = QtWidgets.QToolButton(box)
        from tailor.ui_theme import action_icon

        self.new_project.setIcon(action_icon("plus", owner))
        self.new_project.setIconSize(
            QtCore.QSize(DocumentTabBar.ICON_SIZE, DocumentTabBar.ICON_SIZE)
        )
        self.new_project.setToolTip("新建项目")
        self.new_project.setAccessibleName("新建项目")
        self.new_project.setFixedSize(28, button_height)
        self.new_project.clicked.connect(owner.new_project)
        self.project_button = QtWidgets.QToolButton(box)
        self.project_button.setProperty("projectSelector", True)
        self.project_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.project_button.setToolTip("切换项目；菜单中可重命名当前项目")
        self.project_menu = QtWidgets.QMenu(self.project_button)
        self.project_menu.aboutToShow.connect(self.populate_projects)
        self.project_button.setMenu(self.project_menu)
        self.project_button.setFixedHeight(button_height)
        box.setFixedHeight(DocumentTabBar.ROW_HEIGHT)
        for button in (self.new_project, self.project_button):
            button.setFont(owner.ui.tabWidget.tabBar().label_font(selected=True))
        row.addWidget(self.new_project)
        row.addWidget(self.project_button)
        separator = QtWidgets.QFrame()
        separator.setFrameShape(QtWidgets.QFrame.VLine)
        separator.setFixedSize(1, 18)
        separator.setStyleSheet("background: #d7dee7; border: 0;")
        row.addSpacing(6)
        row.addWidget(separator)
        owner.ui.tabWidget.setCornerWidget(box, QtCore.Qt.TopLeftCorner)
        # The pane has a 1px top divider; keep the corner on the tab bar baseline.
        owner.ui.tabWidget.setStyleSheet(
            "QTabWidget::tab-bar { alignment: left; }"
            "QTabWidget::left-corner { subcontrol-origin: border;"
            " subcontrol-position: top left; position: absolute; top: -1px; left: 0px; }"
            "QTabWidget::right-corner { subcontrol-origin: border;"
            " subcontrol-position: top right; position: absolute; top: -1px; right: 0px; }"
        )
        # Keep the ordinary macOS title bar draggable. No expanded client area.
        from tailor.ui_theme import action_icon

        for title, method in (("撤销", "undo"), ("重做", "redo")):
            action = QtGui.QAction(action_icon(method, owner), title, owner)
            # The visible graph rail associates this action with its window.
            # Hidden graph rails do not conflict with the table/editor undo keys.
            action.setShortcut(QtGui.QKeySequence.Undo if method=="undo" else QtGui.QKeySequence.Redo)
            action.triggered.connect(
                lambda checked=False, method=method: self.replay(method)
            )
            setattr(self, method, action)
        self.counts = QtWidgets.QLabel(owner.ui.tabWidget)
        self.counts.setObjectName("documentCounts")
        self.counts.setAlignment(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignRight)
        self.counts.setFixedHeight(DocumentTabBar.ROW_HEIGHT)
        self.counts.setContentsMargins(8, 0, 10, 0)
        corner = ProjectControls(owner.ui.tabWidget)
        corner.setObjectName("projectControls")
        right = QtWidgets.QHBoxLayout(corner)
        corner.setFixedHeight(DocumentTabBar.ROW_HEIGHT)
        right.setContentsMargins(0, inset, 6, inset)
        right.setAlignment(QtCore.Qt.AlignVCenter)
        right.setSpacing(5)
        self.counts.setFixedHeight(button_height)
        right.addWidget(self.counts)
        window_button = QtWidgets.QToolButton(corner)
        window_button.setIcon(action_icon("panels-top-left", owner))
        window_button.setText("窗口")
        window_button.setIconSize(QtCore.QSize(DocumentTabBar.ICON_SIZE, DocumentTabBar.ICON_SIZE))
        window_button.setFixedHeight(button_height)
        window_button.setFont(owner.ui.tabWidget.tabBar().label_font(selected=True))
        window_button.setStyleSheet(
            "QToolButton {padding:0 8px;border:1px solid #bfc9d6;border-radius:5px;background:transparent;} QToolButton:checked {background:#e5dcf7;border-color:#9466c7;color:#7045a1;}"
        )
        window_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        right.addWidget(window_button)

        from tailor.settings_ai_icon import ai_icon
        ai_button = QtWidgets.QToolButton(corner)
        ai_button.setObjectName("aiModeToggleButton")
        ai_button.setText("AI")
        ai_button.setIconSize(QtCore.QSize(DocumentTabBar.ICON_SIZE, DocumentTabBar.ICON_SIZE))
        ai_button.setFixedHeight(button_height)
        ai_button.setFont(owner.ui.tabWidget.tabBar().label_font(selected=True))
        ai_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        right.addWidget(ai_button)
        self.window_button = window_button
        self.ai_button = ai_button

        def _sync_corner_theme():
            from shiboken6 import isValid
            from tailor.appearance import manager as _mgr

            if not isValid(ai_button) or not isValid(window_button):
                return
            is_dark = _mgr().dark()
            border = "#4a5568" if is_dark else "#bfc9d6"
            ai_bg, ai_bd, ai_fg = ("#122a43", "#59a5f1", "#70b4ff") if is_dark else ("#e4edf9", "#448ad5", "#246fc2")
            win_bg, win_bd, win_fg = ("#261938", "#9466c7", "#c9a7f5") if is_dark else ("#e5dcf7", "#9466c7", "#7045a1")
            ai_button.setIcon(ai_icon(ai_fg, "D"))
            ai_button.setStyleSheet(
                f"QToolButton {{padding:0 9px;border:1px solid {border};border-radius:5px;background:transparent;}} "
                f"QToolButton:checked {{background:{ai_bg};border-color:{ai_bd};color:{ai_fg};}}"
            )
            window_button.setStyleSheet(
                f"QToolButton {{padding:0 8px;border:1px solid {border};border-radius:5px;background:transparent;}} "
                f"QToolButton:checked {{background:{win_bg};border-color:{win_bd};color:{win_fg};}}"
            )

        from tailor.appearance import manager as _app_mgr

        _app_mgr().changed.connect(_sync_corner_theme)
        owner.destroyed.connect(lambda *_: _app_mgr().changed.disconnect(_sync_corner_theme) if hasattr(_app_mgr(), "changed") else None)
        _sync_corner_theme()

        owner.ui.tabWidget.setCornerWidget(corner, QtCore.Qt.TopRightCorner)
        from tailor.window_mode import WindowMode
        from tailor.ai_mode import AiMode

        owner.window_mode = WindowMode(owner, window_button)
        owner.ai_mode = AiMode(owner, ai_button)
        self.count_timer = QtCore.QTimer(self)
        self.count_timer.setInterval(500)
        self.count_timer.timeout.connect(self.refresh_counts)
        self.count_timer.start()
        self.refresh()
        from tailor.document_names import install

        install(owner)
        # These corners can be built while the system is dark, then first
        # displayed after the user selects light. Keep the cached palette's
        # construction mode so the existing Show refresh repolishes it.
        from tailor.appearance import manager
        dark=manager().dark()
        for group in (box,corner):
            for widget in [group,*group.findChildren(QtWidgets.QWidget)]:
                if getattr(widget,'_curve_app_dark',None) is None:widget._curve_app_dark=dark

    def populate_projects(self):
        self.project_menu.clear()
        for window in self.owner.projects.windows:
            if getattr(window, "_background_restore_active", False):
                continue
            action = self.project_menu.addAction(
                window.project_name + (" *" if window._is_dirty else "")
            )
            action.setCheckable(True)
            action.setChecked(window is self.owner)
            action.triggered.connect(
                lambda checked=False, window=window: self.owner.projects.activate(
                    window
                )
            )
        self.project_menu.addSeparator()
        self.project_menu.addAction("重命名当前项目…", self.rename_project)
        self.project_menu.addAction("关闭当前项目", self.owner.close)

    def rename_project(self):
        name, accepted = QtWidgets.QInputDialog.getText(
            self.owner, "重命名项目", "项目名称", text=self.owner.project_name
        )
        if accepted and name.strip():
            from tailor.document_names import rename
            sheets = self.owner.get_data_sheets()
            if sheets:
                rename(self.owner, sheets[0], name.strip())

    def refresh_project_name(self):
        for sheet in self.owner.get_data_sheets():
            sheet.name = self.owner.project_name
        title = self.owner.project_name + (" *" if self.owner._is_dirty else "")
        if self.project_button.text() != title:
            self.project_button.setText(title)

    def sheet(self):
        tab = self.owner.ui.tabWidget.currentWidget()
        tab = getattr(tab, "_active_document", None) or tab
        if hasattr(tab, "result_kind"):
            tab = tab.tabs.currentWidget()
        if isinstance(tab, DataSheet):
            return tab
        sheet = getattr(tab, "data_sheet", None)
        if sheet is not None:
            return sheet
        sources = getattr(getattr(tab, "model", None), "_plots", {})
        if sources:
            return next(iter(sources)).data_sheet
        sheets = self.owner.get_data_sheets()
        return sheets[0] if len(sheets) == 1 else None

    def annotation_history(self):
        # Every document edit, including annotations, uses the source sheet's
        # chronological Edit history. A selected graph page must not steal Undo.
        return None

    def replay(self, method):
        history = self.annotation_history()
        if history is not None:
            getattr(history, method)()
            return
        sheet = self.sheet()
        if sheet is not None:
            getattr(sheet.model, method)()

    def refresh(self, *args):
        from tailor.document_names import sync

        sync(self.owner)
        tabs = self.owner.ui.tabWidget
        bar = tabs.tabBar()
        for index in range(tabs.count()):
            tab = tabs.widget(index)
            if not tabs.tabIcon(index).isNull():
                tabs.setTabIcon(index, QtGui.QIcon())
            if tabs.tabText(index) != tab.name:
                tabs.setTabText(index, tab.name)
            if tabs.tabToolTip(index) != tab.name:
                tabs.setTabToolTip(index, tab.name)
            if (
                isinstance(tab, DataSheet) and getattr(tab, "_default_sheet", False)
            ) or hasattr(tab, "result_kind"):
                button = bar.tabButton(index, QtWidgets.QTabBar.RightSide)
                if button is not None:
                    button.hide()
                    bar.setTabButton(index, QtWidgets.QTabBar.RightSide, None)
                    button.deleteLater()
            kind = "sheet" if isinstance(tab, DataSheet) else getattr(tab, "document_kind", "plot")
            if bar.tabData(index) != kind:
                bar.setTabData(index, kind)
            if isinstance(tab, DataSheet) and id(tab) not in self.connected:
                self.connected.add(id(tab))
                tab.model.historyChanged.connect(self.refresh_history)
                key = id(tab)
                tab.destroyed.connect(
                    lambda obj=None, key=key: self.connected.discard(key)
                )
        self.refresh_history()
        self.refresh_project_name()
        current = tabs.currentWidget()
        rail = getattr(current, "quick_actions", None)
        if rail is not None:
            rail.sync()
        self.refresh_counts()
        self.owner.window_mode.changed()
        if hasattr(self.owner, "ai_mode"):
            self.owner.ai_mode.changed()
        bar.update()

    def refresh_history(self, *args):
        sheet = self.sheet()
        history = self.annotation_history()
        self.undo.setEnabled(
            history.canUndo()
            if history is not None
            else sheet is not None and sheet.model.can_undo
        )
        self.redo.setEnabled(
            history.canRedo()
            if history is not None
            else sheet is not None and sheet.model.can_redo
        )
        model = sheet.model if history is None and sheet is not None else None
        for action, label, direction in ((self.undo, "撤销", -1), (self.redo, "重做", 1)):
            label_scope = "当前图形标注" if history is not None else "当前工作表及其图形"
            tip = f"{label}（{label_scope}）"
            if model is not None:
                index = model._cursor - 1 if direction == -1 else model._cursor
                count = model._cursor if direction == -1 else len(model._history) - model._cursor
                if count:
                    tip = f"{label}「{model._history[index].label}」（{count} 步）"
            if action.toolTip() != tip:
                action.setToolTip(tip)

    def refresh_counts(self):
        tab = self.owner.ui.tabWidget.currentWidget()
        tab = getattr(tab, "_active_document", tab)
        if hasattr(tab, "result_kind"):
            tab = tab.tabs.currentWidget()
        points, curves = 0, 0
        if isinstance(tab, DataSheet):
            points = tab.model.rowCount()
        elif hasattr(tab, "_series"):
            for source, series in tab._series.items():
                info = tab.model._plots.get(source)
                if info is not None and info.visible:
                    data = series["data"].xData
                    points += getattr(series['data'],'_curve_source_count',0 if data is None else len(data))
                    curves += 1
        elif getattr(tab, "document_kind", "") == "fit":
            points = tab.record["statistics"]["ndata"]
            curves = 1
        elif hasattr(getattr(tab, "plot", None), "xData"):
            data = tab.plot.xData
            points = getattr(tab.plot,'_curve_source_count',0 if data is None else len(data))
            curves = int(points > 0 and tab.curve_style.visible)
            points = points if curves else 0
        self.counts.setText(f"{points:,} 点 · {curves} 条曲线")
        tabs=self.owner.ui.tabWidget;bar=tabs.tabBar()
        left=tabs.cornerWidget(QtCore.Qt.TopLeftCorner)
        right=tabs.cornerWidget(QtCore.Qt.TopRightCorner)
        needed=sum(bar.tabSizeHint(i).width() for i in range(bar.count()))
        available=tabs.width()-(left.sizeHint().width() if left else 0)-150
        visible=needed+self.counts.sizeHint().width()<available
        if self.counts.isVisible()!=visible:self.counts.setVisible(visible)
        if hasattr(bar,'refresh_arrows'):bar.refresh_arrows()
        self.counts.setToolTip(
            "表格：数据行数；图形：显示曲线的源点数（未降采样），不含拟合线。"
        )
