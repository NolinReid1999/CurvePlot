"""Structured inputs for the built-in Curve analysis methods."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from tailor.ai.contracts import Options
from tailor.ai.edit_contracts import Name, PathName, ProjectSelection
from tailor.ai.edit_fields import Color, number

FIT_MODELS = (
    "linear", "quadratic", "polynomial_3", "polynomial_4", "polynomial_5", "polynomial_6",
    "gaussian", "lorentzian", "exponential", "sine", "damped_sine",
    "smoothing_spline_2", "smoothing_spline_3", "smoothing_spline_4", "smoothing_spline_5",
)


class Band(Options):
    enabled: bool = True
    level: number(50, 99.9) = 95
    color: Color | None = None
    opacity: number(0, 1) = .18


class ErrorBars(Options):
    x_column: Name | None = None
    y_column: Name | None = None
    x_visible: bool | None = None
    y_visible: bool | None = None
    cap: number(0, 20) | None = None
    width: number(.1, 10) | None = None
    color: Color | Literal[""] | None = None


class Scope(Options):
    mode: Literal["all", "x", "visible", "rows"] = "all"
    limits: tuple[float, float] | None = None
    rows: tuple[int, int] | None = None

    @model_validator(mode="after")
    def bounds(self):
        from math import isfinite

        if (self.limits is not None) != (self.mode == "x") or (self.rows is not None) != (self.mode == "rows"):
            raise ValueError("x 需提供 limits；rows 需提供从 1 开始的行范围。")
        if self.limits and (not all(map(isfinite, self.limits)) or self.limits[0] >= self.limits[1]):
            raise ValueError("X 范围须为递增有限数值。")
        if self.rows and not 1 <= self.rows[0] <= self.rows[1]:
            raise ValueError("行范围须从 1 开始且递增。")
        return self


class AnalysisRequest(ProjectSelection):
    graph: Name | None = None
    output_path: PathName | None = None
    open_result: bool = True


class FitRequest(AnalysisRequest):
    graph: Name
    curves: Annotated[list[Name], Field(min_length=1, max_length=16)]
    model: Name
    scope: Scope = Field(default_factory=Scope)
    confidence: Band | None = None
    prediction: Band | None = None
    error_bars: ErrorBars | None = None


class OverlayRequest(AnalysisRequest):
    graph: Name
    curve: Name
    fit_id: Name | int | None = None
    confidence: Band | None = None
    prediction: Band | None = None
    error_bars: ErrorBars | None = None


class Column(Options):
    sheet_id: int
    column_id: Name
    x_column_id: Name | None = None


class ProcessRequest(AnalysisRequest):
    columns: Annotated[list[Column], Field(max_length=32)] = Field(default_factory=list)
    curves: Annotated[list[Name], Field(max_length=32)] = Field(default_factory=list)
    method: Name
    scope: Scope = Field(default_factory=Scope)
    options: Annotated[dict[Name, JsonValue], Field(max_length=12)] = Field(default_factory=dict)
    draw: bool = False

    @model_validator(mode="after")
    def targets(self):
        if bool(self.columns) == bool(self.curves):
            raise ValueError("columns 与 curves 请选择一组。")
        if (self.curves or self.draw or self.scope.mode == "visible") and not self.graph:
            raise ValueError("曲线、绘图和可见范围操作需指定普通图形。")
        return self
