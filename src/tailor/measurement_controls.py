"""Reference objects and fit measurements on the native plot canvas."""

import copy
import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from tailor.color_palette import ColorPalette
from tailor.curve_style import CurveStyle
from tailor.element_button_group import ElementButtons
from tailor.fold_panel import FoldPanel, normalize_control_heights, stack
from tailor.graph_controls import row
from tailor.graph_presentation import display, physical
from tailor.measurement_values import LEVELS, db_axis, fit_kind, number, peak_widths
from tailor.text_style_controls import record_view_edit
from tailor.ui_theme import action_icon

ALL = "__all__"
REFERENCE_WIDTH = 5
POINT_SIZE = 10
PREVIOUS_POINT_SIZE = 18
POINT_NUMBER_INCREASE = 4
LABEL_SIZE = 14
SNAP_COLOR = "#f0a329"
REFERENCE_COLOR = "#346eac"
REFERENCE_STYLES = ("point", "line", "point_x", "point_y", "line_distance")
STYLE_NAMES = {
    "point": "参考点", "line": "参考线", "point_x": "水平间距", "point_y": "竖直间距",
    "line_distance": "参考线间距", "fit_width": "线宽", "fit_text": "拟合测量文字",
}


def field(text):
    label = QtWidgets.QLabel(text)
    label.setFixedWidth(label.fontMetrics().horizontalAdvance("目标参考") + 4)
    return label


def measurement_combo():
    box = QtWidgets.QComboBox()
    box.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    box.setMinimumWidth(0)
    return box


def aligned_row(*controls, stretches):
    widget = row(*controls)
    for i, stretch in enumerate(stretches):
        widget.layout().setStretch(i, stretch)
    return widget


class ReferenceButtons(ElementButtons):
    def __init__(self, page, kind):
        self.page, self.kind = page, kind
        super().__init__(page.plot, scope="measurement:" + kind, add=lambda: page.arm(kind))

    def command_target(self):
        selected = self.page.selected
        return self.doc, ("measurement", selected) if selected and selected[0] == self.kind else None

    def command(self, name):
        selected = self.page.selected
        if selected and selected[0] == self.kind:
            self.page.change_reference(*selected, delete=name == "remove", visible=False)

    def sync(self):
        add = self.buttons["add"]
        active = self.page.armed == self.kind
        add.setIcon(action_icon("close" if active else "plus", add, "#d34b48" if active else "#35945b"))
        add.setToolTip("停止添加" if active else "新增参考")
        add.setAccessibleName(add.toolTip())
        add.setEnabled(active or self.page.can_add(self.kind))
        _, target = self.command_target()
        for key in ("hide", "delete"):
            self.buttons[key].setEnabled(target is not None)


def fill(combo, choices, selected):
    entries = list(choices)
    with QtCore.QSignalBlocker(combo):
        if entries != [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]:
            combo.clear()
            for title, key in entries:
                combo.addItem(title, key)
        combo.setCurrentIndex(max(0, combo.findData(selected)))


def toggle(label, callback):
    button = QtWidgets.QPushButton(label)
    button.setCheckable(True)
    button.clicked.connect(callback)
    return button


class Measurements(FoldPanel):
    changed = QtCore.Signal()

    def __init__(self, plot, *, deferred=False):
        super().__init__(plot)
        self._build_steps = self._build(plot)
        if not deferred:
            for _ in self._build_steps:
                pass

    def _build(self, plot):
        self.plot = plot
        self.view = plot.ui.plot_widget
        self.base = self.view.getViewBox()
        self.selected = self.armed = self.line_kind = self.drag = None
        self._added_press = self._style_press = False
        self.items, self.hits = [], []
        self.display_labels = {}
        self.selection_items = []
        self.entries = {}
        self.fit_rows = {}
        self.direction = {"point": "x", "line": "x"}
        self.object = measurement_combo()
        self.object.setToolTip("选择吸附对象。竖直间距是两点的 Y 值差；吸附到拟合线时使用图上的采样点。")
        self.object.activated.connect(lambda _: self.option("object", self.object.currentData()))
        self.reference_color = ColorPalette("measurement-reference")
        self.reference_color.changed.connect(self.set_reference_color)
        self.snap_color = ColorPalette("measurement-snap")
        self.snap_color.changed.connect(lambda value: self.option("snap_color", value or SNAP_COLOR))
        self.snap_color_label = field("吸附颜色")
        self.snap_color_effect = QtWidgets.QGraphicsOpacityEffect(self.snap_color, opacity=.48)
        self.snap_color.setGraphicsEffect(self.snap_color_effect)
        self.sync_colors()
        normalize_control_heights(self.pin_header(
            row(field("对象"), self.object), row(field("参考颜色"), self.reference_color),
            row(self.snap_color_label, self.snap_color),
        ))
        self.distance_drag = None
        self.groups = {}
        for kind in ("point", "line"):
            self.groups[kind] = self.build_reference(kind)
            yield
        self.build_fit()
        yield
        self.timer = QtCore.QTimer(self, interval=180)
        self.timer.timeout.connect(self.poll)
        self.view.viewport().installEventFilter(self)
        plot.property_tabs.currentChanged.connect(self.page_changed)
        self.base.sigRangeChanged.connect(self.redraw)
        self.base.sigResized.connect(self.redraw)
        from tailor.appearance import manager
        manager().changed.connect(self.redraw)
        for box in (plot.presentation.top_box, plot.presentation.right_box, plot.presentation.top_right_box):
            if box is not None:
                box.sigRangeChanged.connect(self.redraw)

    @property
    def state(self):
        return self.plot.presentation.extra_settings.get("measurements", {})

    def update_state(self, label, callback):
        before = copy.deepcopy(self.state)
        after = copy.deepcopy(before)
        callback(after)
        if after != before:
            self.timer.start()
            self.restore(after)
            record_view_edit(self.plot, label, before, after,
                             lambda plot, state: plot.measurements.restore_history(state))

    def restore(self, state):
        self.plot.presentation.extra_settings["measurements"] = copy.deepcopy(state)
        if self.selected and not self.record(*self.selected, visible=True):
            self.selected = None
        self.plot.main_window.mark_project_dirty()
        self.refresh()
        self.changed.emit()

    def restore_history(self, state):
        self.restore(state)
        preferences = self.plot.preferences
        kind, key = preferences.curve_target
        if preferences.preference_mode() == "curve" and kind == "measurement":
            preferences.curve_editor.load(self.curve_style(key))
        if preferences.preference_mode() == "font" and preferences.editor is getattr(self, "text_editor", None):
            self.load_text_style(self.text_target)

    def option(self, key, value):
        if key == "object":
            self._followed_object = None
            if self.state.get(key) == value:
                self.refresh(force=True)
                return
        self.update_state("计算 · 设置", lambda state: state.update({key: value}))

    def build_reference(self, kind):
        buttons = ReferenceButtons(self, kind)
        style = self.style_button(lambda: self.edit_style(kind))
        snap = toggle("吸附", lambda value: self.option(kind + "_snap", value))
        first, second = measurement_combo(), measurement_combo()
        first.activated.connect(lambda _: self.choose_pair(kind, 0, first.currentData()))
        second.activated.connect(lambda _: self.choose_pair(kind, 1, second.currentData()))
        numbering = toggle("编号", lambda value: self.option(kind + "_number", value))
        numbering.setFixedWidth(52)
        coefficient, help_button = self.coefficient(lambda value: self.set_scale(kind, value))
        results = [QtWidgets.QLabel(), QtWidgets.QLabel()]
        directions = {}
        actions = aligned_row(buttons, row(style, snap), stretches=(1, 1))
        pair = row(field("目标参考"), first, second, numbering)
        lines = [actions, pair]
        if kind == "point":
            fields = []
            for axis, title in (("x", "水平间距"), ("y", "竖直间距")):
                button = toggle(title, lambda checked, axis=axis: self.select_direction(axis))
                icon = QtWidgets.QToolButton()
                icon.setIcon(action_icon("measure_hide_" + axis, icon, "#8655b2"))
                icon.setToolTip("显示或隐藏图上的" + title)
                icon.setAccessibleName(icon.toolTip())
                icon.setFixedWidth(34)
                icon.setCheckable(True)
                icon.clicked.connect(lambda checked, axis=axis: self.option("show_" + axis, not checked))
                directions[axis] = button, icon
                fields.extend([button, icon])
            lines.append(aligned_row(row(*fields[:2]), row(*fields[2:]), stretches=(1, 1)))
        coefficient_row = row(field("换算系数"), coefficient, help_button)
        lines += [coefficient_row, *results]
        self.add_section("点参考" if kind == "point" else "线参考", stack(*lines), True)
        return dict(buttons=buttons, snap=snap, first=first, second=second, numbering=numbering,
                    coefficient=coefficient, results=results, directions=directions,
                    actions=actions, pair_row=pair, coefficient_row=coefficient_row, style_button=style)

    def build_fit(self):
        self.fit = measurement_combo()
        self.fit.activated.connect(lambda _: self.select_fit(self.fit.currentData()))
        self.level = measurement_combo()
        for value in LEVELS:
            self.level.addItem(f"−{value} dB", value)
        self.level.activated.connect(lambda _: self.option("level", self.level.currentData()))
        self.level_row = row(field("宽度类型"), self.level)
        self.peak_button = QtWidgets.QToolButton()
        self.peak_button.setText("选择峰")
        self.peak_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.peaks = QtWidgets.QMenu(self.peak_button)
        self.peaks.aboutToShow.connect(self.fill_peaks)
        self.peaks.installEventFilter(self)
        self.peak_button.setMenu(self.peaks)
        self.peak_row = row(field("峰选择"), self.peak_button)
        self.fit_coefficient, help_button = self.coefficient(lambda value: self.option("fit_scale", value))
        self.fit_scale_row = row(field("换算系数"), self.fit_coefficient, help_button)
        self.fit_results = [QtWidgets.QLabel() for _ in range(3)]
        for label in self.fit_results:
            label.setWordWrap(True)
        self.add_section("线宽／斜率计算", stack(row(field("选择拟合"), self.fit), self.peak_row,
                         self.level_row, self.fit_scale_row, *self.fit_results), True)
        for widget in (self.level_row, self.peak_row, self.fit_scale_row):
            widget.hide()

    def coefficient(self, setter):
        field = QtWidgets.QLineEdit("1")
        field.setValidator(QtGui.QDoubleValidator(field))
        field.validator().setLocale(QtCore.QLocale.c())
        def commit():
            try:
                value = float(field.text())
                if not math.isfinite(value) or value <= 0:
                    raise ValueError()
            except ValueError:
                self.refresh(force=True)
                return
            setter(value)
        field.editingFinished.connect(commit)
        from tailor.popup_controls import HelpPopup
        popup = HelpPopup(self)
        popup.label.setText("换算间距 = 原始间距 × 换算系数。例如轴单位是秒，系数填 1000，结果为毫秒。")
        button = QtWidgets.QToolButton()
        button.setText("?")
        button.setFixedWidth(52)
        button.setToolTip("换算系数说明")
        button.clicked.connect(lambda: popup.open_at(button))
        return field, button

    def style_button(self, callback):
        from tailor.preference_pages import preference_button
        button = preference_button("curve")
        button.setText("")
        button.setFixedWidth(34)
        button.setToolTip("线条偏好")
        button.clicked.connect(callback)
        return button

    def records(self, kind):
        return self.state.get(kind, [])

    def record(self, kind, key, visible=False):
        return next((r for r in self.records(kind) if r["id"] == key
                     and (r["visible"] or not visible)), None)

    def can_add(self, kind):
        return len(self.records(kind)) < 9 and self.target_axes() is not None

    def caption(self, kind, r):
        title = "点" if kind == "point" else "水平线" if r["direction"] == "h" else "竖直线"
        return f"{title} {r['id']}"

    def hidden(self, kind):
        return [(self.caption(kind, r), lambda key=r["id"]: self.change_reference(kind, key, visible=True))
                for r in self.records(kind) if not r["visible"]]

    def change_reference(self, kind, key, delete=False, visible=True):
        def change(state):
            if delete:
                state[kind] = [r for r in state[kind] if r["id"] != key]
                state[kind + "_pair"] = [None if v == key else v for v in self.pair(kind)]
            else:
                next(r for r in state[kind] if r["id"] == key)["visible"] = visible
                if not visible:
                    state[kind + "_pair"] = [None if v == key else v for v in self.pair(kind)]
        self.update_state("删除参考" if delete else "显示参考" if visible else "隐藏参考", change)

    def pair(self, kind):
        return self.state.get(kind + "_pair", [None, None])

    def choose_pair(self, kind, slot, value):
        pair = list(self.pair(kind))
        pair[slot] = value
        a, b = (self.record(kind, key, True) for key in pair)
        if a and b and (a["id"] == b["id"] or a["axes"] != b["axes"] or a.get("direction") != b.get("direction")):
            pair[1-slot] = None
        self.option(kind + "_pair", pair)

    def select_direction(self, axis):
        self.direction["point"] = axis
        self.refresh(force=True)

    def scale_axis(self, kind):
        first = next((r for key in self.pair(kind) if (r := self.record(kind, key, True))), None)
        return ("y" if first["direction"] == "h" else "x") if kind == "line" and first else self.direction[kind]

    def scale(self, kind, axis):
        return self.state.get(kind + "_scale", {}).get(axis, 1.0)

    def set_scale(self, kind, value):
        axis = self.scale_axis(kind)
        self.update_state("修改换算系数", lambda s: s.setdefault(kind + "_scale", {}).update({axis: value}))

    def shared_snap_color(self):
        return self.state.get("snap_color", self.state.get("point_snap_color", self.state.get("line_snap_color", SNAP_COLOR)))

    def set_reference_color(self, color):
        color = color or REFERENCE_COLOR

        def change(state):
            styles = state.setdefault("styles", {})
            for key in REFERENCE_STYLES:
                styles.setdefault(key, {})["color"] = color

        self.update_state("参考颜色", change)

    def sync_colors(self):
        enabled = any(self.state.get(kind + "_snap", False) for kind in ("point", "line"))
        self.snap_color.setEnabled(enabled)
        self.snap_color_label.setEnabled(enabled)
        self.snap_color_effect.setEnabled(not enabled)
        self.snap_color.set_value(self.shared_snap_color())
        colors = {self.style(key)["color"] for key in REFERENCE_STYLES}
        self.reference_color.set_value(next(iter(colors)) if len(colors) == 1 else "")

    def style(self, key):
        return {"color": REFERENCE_COLOR, "size": POINT_SIZE if key == "point" else LABEL_SIZE, "width": REFERENCE_WIDTH,
                **self.state.get("styles", {}).get(key, {})}

    def edit_style(self, key):
        preferences = self.plot.preferences
        if not key.endswith("_text"):
            preferences.open_group_curve("measurement", key)
            return
        from tailor.object_text_editor import ObjectTextEditor
        if not hasattr(self, "text_editor"):
            self.text_editor = ObjectTextEditor(preferences.parking)
            self.text_editor.changed.connect(self.apply_text_style)
        self.text_target = key
        self.load_text_style(key)
        preferences.open_font(self.text_editor, self.style_name(key))
        self.text_editor.content.setEnabled(False)
        for control in (self.text_editor.align, self.text_editor.spacing,
                        self.text_editor.has_background, self.text_editor.background,
                        self.text_editor.background_palette, self.text_editor.clear,
                        self.text_editor.overline, self.text_editor.wave, self.text_editor.dot,
                        self.text_editor.greek, self.text_editor.super_button, self.text_editor.sub_button):
            control.setEnabled(False)

    def load_text_style(self, key):
        spec = {"family": "sans-serif", **self.style(key)}
        self.text_editor.load(spec, self.display_labels.get(key, ""))
        self.text_editor.content.setEnabled(False)

    def style_name(self, key):
        name = STYLE_NAMES.get(key)
        return name if name else STYLE_NAMES[key.removesuffix("_text")] + "文字"

    def set_style(self, key, changes):
        self.update_state("参考样式", lambda state: state.setdefault("styles", {}).setdefault(key, {}).update(changes))

    def curve_style(self, key):
        spec = self.style(key)
        return CurveStyle(mode="scatter" if key == "point" else "line",
                          color=spec["color"], line_width=self.stroke_width(key, spec), marker_size=spec["size"],
                          line_style=spec.get("pattern", "solid" if key == "line" else "dash"),
                          opacity=spec.get("opacity", 1.0))

    def stroke_width(self, key, style):
        return REFERENCE_WIDTH if key == "point" else style["width"]

    def apply_curve_style(self, key, changes):
        fields = {"color": "color", **({"marker_size": "size"} if key == "point" else
                  {"line_width": "width", "line_style": "pattern", "opacity": "opacity"})}
        values = {target: changes[source] for source, target in fields.items() if source in changes}
        if values:
            self.set_style(key, values)

    def apply_text_style(self):
        spec = self.text_editor.spec()
        self.set_style(self.text_target, {key: spec[key] for key in
                       ("family", "size", "color", "bold", "italic", "underline")})

    def axes_for(self, source):
        p = self.plot.presentation
        if p.multi:
            info = self.plot.model.get_plot_info(source)
            if info is None:
                return None
            return ["top" if info.x_axis == "top" else "x", "right" if info.axis == "right" else "y"]
        return ["top" if p.single_sides["x"] == "top" else "x",
                "right" if p.single_sides["y"] == "right" else "y"]

    def catalog(self):
        from tailor.choice_catalog import sorted_sources, fit_entries
        entries = {}
        for source in sorted_sources(self.plot):
            from tailor.column_titles import display as column_title
            key = f"plot:{source.id}:data" if self.plot.presentation.multi else "data"
            entries[key] = source, None, column_title(source.data_sheet.model, source.model.y_col)
        self.fit_rows = {}
        for source, record, title in fit_entries(self.plot):
            key = f"fit:{source.id}:{record['id']}"
            entries[key] = source, record, title
            if fit_kind(record):
                self.fit_rows[key] = (source, record, title)
        return entries

    def available_entries(self):
        # Undo removes the sources before the next turn refreshes the choices.
        if not self.plot.presentation.multi:
            return self.entries
        return {key: entry for key, entry in self.entries.items()
                if self.plot.model.uses_plot(entry[0])}

    def selected_object(self, entries=None):
        if entries is None:
            entries = self.available_entries()
        axes = {tuple(self.axes_for(entry[0])) for entry in entries.values()}
        available = bool(entries) and len(axes) == 1
        followed = getattr(self, "_followed_object", None)
        key = followed if followed in entries else self.state.get("object", ALL if available else None)
        return key if key in entries or (key == ALL and available) else None

    def target_axes(self):
        entries = self.available_entries()
        key = self.selected_object(entries)
        if key == ALL:
            return self.axes_for(next(iter(entries.values()))[0])
        return self.axes_for(entries[key][0]) if key else None

    def box(self, axes):
        p = self.plot.presentation
        if p.multi:
            if axes[0] == "top":
                return p.top_right_box if axes[1] == "right" else p.top_box
            if axes[1] == "right":
                return p.right_box
        return self.base

    def fit_snap_samples(self, source, record):
        """Use the visible fit samples, including the graph's chosen draw span."""
        if (source.active_fit_id == record["id"] and
                getattr(source, "_variant_fit_result", None) is None):
            item = (self.plot._series.get(source, {}).get("fit") if self.plot.presentation.multi
                    else self.plot.fit_plot)
            if item is not None and item.isVisible():
                x, y = item.getOriginalDataset()
                if x is not None and len(x):
                    return x, y
        return tuple(map(np.asarray, (record["curve_x"], record["curve_y"])))

    def from_scene(self, axes, scene, snap):
        box = self.box(axes)
        point = box.mapSceneToView(scene)
        p = self.plot.presentation
        values = [float(physical(value, p.axes[axis])) for value, axis in zip((point.x(), point.y()), axes)]
        if not snap or axes != self.target_axes():
            return values, None
        entries = self.available_entries()
        key = self.selected_object(entries)
        chosen = entries.items() if key == ALL else [(key, entries[key])]
        px, py = box.viewPixelSize()
        if not px or not py:
            return values, None
        best = math.inf
        snapped = None
        for _, (source, record, _) in chosen:
            if record:
                x, y = self.fit_snap_samples(source, record)
            else:
                frame = source.model._get_data_as_dataframe()
                x, y = frame.x.to_numpy(), frame.y.to_numpy()
            if not len(x):
                continue
            xx, yy = [display(data, p.axes[axis]) for data, axis in zip((x, y), axes)]
            with np.errstate(over="ignore", invalid="ignore"):
                distance = ((xx-point.x())/px)**2 + ((yy-point.y())/py)**2
            distance[~np.isfinite(distance)] = np.inf
            index = int(np.argmin(distance))
            if distance[index] < best:
                best = distance[index]
                snapped = [float(x[index]), float(y[index])]
        return (snapped, snapped) if snapped is not None else (values, None)

    def scene_point(self, axes, values):
        data = [float(display(v, self.plot.presentation.axes[k])) for v, k in zip(values, axes)]
        if all(math.isfinite(v) for v in data):
            return self.box(axes).mapViewToScene(QtCore.QPointF(*data))
        return None

    def select(self, selection):
        if self.selected == selection:
            return
        self.selected = selection
        if selection:
            self.plot.curve_selection.clear()
            self.plot.annotations.select(None)
            self.plot.text_selection.select(None)
            self.plot.extras.collection.select(None)
        for group in self.groups.values():
            group["buttons"].sync()
        self.redraw()
        self.changed.emit()

    def arm(self, kind):
        if self.armed:
            self.stop()
            return
        if not self.can_add(kind):
            return
        if kind == "line":
            menu = QtWidgets.QMenu(self)
            menu.addAction("水平参考线", lambda: self.start(kind, "h"))
            menu.addAction("竖直参考线", lambda: self.start(kind, "v"))
            self.groups[kind]["buttons"].popup(menu)
        else:
            self.start(kind)

    def start(self, kind, direction=None):
        self.armed, self.line_kind = kind, direction
        self.view.viewport().setCursor(QtCore.Qt.CrossCursor)
        app = QtWidgets.QApplication.instance()
        app.installEventFilter(self)
        for group in self.groups.values():
            group["buttons"].sync()

    def page_changed(self):
        if self.plot.property_tabs.currentWidget() is not self:
            self.stop()
        else:
            self.refresh(force=True)
            self.timer.start()

    def stop(self):
        if not self.armed:
            return
        self.armed = None
        self.view.viewport().unsetCursor()
        QtWidgets.QApplication.instance().removeEventFilter(self)
        for group in self.groups.values():
            group["buttons"].sync()

    def add_at(self, kind, scene):
        axes = self.target_axes()
        if axes is None or not self.can_add(kind):
            self.stop()
            return
        value, snapped = self.from_scene(axes, scene, self.state.get(kind + "_snap"))
        if not all(math.isfinite(v) for v in value):
            return
        used = {r["id"] for r in self.records(kind)}
        key = next(n for n in range(1, 10) if n not in used)
        record = dict(id=key, axes=axes, value=value, visible=True, snapped=snapped,
                      direction=self.line_kind if kind == "line" else None)
        def add_reference(state):
            entries = state.setdefault(kind, [])
            entries.append(record)
            pair_key = kind + "_pair"
            pair = state.get(pair_key, [None, None])
            if all(value is not None for value in pair):
                return
            available = [item for item in entries if item["visible"]]
            for first, second in ((a, b) for i, a in enumerate(available) for b in available[i + 1:]):
                ids = [first["id"], second["id"]]
                if (first["axes"] != second["axes"] or first["direction"] != second["direction"]
                        or any(value is not None and value not in ids for value in pair)):
                    continue
                if any(value is not None and value != ids[slot] for slot, value in enumerate(pair)):
                    ids.reverse()
                state[pair_key] = ids
                break

        self.update_state("新增参考", add_reference)
        self.select((kind, key))
        if len(self.records(kind)) == 9:
            self.stop()

    def move(self, kind, key, scene):
        rec = self.record(kind, key, True)
        if rec is None:
            return
        position, snapped = self.from_scene(rec["axes"], scene, self.state.get(kind + "_snap"))
        self.store_position(kind, key, rec, position, snapped)

    def set_value(self, kind, key, position):
        rec = self.record(kind, key, True)
        if rec is None or not all(math.isfinite(v) for v in position):
            return
        scene = self.scene_point(rec["axes"], position)
        if scene is None:
            return
        snapped = None
        if self.state.get(kind + "_snap"):
            position, snapped = self.from_scene(rec["axes"], scene, True)
        self.store_position(kind, key, rec, position, snapped)

    def store_position(self, kind, key, rec, position, snapped):
        if not all(math.isfinite(v) for v in position):
            return
        position = list(position)
        if kind == "line":
            unchanged = 0 if rec["direction"] == "h" else 1
            position[unchanged] = rec["value"][unchanged]
        self.update_state("移动参考", lambda s: next(r for r in s[kind] if r["id"] == key).update(
            value=position, snapped=snapped))

    def eventFilter(self, watched, event):
        from shiboken6 import isValid
        if not isValid(self.view) or getattr(self.plot, "_graph_disposed", False):
            return False
        kind = event.type()
        viewport = self.view.viewport()
        if watched is self.peaks and kind == QtCore.QEvent.MouseButtonRelease:
            action = self.peaks.actionAt(event.position().toPoint())
            if action and action.isCheckable():
                action.toggle()
                return True
        if self.armed:
            if kind == QtCore.QEvent.KeyPress and event.key() == QtCore.Qt.Key_Escape:
                self.stop()
                return True
            if kind == QtCore.QEvent.MouseButtonPress and isinstance(watched, QtWidgets.QWidget):
                add = self.groups[self.armed]["buttons"].buttons["add"]
                if watched is not viewport and watched is not add:
                    position = viewport.mapFromGlobal(event.globalPosition().toPoint())
                    if not viewport.rect().contains(position):
                        self.stop()
        if watched is not viewport or kind not in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease,
                                                    QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonDblClick):
            return False
        scene = self.view.mapToScene(event.position().toPoint())
        if self.distance_drag and kind in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonRelease):
            axis, original, _, start = self.distance_drag
            local = self.base.mapFromScene(scene)
            bounds = self.base.boundingRect()
            delta = (local.x() - start.x()) / max(1, bounds.width()) if axis == "y" else (local.y() - start.y()) / max(1, bounds.height())
            value = min(.97, max(.03, original + delta))
            if kind == QtCore.QEvent.MouseButtonRelease:
                self.distance_drag = None
                if abs(delta) > .002:
                    self.update_state("移动参考线间距", lambda state: state.setdefault("line_distance_position", {}).update({axis: value}))
            else:
                self.distance_drag = axis, original, value, start
            self.redraw()
            return True
        if kind == QtCore.QEvent.MouseMove and self.drag:
            reference, key, _ = self.drag
            record = self.record(reference, key, visible=True)
            if record is None:
                self.drag = None
            else:
                position, snapped = self.from_scene(record["axes"], scene, self.state.get(reference + "_snap"))
                if all(math.isfinite(v) for v in position):
                    self.drag = reference, key, (position, snapped)
                    self.redraw()
            return True
        if kind == QtCore.QEvent.MouseButtonRelease and self.drag and event.button() == QtCore.Qt.LeftButton:
            reference, key, previous = self.drag
            self.drag = None
            if previous is not None:
                self.move(reference, key, scene)
            self.redraw()
            return True
        if kind == QtCore.QEvent.MouseButtonRelease and (self.armed or self._added_press or self._style_press):
            self._added_press = self._style_press = False
            return True
        if kind not in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonDblClick) or event.button() != QtCore.Qt.LeftButton:
            return False
        if self.armed:
            self._added_press = True
            if self.base.sceneBoundingRect().contains(scene):
                self.add_at(self.armed, scene)
            return True
        local = self.base.mapFromScene(scene)
        hits = [target for hit, target in reversed(self.hits) if hit(local)]
        target = next((target for target in hits if target[0] == "point"), hits[0] if hits else None)
        if target is not None:
            if target[0] == "distance":
                if kind == QtCore.QEvent.MouseButtonDblClick or self.plot.preferences.preference_mode() is not None:
                    self.distance_drag = None
                    self._style_press = True
                    self.edit_style("line_distance")
                else:
                    axis = self.scale_axis("line")
                    value = self.state.get("line_distance_position", {}).get(axis, .5)
                    self.distance_drag = axis, value, value, local
            elif target[0] == "style":
                if kind != QtCore.QEvent.MouseButtonDblClick and self.plot.preferences.preference_mode() is None:
                    # A read-only measurement crossing a curve must not consume a normal click.
                    return False
                self._style_press = True
                self.edit_style(target[1])
            else:
                preferences = self.plot.preferences
                following = preferences.preference_mode() is not None
                self.select(target)
                if kind == QtCore.QEvent.MouseButtonDblClick or following:
                    self._style_press = True
                    self.edit_style(target[0])
                else:
                    self.drag = (*target, None)
            return True
        if self.selected:
            self.select(None)
        return False

    def poll(self):
        if not self.isVisible() and not any(self.records(kind) for kind in self.groups) and not self.selected_fit():
            self.timer.stop()
            return
        entries = self.catalog()
        signature = [(k, self.axes_for(s), title, id(r), r.get("stale") if r else False)
                     for k, (s, r, title) in entries.items()]
        if signature != getattr(self, "_signature", None):
            self._signature = signature
            self.refresh()

    def refresh(self, force=False):
        if getattr(self.plot, "_graph_disposed", False):
            self.timer.stop()
            return
        if not self.isVisible() and not self.state and not force:
            return
        self.entries = self.catalog()
        all_axes = {tuple(self.axes_for(source)) for source, _, _ in self.entries.values()}
        choices = [("—", None)]
        if self.entries and len(all_axes) == 1:
            choices.append(("全部曲线", ALL))
        from tailor.choice_catalog import column_rank
        ordered = sorted(self.entries.items(), key=lambda entry: column_rank(
            entry[1][0].data_sheet.model,
            entry[1][1].get("column_id") if entry[1][1] else entry[1][0].model.y_col))
        choices.extend((title, key) for key, (_, _, title) in ordered)
        fill(self.object, choices, self.selected_object())
        self.sync_colors()
        fill(self.fit, [("—", None), *((title, key) for key, (_, _, title) in self.fit_rows.items())], self.selected_fit())
        for kind, group in self.groups.items():
            pair = self.pair(kind)
            for i, box in enumerate((group["first"], group["second"])):
                other = self.record(kind, pair[1-i], True)
                choices = [(self.caption(kind, r), r["id"]) for r in self.records(kind)
                           if r["visible"] and (not other or (r["id"] != other["id"] and
                               r["axes"] == other["axes"] and r["direction"] == other["direction"]))]
                fill(box, [("—", None), *choices], pair[i])
            snap_enabled = self.state.get(kind + "_snap", False)
            group["snap"].setChecked(snap_enabled)
            group["numbering"].setChecked(self.state.get(kind + "_number", True))
            if force or not group["coefficient"].hasFocus():
                group["coefficient"].setText(number(self.scale(kind, self.scale_axis(kind))))
            for axis, (button, icon) in group["directions"].items():
                button.setChecked(self.direction[kind] == axis)
                icon.setChecked(not self.state.get("show_" + axis, True))
            group["buttons"].sync()
        if force or not self.fit_coefficient.hasFocus():
            self.fit_coefficient.setText(number(self.state.get("fit_scale", 1.0)))
        self.redraw()

    def follow_curve(self, key, fit_key):
        self._followed_object = key
        self._followed_fit = fit_key
        self.refresh(force=True)

    def selected_fit(self):
        key = getattr(self, "_followed_fit", None)
        return key if key in self.fit_rows else self.state.get("fit")

    def selected_peaks(self):
        return self.state.get("peaks", []) if self.selected_fit() == self.state.get("fit") else []

    def select_fit(self, key):
        self._followed_fit = None
        if self.state.get("fit") == key and not self.state.get("peaks"):
            self.refresh(force=True)
            return
        self.update_state("选择拟合测量", lambda s: s.update(fit=key, peaks=[]))

    def fill_peaks(self):
        self.peaks.clear()
        result = self.fit_rows.get(self.selected_fit())
        if result is None:
            return
        numbers = [int(key.removesuffix("_fwhm")[1:]) if key != "fwhm" else 1
                   for key in result[1].get("features", {}) if key.endswith("fwhm")]
        for num in sorted(numbers):
            action = self.peaks.addAction(f"峰 {num}")
            action.setCheckable(True)
            action.setChecked(num in self.selected_peaks())
            action.toggled.connect(lambda on, num=num: self.toggle_peak(num, on))

    def toggle_peak(self, num, on):
        key = self.selected_fit()
        peaks = set(self.selected_peaks())
        (peaks.add if on else peaks.discard)(num)
        self._followed_fit = None
        self.update_state("选择测量峰", lambda state: state.update(fit=key, peaks=sorted(peaks)))

    def width_values(self, source, record):
        _, y = self.axes_for(source)
        title = self.plot.model.y_label if y == "y" else self.plot.presentation.right_label
        return peak_widths(record, self.state.get("level", 3), db_axis(record.get("units", {}).get("y", ""), title))

    def add_item(self, item, *, selection=False):
        item.setParentItem(self.base)
        item.setAcceptedMouseButtons(QtCore.Qt.NoButton)
        item.setZValue(850)
        self.items.append(item)
        if selection:
            self.selection_items.append(item)

    def segment(self, a, b, style, dashed=False, target=None, arrow=False, selection=False):
        from tailor.appearance import ink
        pen = QtGui.QPen(QtGui.QColor(ink(style["color"])), style["width"])
        pen.setCosmetic(True)
        if dashed or "pattern" in style:
            from tailor.line_styles import curve_pen
            pen = curve_pen(style["color"], style["width"], style.get("pattern", "dash"))
        line_color = pen.color()
        line_color.setAlphaF(style.get("opacity", 1.0))
        pen.setColor(line_color)
        line = QtWidgets.QGraphicsLineItem(QtCore.QLineF(a, b))
        line.setPen(pen)
        self.add_item(line, selection=selection)
        delta = b - a
        length = math.hypot(delta.x(), delta.y())
        if arrow and length:
            direction = delta / length
            normal = QtCore.QPointF(-direction.y(), direction.x())
            head = min(length / 3, max(9, style["width"] * 2.5))
            polygon = QtWidgets.QGraphicsPathItem()
            path = QtGui.QPainterPath()
            for tip, sign in ((a, 1), (b, -1)):
                near = tip + sign * direction * head
                path.moveTo(tip)
                path.lineTo(near + normal * (head * .47))
                path.lineTo(near - normal * (head * .47))
                path.closeSubpath()
            polygon.setPath(path)
            polygon.setPen(QtCore.Qt.NoPen)
            polygon.setBrush(line_color)
            self.add_item(polygon)
        if target:
            def hit(pos):
                if not length:
                    return False
                t = QtCore.QPointF.dotProduct(pos - a, delta) / (length * length)
                return 0 <= t <= 1 and QtCore.QLineF(pos, a + delta*t).length() < max(6, style["width"] / 2 + 3)
            self.hits.append((hit, target))

    def label(self, text, center, style, target=None, align="center", center_y=False, normal=None):
        item = QtWidgets.QGraphicsSimpleTextItem(text)
        from tailor.text_style_controls import native_font
        font = native_font(style)
        if target:
            self.display_labels[target[1]] = text
        item.setFont(font)
        from tailor.appearance import ink
        item.setBrush(QtGui.QColor(ink(style["color"])))
        rect = item.boundingRect()
        x = center.x() - (rect.width()/2 if align == "center" else rect.width() if align == "right" else 0)
        if normal is not None:
            clearance = (abs(normal.x()) * rect.width() + abs(normal.y()) * rect.height()) / 2 + 8
            label_center = center + normal * clearance
            item.setPos(label_center - rect.center())
        else:
            item.setPos(x, center.y() - rect.height() * (.5 if center_y else 1))
        self.add_item(item)
        if target:
            bounds = item.mapRectToParent(rect).adjusted(-3, -3, 3, 3)
            self.hits.append((bounds.contains, target))

    def reference_position(self, record, kind):
        if self.drag and self.drag[:2] == (kind, record["id"]) and self.drag[2] is not None:
            return self.drag[2]
        return record["value"], record.get("snapped")

    def local_point(self, record, kind):
        values, _ = self.reference_position(record, kind)
        scene = self.scene_point(record["axes"], values)
        return self.base.mapFromScene(scene) if scene is not None else None

    def draw_snap_marker(self, record, kind):
        _, snapped = self.reference_position(record, kind)
        if snapped is None or not self.state.get(kind + "_snap"):
            return
        scene = self.scene_point(record["axes"], snapped)
        if scene is None:
            return
        point = self.base.mapFromScene(scene)
        if not self.base.boundingRect().contains(point):
            return
        color = QtGui.QColor(self.shared_snap_color())
        marker = QtWidgets.QGraphicsEllipseItem(QtCore.QRectF(point.x() - 3.5, point.y() - 3.5, 7, 7))
        marker.setPen(QtGui.QPen(color, 1.25))
        marker.setBrush(QtCore.Qt.NoBrush)
        self.add_item(marker, selection=True)
        marker.setZValue(852)
        dot = QtWidgets.QGraphicsEllipseItem(QtCore.QRectF(point.x() - 1, point.y() - 1, 2, 2))
        dot.setPen(QtCore.Qt.NoPen)
        dot.setBrush(color)
        self.add_item(dot, selection=True)
        dot.setZValue(852)

    def draw_reference(self, kind, record):
        point = self.local_point(record, kind)
        if point is None:
            return
        bounds = self.base.boundingRect()
        if kind == "point" and not bounds.contains(point):
            return
        style = self.style(kind)
        style["width"] = self.stroke_width(kind, style)
        target = kind, record["id"]
        selected = self.selected == target

        def stroke(a, b, hit=None):
            if selected:
                glow = {**style, "color": "#4aa5ff", "width": style["width"] + 7, "opacity": .45}
                self.segment(a, b, glow, selection=True)
            self.segment(a, b, style, target=hit)

        if kind == "point":
            number_item = self.point_number(record, style) if self.state.get("point_number", True) else None
            radius = style["size"] / 2
            hit_radius = max(radius + style["width"] / 2, 10)
            hit_rect = QtCore.QRectF(point.x() - hit_radius, point.y() - hit_radius,
                                    hit_radius * 2, hit_radius * 2)
            self.hits.append((hit_rect.contains, target))
            for delta in (QtCore.QPointF(radius, 0), QtCore.QPointF(0, radius)):
                stroke(point - delta, point + delta)
            if number_item is not None:
                rect = number_item.boundingRect()
                gap = style["width"] / 2 + 1
                number_item.setPos(point.x() + gap, point.y() - gap - rect.height())
                self.add_item(number_item)
        else:
            if record["direction"] == "h":
                a, b = QtCore.QPointF(bounds.left(), point.y()), QtCore.QPointF(bounds.right(), point.y())
            else:
                a, b = QtCore.QPointF(point.x(), bounds.bottom()), QtCore.QPointF(point.x(), bounds.top())
            if not bounds.adjusted(-1, -1, 1, 1).contains((a + b) / 2):
                return
            stroke(a, b, target)
            if self.state.get("line_number", True):
                end = b + QtCore.QPointF(-4, -2 if record["direction"] == "h" else 20)
                self.label(str(record["id"]), end, {**style, "size": self.line_number_size()}, align="right")
        self.draw_snap_marker(record, kind)

    def line_number_size(self):
        return max(1, self.style("line")["size"] - 2)

    def point_number(self, record, style):
        from tailor.text_style_controls import native_font
        from tailor.appearance import ink

        item = QtWidgets.QGraphicsSimpleTextItem(str(record["id"]))
        item.setFont(native_font({**style, "size":
                                 self.line_number_size() * style["size"] / PREVIOUS_POINT_SIZE + POINT_NUMBER_INCREASE}))
        item.setBrush(QtGui.QColor(ink(style["color"])))
        return item

    def draw_distance(self, key, a, b, value):
        style = self.style(key)
        target = ("distance", key) if key == "line_distance" else ("style", key)
        self.segment(a, b, style, dashed=True, target=target, arrow=True)
        midpoint = (a + b) / 2
        gap = style["width"] / 2 + 5
        vertical = abs(a.y() - b.y()) > abs(a.x() - b.x())
        align = "left" if vertical else "center"
        offset = QtCore.QPointF(gap, 0) if vertical else QtCore.QPointF(0, -gap)
        if vertical and midpoint.x() > self.base.boundingRect().right() - 55:
            align, offset = "right", -offset
        self.label(number(value), midpoint + offset, self.style(key + "_text"),
                   ("style", key + "_text"), align=align, center_y=vertical)

    def draw_pairs(self):
        for kind, group in self.groups.items():
            a, b = [self.record(kind, key, True) for key in self.pair(kind)]
            pair = [a, b] if a and b else []
            coords = [self.local_point(record, kind) for record in pair]
            values = [self.reference_position(record, kind)[0] for record in pair]
            if kind == "point":
                for index, (axis, name) in enumerate((("x", "水平间距"), ("y", "竖直间距"))):
                    value = abs(values[0][index] - values[1][index])*self.scale(kind, axis) if coords else None
                    group["results"][index].setText(name + "：" + (number(value) if value is not None else ""))
                    if value is not None and all(p is not None for p in coords) and self.state.get("show_" + axis, True):
                        pa,pb = coords
                        elbow = QtCore.QPointF(pb.x(), pa.y())
                        self.draw_distance("point_" + axis, pa if index == 0 else elbow,
                                           elbow if index == 0 else pb, value)
            else:
                direction = self.scale_axis(kind)
                index = 0 if direction == "x" else 1
                raw = abs(values[0][index] - values[1][index]) if coords else None
                value = raw*self.scale(kind, direction) if raw is not None else None
                for label, name, val in zip(group["results"], ("间距", "换算间距"), (raw, value)):
                    label.setText(name + "：" + (number(val) if val is not None else ""))
                if coords and all(p is not None for p in coords):
                    pa,pb = coords
                    bounds = self.base.boundingRect()
                    offset = self.state.get("line_distance_position", {}).get(direction, .5)
                    if self.distance_drag and self.distance_drag[0] == direction:
                        offset = self.distance_drag[2]
                    x, y = bounds.left() + bounds.width()*offset, bounds.top() + bounds.height()*offset
                    ends = [QtCore.QPointF(p.x(), y) if index == 0 else QtCore.QPointF(x, p.y())
                            for p in (pa,pb)]
                    self.draw_distance("line_distance", *ends, value)

    def draw_fit(self):
        entry = self.fit_rows.get(self.selected_fit())
        axes = self.axes_for(entry[0]) if entry else None
        if axes is None:
            entry = None
        kind = fit_kind(entry[1]) if entry else None
        for widget in (self.level_row, self.fit_scale_row):
            widget.setVisible(kind == "peak")
        peaks_available = 0
        if kind == "peak":
            peaks_available = sum(name.endswith("fwhm") for name in entry[1].get("features", {}))
        self.peak_row.setVisible(peaks_available > 1 and not entry[1].get("stale"))
        lines = []
        if entry:
            source, record, _ = entry
            if record.get("stale"):
                lines = ["拟合结果已过期，请重新拟合。"]
            elif kind == "slope":
                slope = record["parameters"]["slope"]["value"]
                units = record.get("units", {})
                unit = "/".join((units.get("y") or "Y", units.get("x") or "X")) if any(units.values()) else ""
                text = "斜率：" + f"{slope:+.7g}" + (" " + unit if unit else "")
                lines = [text]
                if record["curve_x"]:
                    i = len(record["curve_x"])//2
                    point = self.scene_point(axes, (record["curve_x"][i],record["curve_y"][i]))
                    if point is not None:
                        endpoints = [self.scene_point(axes, (record["curve_x"][j], record["curve_y"][j]))
                                     for j in (0, -1)]
                        normal = QtCore.QPointF(0, -1)
                        if all(endpoint is not None for endpoint in endpoints):
                            a, b = (self.base.mapFromScene(endpoint) for endpoint in endpoints)
                            delta = b - a
                            if delta.x() or delta.y():
                                direction = delta / math.hypot(delta.x(), delta.y())
                                normal = QtCore.QPointF(direction.y(), -direction.x())
                                if normal.y() > 0:
                                    normal = -normal
                        self.label(text, self.base.mapFromScene(point), self.style("fit_text"),
                                   ("style", "fit_text"), normal=normal)
            else:
                peaks = self.width_values(source, record)
                count = peaks_available
                with QtCore.QSignalBlocker(self.level):
                    self.level.setCurrentIndex(self.level.findData(self.state.get("level", 3)))
                selected = self.selected_peaks()
                if count > 1:
                    peaks = [item for item in peaks if item[0] in selected]
                if peaks:
                    scale = self.state.get("fit_scale", 1.)
                    level = self.state.get("level", 3)
                    lines = [f"−{level} dB · " + "、".join(f"峰 {i}" for i,*_ in peaks),
                             "原始线宽：" + "、".join(number(w) for _,_,w,_ in peaks),
                             "换算线宽：" + "、".join(number(w*scale) for _,_,w,_ in peaks)]
                    for _, center, width, y in peaks:
                        ends = [self.scene_point(axes, (center + sign*width/2, y)) for sign in (-1,1)]
                        if all(p is not None for p in ends):
                            self.draw_distance("fit_width", *(self.base.mapFromScene(p) for p in ends),
                                               width*scale)
                elif count <= 1 or selected:
                    lines = ["当前降幅未得到有效线宽。"]
        for index, label in enumerate(self.fit_results):
            label.setText(lines[index] if index < len(lines) else "")
            label.setVisible(index < len(lines))

    def redraw(self, *args):
        from shiboken6 import isValid
        if getattr(self.plot, "_graph_disposed", False) or not isValid(self.base):
            return
        scene = self.base.scene()
        if not scene:
            return
        for item in self.items:
            if isValid(item) and item.scene() is scene:
                scene.removeItem(item)
        self.items.clear()
        self.selection_items.clear()
        self.hits.clear()
        self.display_labels.clear()
        for kind in self.groups:
            for record in self.records(kind):
                if record["visible"]:
                    self.draw_reference(kind, record)
        self.draw_pairs()
        self.draw_fit()
