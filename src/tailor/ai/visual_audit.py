"""Canvas preview capture, layout geometry extraction, and visual defect detection."""

from __future__ import annotations

import base64
import math

import numpy as np
from PySide6 import QtCore, QtGui

from tailor.ai.edit_project import abort

PRESETS = {
    "compact": (640, 480),
    "standard": (960, 720),
    "detail": (1400, 1050),
}
SIDE_KEYS = (("bottom", "x"), ("left", "y"), ("top", "top"), ("right", "right"))


def _srgb_luminance(hex_color: str) -> float | None:
    color = QtGui.QColor(hex_color)
    if not color.isValid():
        return None
    channels = []
    for raw in (color.redF(), color.greenF(), color.blueF()):
        channels.append(raw / 12.92 if raw <= 0.03928 else ((raw + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(fg: str, bg: str) -> float | None:
    l1, l2 = _srgb_luminance(fg), _srgb_luminance(bg)
    if l1 is None or l2 is None:
        return None
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _viewport_rect(view, item) -> list[float] | None:
    if item is None or not item.isVisible():
        return None
    try:
        scene_rect = item.sceneBoundingRect()
        if scene_rect.isEmpty():
            return None
        poly = view.mapFromScene(scene_rect)
        rect = poly.boundingRect()
        return [round(float(rect.x()), 1), round(float(rect.y()), 1),
                round(float(rect.width()), 1), round(float(rect.height()), 1)]
    except Exception:
        return None


def _resolve_target_size(preset: str, max_width: int | None, max_height: int | None) -> tuple[int, int]:
    base_w, base_h = PRESETS.get(preset or "standard", PRESETS["standard"])
    width = int(max_width) if max_width is not None else base_w
    height = int(max_height) if max_height is not None else base_h
    width = max(320, min(2400, width))
    height = max(240, min(1800, height))
    return width, height


def _sample_curve_pixels(doc, view) -> list[tuple[float, float]]:
    """Map visible plotted curves into viewport pixel coordinates for occlusion checks."""
    points: list[tuple[float, float]] = []
    plot_item = doc.ui.plot_widget.getPlotItem()
    items = []
    if doc.presentation.multi and hasattr(doc, "_series"):
        for source, series in doc._series.items():
            info = doc.model._plots.get(source)
            if info is None or not info.visible:
                continue
            curve = series.get("data")
            if curve is not None:
                items.append((curve, doc.presentation.box_for(info)))
    else:
        curve = getattr(doc, "plot", None)
        if curve is not None and getattr(doc.curve_style, "visible", True):
            items.append((curve, plot_item.getViewBox()))
    for curve, box in items:
        xs = getattr(curve, "xData", None)
        ys = getattr(curve, "yData", None)
        if xs is None or ys is None or len(xs) == 0:
            continue
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
        mask = np.isfinite(xs) & np.isfinite(ys)
        xs, ys = xs[mask], ys[mask]
        if len(xs) == 0:
            continue
        step = max(1, len(xs) // 250)
        for x_val, y_val in zip(xs[::step], ys[::step]):
            try:
                scene_pt = box.mapViewToScene(QtCore.QPointF(float(x_val), float(y_val)))
                vp = view.mapFromScene(scene_pt)
                points.append((float(vp.x()), float(vp.y())))
            except Exception:
                continue
    return points


def _best_legend_quadrant(plot_rect: list[float], points: list[tuple[float, float]]) -> str:
    px, py, pw, ph = plot_rect
    mid_x = px + pw / 2.0
    mid_y = py + ph / 2.0
    counts = {"upper_right": 0, "upper_left": 0, "lower_right": 0, "lower_left": 0}
    for x, y in points:
        if not (px <= x <= px + pw and py <= y <= py + ph):
            continue
        vert = "upper" if y < mid_y else "lower"
        horiz = "left" if x < mid_x else "right"
        counts[f"{vert}_{horiz}"] += 1
    return min(counts, key=counts.get)


def inspect_layout(doc) -> tuple[dict, list[dict]]:
    """Extract live viewport layout geometry and automated visual defect warnings."""
    plot_widget = doc.ui.plot_widget
    view = plot_widget
    viewport = plot_widget.viewport()
    canvas_w = int(viewport.width())
    canvas_h = int(viewport.height())
    plot_item = plot_widget.getPlotItem()
    view_box = plot_item.getViewBox()
    plot_rect = _viewport_rect(view, view_box) or [0.0, 0.0, float(canvas_w), float(canvas_h)]
    bg_color = plot_widget.backgroundBrush().color().name()
    margins = {k: int(v) for k, v in doc.presentation.margins.items()}

    warnings: list[dict] = []
    axes_meta: dict[str, dict] = {}
    text_styles = getattr(doc.curve_style, "text_styles", {}) or {}
    default_family = getattr(doc.curve_style, "font_family", "Helvetica Neue")
    default_size = float(getattr(doc.curve_style, "font_size", 12))

    for side, key in SIDE_KEYS:
        cfg = doc.presentation.axes.get(key, {})
        axis_item = plot_item.getAxis(side)
        horizontal = side in {"bottom", "top"}
        linked = axis_item.linkedView() or view_box
        bounds = linked.viewRange()[0 if horizontal else 1]
        axis_rect = _viewport_rect(view, axis_item)
        axis_len = max(1.0, float(axis_item.width() if horizontal else axis_item.height()))
        tick_values: list[float] = []
        tick_labels: list[str] = []
        try:
            levels = axis_item.tickValues(bounds[0], bounds[1], axis_len)
            if levels:
                spacing, raw_vals = levels[0]
                tick_values = [float(v) for v in raw_vals]
                tick_labels = list(axis_item.tickStrings(raw_vals, 1.0, spacing))
        except Exception:
            pass

        title_text = ""
        if key == "x":
            title_text = getattr(doc.model, "x_label", "") or ""
        elif key == "y":
            title_text = getattr(doc.model, "y_label", "") or ""
        elif key == "top":
            title_text = getattr(doc.presentation, "top_label", "") or ""
        elif key == "right":
            title_text = getattr(doc.presentation, "right_label", "") or ""

        line_visible = bool(cfg.get("line_visible", True))
        ticks_visible = bool(cfg.get("ticks_visible", True)) and line_visible
        labels_visible = bool(cfg.get("labels", side in {"bottom", "left"})) and ticks_visible
        title_visible = bool(cfg.get("title_visible", side in {"bottom", "left"})) and line_visible and bool(title_text.strip())

        axes_meta[side] = {
            "line_visible": line_visible,
            "ticks_visible": ticks_visible,
            "labels_visible": labels_visible,
            "title_visible": title_visible,
            "title": title_text,
            "range": [round(float(bounds[0]), 6), round(float(bounds[1]), 6)],
            "tick_count": len(tick_labels),
            "tick_labels": tick_labels[:12],
            "rect_px": axis_rect,
        }

        # Check 1: tick label overlap
        if labels_visible and len(tick_labels) >= 2 and bounds[1] != bounds[0]:
            tick_style = text_styles.get(f"{key}_ticks", {})
            font = QtGui.QFont(tick_style.get("family", default_family))
            font.setPointSizeF(float(tick_style.get("size", default_size)))
            font.setBold(bool(tick_style.get("bold", False)))
            metrics = QtGui.QFontMetricsF(font)
            angle = abs(float(cfg.get("tick_angle", 0.0)))
            cos_a = abs(math.cos(math.radians(angle)))
            sin_a = abs(math.sin(math.radians(angle)))
            span = float(bounds[1] - bounds[0])
            positions = sorted(
                ((val - bounds[0]) / span * axis_len, lbl)
                for val, lbl in zip(tick_values, tick_labels)
            )
            overlaps = 0
            for (p1, l1), (p2, l2) in zip(positions, positions[1:]):
                w1 = metrics.horizontalAdvance(l1)
                w2 = metrics.horizontalAdvance(l2)
                h1 = metrics.height()
                if horizontal:
                    ext1 = w1 * cos_a + h1 * sin_a
                    ext2 = w2 * cos_a + h1 * sin_a
                else:
                    ext1 = h1 * cos_a + w1 * sin_a
                    ext2 = h1 * cos_a + w2 * sin_a
                if abs(p2 - p1) < (ext1 + ext2) / 2.0 + 2.0:
                    overlaps += 1
            if overlaps > 0:
                warnings.append({
                    "code": "tick_label_overlap",
                    "severity": "warning",
                    "target": f"axis:{side}",
                    "message": f"{side} 轴检测到 {overlaps} 处刻度文字间距过紧或重叠。",
                    "suggestion": f"减少 axis:{side} 的 major_count、缩小 ticks_font.size 或设置 tick_angle。",
                })

        # Check 2: axis bounding rect clipped outside canvas
        if axis_rect and (labels_visible or title_visible):
            ax_x, ax_y, ax_w, ax_h = axis_rect
            if ax_x < -3 or ax_y < -3 or ax_x + ax_w > canvas_w + 3 or ax_y + ax_h > canvas_h + 3:
                warnings.append({
                    "code": "text_clipped",
                    "severity": "warning",
                    "target": f"axis:{side}",
                    "message": f"{side} 轴标题或刻度超出画布边界，可能存在裁切。",
                    "suggestion": f"增大 margins.{side} 或适度缩小 axis:{side} 字体大小。",
                })

        # Check 3: tight margin on labeled side
        margin_key = "bottom" if side == "bottom" else side
        if (labels_visible or title_visible) and margins.get(margin_key, 20) < 10:
            warnings.append({
                "code": "tight_margins",
                "severity": "info",
                "target": "margins",
                "message": f"{margin_key} 边距仅 {margins.get(margin_key)} px，容易导致标题贴边。",
                "suggestion": f"建议将 margins.{margin_key} 调至 16–26 px。",
            })

        # Check 4: title contrast against canvas background
        if title_visible:
            title_color = text_styles.get(f"{key}_label", {}).get("color") or cfg.get("color", "#202020")
            ratio = contrast_ratio(title_color, bg_color)
            if ratio is not None and ratio < 3.5:
                warnings.append({
                    "code": "low_contrast",
                    "severity": "warning",
                    "target": f"axis:{side}",
                    "message": f"{side} 轴标题颜色 {title_color} 与画布背景 {bg_color} 对比度偏低（{ratio:.1f}:1）。",
                    "suggestion": "应用匹配当前背景的主题或加深/提亮文字颜色。",
                })

    # Legend geometry & data occlusion check
    legend_cfg = doc.presentation.legend
    legend_visible = bool(legend_cfg.get("visible", True))
    legend_item = getattr(plot_item, "legend", None)
    legend_rect = _viewport_rect(view, legend_item) if legend_visible else None
    curve_points = _sample_curve_pixels(doc, view)
    recommended_quadrant = _best_legend_quadrant(plot_rect, curve_points) if curve_points else "upper_right"

    legend_meta = {
        "visible": legend_visible,
        "position": legend_cfg.get("position") or "upper_right",
        "rect_px": legend_rect,
        "recommended_position": recommended_quadrant,
    }
    if legend_visible and legend_rect:
        lx, ly, lw, lh = legend_rect
        if lx < -2 or ly < -2 or lx + lw > canvas_w + 2 or ly + lh > canvas_h + 2:
            warnings.append({
                "code": "text_clipped",
                "severity": "warning",
                "target": "legend",
                "message": "图例超出画布边界，存在截断风险。",
                "suggestion": f"将图例移至 {recommended_quadrant} 或增大边距。",
            })
        if curve_points:
            inside = sum(1 for px, py in curve_points if lx <= px <= lx + lw and ly <= py <= ly + lh)
            frac = inside / max(1, len(curve_points))
            if inside >= 12 or frac > 0.08:
                warnings.append({
                    "code": "legend_occludes_data",
                    "severity": "warning",
                    "target": "legend",
                    "message": f"图例可能遮挡曲线数据（覆盖约 {round(frac * 100)}% 采样点）。",
                    "suggestion": f'将 legend.position 调整为 "{recommended_quadrant}" 或空白区域相对坐标。',
                })

    # Curve contrast check
    curves_meta = []
    if doc.presentation.multi:
        for idx, (source, info) in enumerate(doc.model._plots.items(), 1):
            if not info.visible:
                continue
            style = info.style or source.curve_style.to_dict()
            color = info.color or style.get("color", "#202020")
            curves_meta.append({
                "id": f"curve#{idx}",
                "color": color,
                "line_width": float(style.get("line_width", 1.5)),
                "line_style": style.get("line_style", "solid"),
            })
            ratio = contrast_ratio(color, bg_color)
            if ratio is not None and ratio < 2.2:
                warnings.append({
                    "code": "low_contrast",
                    "severity": "warning",
                    "target": f"curve#{idx}",
                    "message": f"曲线 curve#{idx} 颜色 {color} 与画布背景 {bg_color} 对比度偏低（{ratio:.1f}:1）。",
                    "suggestion": "使用 curve_apply_palette 或 curve_apply_theme 切换到与背景匹配的配色板。",
                })
    elif getattr(doc.curve_style, "visible", True):
        color = doc.curve_style.color
        curves_meta.append({
            "id": "curve#1",
            "color": color,
            "line_width": float(doc.curve_style.line_width),
            "line_style": doc.curve_style.line_style,
        })
        ratio = contrast_ratio(color, bg_color)
        if ratio is not None and ratio < 2.2:
            warnings.append({
                "code": "low_contrast",
                "severity": "warning",
                "target": "curve#1",
                "message": f"曲线颜色 {color} 与画布背景 {bg_color} 对比度偏低（{ratio:.1f}:1）。",
                "suggestion": "使用 curve_apply_palette 或 curve_apply_theme 切换到与背景匹配的配色板。",
            })

    layout_meta = {
        "canvas_px": [canvas_w, canvas_h],
        "plot_rect_px": plot_rect,
        "margins_px": margins,
        "background": bg_color,
        "axes": axes_meta,
        "legend": legend_meta,
        "curves": curves_meta,
        "theme_key": doc.presentation.extra_settings.get("drawing_theme_key", ""),
        "palette_id": doc.presentation.extra_settings.get("drawing_palette", ""),
    }
    return layout_meta, warnings


def capture_preview(
    doc,
    version,
    *,
    preset: str = "standard",
    max_width: int | None = None,
    max_height: int | None = None,
    include_image: bool = True,
) -> dict:
    """Capture canvas PNG (with resolution control) + layout geometry + visual audit warnings."""
    from tailor.ai.live_graph import describe_graph

    view = doc.ui.plot_widget.viewport()
    if view.size().isEmpty():
        abort("live_not_ready", "当前绘图区还没有可预览的画面。")

    png_b64 = None
    image_px = None
    image_bytes = 0
    if include_image:
        target_w, target_h = _resolve_target_size(preset, max_width, max_height)
        source = view.grab()
        small = source.scaled(target_w, target_h, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        if not small.save(buffer, "PNG"):
            abort("preview_failed", "无法生成 Curve 实时预览。")
        raw = buffer.data().data()
        if len(raw) > 2_000_000:
            abort("preview_failed", "预览图超过传输上限，请降低分辨率或使用 compact 预设。")
        png_b64 = base64.b64encode(raw).decode()
        image_px = [small.width(), small.height()]
        image_bytes = len(raw)

    layout_meta, layout_warnings = inspect_layout(doc)
    context = describe_graph(doc, version)
    context["objects"] = [
        item for item in context["objects"]
        if item["kind"] in {"curve", "axis", "legend", "fit", "margins"}
    ][:24]
    context["style_options"] = {
        "curve": ["color", "line_width", "line_style", "opacity", "marker", "marker_size", "marker_fill"],
        "axis": ["title", "min", "max", "major", "major_count", "ticks_font.size",
                 "title_font.size", "tick_angle", "grid", "minor_grid", "line_visible", "ticks_visible"],
        "legend": {"position": ["upper_left", "upper_right", "lower_left", "lower_right"],
                   "fields": ["visible", "position", "font.size", "spacing", "columns", "border", "background"]},
        "inset": ["range", "layout", "source_shape", "plot_shape", "source_style",
                  "plot_style", "connector_style", "endpoints"],
        "themes_tool": "curve_list_themes / curve_apply_theme / curve_apply_palette",
        "manual_only": ["高级绘图"],
    }
    payload = {
        **context,
        "layout_meta": layout_meta,
        "layout_warnings": layout_warnings,
        "visual_ok": not any(w.get("severity") == "warning" for w in layout_warnings),
    }
    if png_b64 is not None:
        payload["png"] = png_b64
        payload["image_px"] = image_px
        payload["image_bytes"] = image_bytes
    return payload
