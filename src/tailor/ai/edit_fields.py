"""Field validation for stored native Curve attributes."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, TypeAdapter, ValidationError

from tailor.ai.inspection import InputError

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Text = Annotated[str, StringConstraints(max_length=1024)]
Family = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Pattern = Literal["solid", "dash", "dot", "dashdot", "dashdotdot", "longdash", "shortdash"]
Point = tuple[float, float]
Labels = Annotated[list[Text], Field(max_length=500)]
TickPairs = Annotated[list[tuple[float, Text]], Field(max_length=500)]
TickText = Annotated[dict[str, Text], Field(max_length=500)]


def number(low, high, kind=float):
    return Annotated[kind, Field(ge=low, le=high, allow_inf_nan=False)] if kind is float else Annotated[kind, Field(ge=low, le=high)]


CURVE = dict(
    color=Color, opacity=number(0, 1), line_width=number(.1, 20), line_style=Pattern,
    mode=Literal["line", "scatter", "line_scatter", "area", "step", "stem"],
    marker=Literal["o", "s", "t", "d", "+", "x", "star"], marker_size=number(1, 30),
    marker_fill=bool, marker_step=number(1, 10000, int), cap=Literal["round", "flat", "square"],
    join=Literal["round", "bevel", "miter"], fill=bool, fill_color=Color, step_mode=bool,
)
FONT = dict(family=Family, size=number(6, 48), color=Color, bold=bool, italic=bool, underline=bool,
            align=Literal["left", "center", "right"], spacing=number(.5, 3),
            text_orientation=Literal["horizontal", "ccw90", "cw90"],
            text_fill=Color | Literal[""], text_fill_opacity=number(0, 1))
AXIS = dict(
    min=float | None, max=float | None, log=bool, inverted=bool,
    line_visible=bool, ticks_visible=bool, labels=bool, title_visible=bool,
    title=Text, color=Color, axis_width=number(.1, 20),
    major_count=number(2, 100, int), major=Annotated[float, Field(gt=0, allow_inf_nan=False)] | None,
    minor_count=number(0, 20, int), major_visible=bool, minor_visible=bool,
    tick_length=number(0, 20), minor_length=number(0, 20), direction=Literal["in", "out"],
    notation=Literal["auto", "fixed", "scientific"], precision=number(0, 12, int),
    prefix=Text, suffix=Text, tick_angle=number(-90, 90),
    factor_text=Text, factor_side=Literal["left", "right"],
    axis_type=Literal["numeric", "category", "datetime"],
    date_format=Literal["yyyy-MM-dd", "HH:mm:ss", "yyyy-MM-dd HH:mm"],
    category_custom=Labels, custom_ticks=TickPairs, tick_text=TickText,
    grid=bool, minor_grid=bool, grid_count=number(0, 100, int), minor_grid_count=number(0, 100, int),
    grid_color=Color, grid_width=number(.1, 3), grid_style=Pattern, grid_opacity=number(0, 1),
)
for target in ("title", "ticks", "factor"):
    AXIS.update({f"{target}_font.{key}": spec for key, spec in FONT.items()})

LEGEND = dict(
    visible=bool, position=Literal["upper_right", "upper_left", "lower_left", "lower_right"] | Point,
    columns=number(1, 20, int), spacing=number(0, 60), border=bool, background=bool,
)
for target, fields in (("font", FONT), ("border", {"color": Color, "opacity": number(0, 1), "line_width": number(.1, 20), "line_style": Pattern}), ("background", {"color": Color, "opacity": number(0, 1)})):
    LEGEND.update({f"{target}.{key}": spec for key, spec in fields.items()})

ROW = dict(text=Text, visible=bool, order=number(0, 999, int), action=Literal["delete", "match"], match=Text)
ROW.update({f"font.{key}": spec for key, spec in FONT.items()})
ROW.update({f"sample.{key}": spec for key, spec in CURVE.items() if key in {"mode", "color", "line_width", "line_style", "marker", "marker_size", "marker_fill", "opacity"}})
ERROR = dict(x_visible=bool, y_visible=bool, cap=number(0, 20), width=number(.1, 10), color=Color | Literal[""])
ANNOTATION = dict(text=Text, anchor=Literal["left", "right", "canvas"], points=tuple[float,float,float,float],
                  color=Color, fill=Color | Literal[""], width=number(.1,20), size=number(6,72),
                  family=Family, bold=bool, visible=bool, locked=bool, rotation=number(-180,180),
                  linestyle=Pattern, fill_opacity=number(0,1), order=number(0,499,int),
                  action=Literal["delete", "duplicate"], offset=Point)
ANNOTATION.update({f"font.{key}": spec for key, spec in FONT.items()})


def describe(fields):
    return {name: TypeAdapter(spec).json_schema() for name, spec in fields.items()}


def validate(fields, changes):
    from math import isfinite

    result = {}
    for name, value in changes.items():
        if name not in fields:
            raise InputError("unsupported_field", f"当前对象不支持字段 {name}。")
        try:
            spec = fields[name]
            if name == "custom_ticks" and isinstance(value, list):
                value = [tuple(item) if isinstance(item, list) else item for item in value]
            elif isinstance(value, list) and name not in {"category_custom", "custom_ticks"}:
                value = tuple(value)
            parsed = TypeAdapter(spec).validate_python(value, strict=True)
            values = parsed if isinstance(parsed, tuple) else (parsed,)
            if any(isinstance(v, float) and not isfinite(v) for v in values):
                raise ValueError("nonfinite")
        except (ValidationError, ValueError, OverflowError):
            raise InputError("invalid_field", f"字段 {name} 的类型或取值无效。") from None
        result[name] = parsed
    return result
