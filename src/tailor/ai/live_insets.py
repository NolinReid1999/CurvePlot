"""AI inputs for the native inset collection and its linked geometry."""

import copy
from typing import Annotated, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator

from tailor.ai.contracts import Options
from tailor.ai.edit_contracts import Name, ProjectSelection
from tailor.ai.edit_fields import Color, Pattern, number
from tailor.ai.edit_project import Graph, abort

Shape = Literal["circle", "ellipse", "rounded"]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Ratio = Annotated[float, Field(ge=0, le=1)]


class Stroke(Options):
    color: Color | None = None
    line_width: number(.1, 20) | None = None
    line_style: Pattern | None = None
    opacity: number(0, 1) | None = None


class InsetRequest(ProjectSelection):
    graph: Name | None = None
    inset: Name | None = None
    action: Literal["add", "update", "hide", "show", "delete"] = "add"
    source_curve: Name | None = None
    range: tuple[Finite, Finite, Finite, Finite] | None = Field(default=None, description="xmin,ymin,xmax,ymax in data units")
    layout: tuple[Ratio, Ratio, Ratio, Ratio] | None = Field(default=None, description="left,top,width,height as chart fractions")
    source_shape: Shape | None = None
    plot_shape: Shape | None = None
    source_style: Stroke | None = None
    plot_style: Stroke | None = None
    connector_style: Stroke | None = None
    manual_connection: bool | None = None
    endpoints: tuple[tuple[Ratio, Ratio], tuple[Ratio, Ratio], tuple[Ratio, Ratio], tuple[Ratio, Ratio]] | None = None

    @model_validator(mode="after")
    def dimensions(self):
        if self.action != "add" and not self.inset:
            raise ValueError("修改局部放大需要 inset ID。")
        if self.range and not (self.range[0] < self.range[2] and self.range[1] < self.range[3]):
            raise ValueError("放大范围须满足 xmin < xmax、ymin < ymax。")
        if self.layout:
            x, y, w, h = self.layout
            if min(w, h) < .05 or x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
                raise ValueError("放大图框必须完全位于绘图区内，宽高至少为 5%。")
        if self.endpoints and self.manual_connection is False:
            raise ValueError("手动端点不能与自动连接同时指定。")
        return self


def source_axes(doc, source_id):
    p = doc.presentation
    if p.multi:
        source, info = next(((s, i) for s, i in doc.model._plots.items() if s.id == source_id),
                            next(iter(doc.model._plots.items()), (None, None)))
        if source is None:
            abort("unknown_target", "当前图没有可用于放大的曲线。")
        x, y = info.x_axis, info.axis
    else:
        x, y = p.single_sides["x"], p.single_sides["y"]
    return p.axes["top" if x == "top" else "x"], p.axes["right" if y == "right" else "y"]


def span(doc, values, source_id, *, inverse=False):
    from tailor.graph_presentation import display, physical

    convert = physical if inverse else display
    x_axis, y_axis = source_axes(doc, source_id)
    if not inverse and any(axis.get("axis_type", "numeric") != "numeric" for axis in (x_axis, y_axis)):
        abort("invalid_inset_range", "局部放大数值范围需使用连续数值轴。")
    x = convert((values[0], values[2]), x_axis)
    y = convert((values[1], values[3]), y_axis)
    if not np.isfinite(x).all() or not np.isfinite(y).all() or min(x[1]-x[0], y[1]-y[0]) <= 0:
        abort("invalid_inset_range", "放大范围不适用于该坐标轴。")
    return [float(x[0]), float(y[0]), float(x[1]), float(y[1])]


def collection(doc):
    return getattr(getattr(doc, "extras", None), "collection", None)


def info(doc):
    group = collection(doc)
    if group is None:
        return []
    out = []
    for record in group.records:
        value = record.get("range")
        try:
            data_range = span(doc, value, record.get("source_id"), inverse=True) if value else None
        except (ValueError, ArithmeticError):
            data_range = None
        out.append({"id": record["id"], "graph": "inset:" + record["id"],
                    "visible": bool(record.get("enabled")), "range": data_range,
                    "layout": record.get("layout"), "source_shape": record.get("source_shape"),
                    "plot_shape": record.get("plot_shape"), "manual_connection": record.get("manual_connection", False),
                    **{key: record[key] for key in ("source_style", "plot_style", "connector_style", "endpoints") if key in record}})
    return out


def edit(doc, request):
    from tailor.ai.live_graph import projection

    group = collection(doc)
    if group is None or getattr(doc, "_inset_parent", None):
        abort("live_unsupported", "此图不支持添加局部放大。")
    before = group.snapshot()
    after = copy.deepcopy(before)
    records = after["records"]
    key = request.inset
    record = next((r for r in records if r["id"] == key), None)
    if request.action == "add":
        if len(records) >= 20:
            abort("invalid_inset", "当前图的局部放大已达 20 个。")
        key = uuid4().hex
        record = {"id": key, "enabled": True, "source_shape": "rounded", "plot_shape": "rounded",
                  "layout": [.62, .08 + min(.3, len(records)*.08), .32, .32]}
        records.append(record)
    elif record is None:
        abort("unknown_target", "找不到指定的放大图。")

    if request.action == "delete":
        records.remove(record)
    elif request.action in {"hide", "show"}:
        record["enabled"] = request.action == "show"
    else:
        if request.source_curve:
            model, graph, graph_key = projection(doc)
            adapter = Graph(model, graph_key, graph)
            found = adapter.resolve(request.source_curve)
            if len(found) != 1 or adapter.targets[found[0]].kind != "curve":
                abort("invalid_inset", "放大区域的坐标归属需指定一条原始曲线。")
            source = next(s for s in model["plots"] if s["y_col"] == adapter.targets[found[0]].refs["y"])
            old_range = record.get("range")
            if old_range and request.range is None and record.get("source_id") != source["id"]:
                abort("invalid_inset_range", "更换坐标归属时请同时指定新范围。")
            record["source_id"] = source["id"]
        if request.range:
            record["range"] = span(doc, request.range, record.get("source_id"))
            record["preserve_transformed_range"] = True
        for field in ("source_shape", "plot_shape", "layout", "manual_connection", "endpoints"):
            value = getattr(request, field)
            if value is not None:
                record[field] = value
        if request.endpoints:
            record["manual_connection"] = True
        for field in ("source_style", "plot_style", "connector_style"):
            value = getattr(request, field)
            if value:
                record.setdefault(field, {}).update(value.model_dump(exclude_none=True))

    if before != after:
        if request.action in {"delete", "hide"} and after["selected"] == key:
            after["selected"] = None
        def restore():
            try:
                group.restore(after, defer_new=True)
            except Exception:
                group.restore(before)
                raise
        group.edit("AI 局部放大", restore)
    return {"inset_id": key, "insets": info(doc)}
