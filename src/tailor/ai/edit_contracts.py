"""Compact request schemas; inspect advertises the fields for each object."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StringConstraints, model_validator

from tailor.ai.contracts import Options

Name = Annotated[str, StringConstraints(min_length=1, max_length=256)]
PathName = Annotated[str, StringConstraints(min_length=1, max_length=4096)]
Version = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Edit(Options):
    targets: Annotated[list[Name], Field(min_length=1, max_length=128)]
    changes: Annotated[dict[Name, JsonValue], Field(min_length=1, max_length=40)]


class ProjectSelection(Options):
    file_path: PathName | None = None
    session_id: Name | None = None
    version: Version | None = None


class SaveRequest(ProjectSelection):
    output_path: PathName | None = None
    open_result: bool = True
    discard_draft: bool = False

    @model_validator(mode="after")
    def discard_only(self):
        if self.discard_draft and self.output_path:
            raise ValueError("丢弃草稿与另存为不能同时执行。")
        return self


class ModifyRequest(ProjectSelection):
    graph: Name | None = None
    patches: Annotated[list[Edit], Field(min_length=1, max_length=100)]
    output_path: PathName | None = None
    open_result: bool = True
    return_preview: bool = False
    preview_preset: Literal["compact", "standard", "detail"] = "compact"

    @model_validator(mode="after")
    def bounded_batch(self):
        if sum(len(p.targets) * len(p.changes) for p in self.patches) > 1000:
            raise ValueError("每次最多修改 1000 个对象字段。")
        return self


class ThemeRequest(ProjectSelection):
    theme: Name
    graph: Name | None = None
    output_path: PathName | None = None
    open_result: bool = True
    return_preview: bool = True
    preview_preset: Literal["compact", "standard", "detail"] = "compact"


class PaletteRequest(ProjectSelection):
    palette: Name
    focus_index: Annotated[int, Field(strict=True, ge=0, le=64)] | None = None
    graph: Name | None = None
    output_path: PathName | None = None
    open_result: bool = True
    return_preview: bool = True
    preview_preset: Literal["compact", "standard", "detail"] = "compact"


class ExportRequest(ProjectSelection):
    graph: Name | None = None
    format: Literal["png", "svg", "pdf", "data_csv", "parameters_csv", "residuals_csv"]
    output_path: PathName | None = None
    fits: Annotated[list[Name], Field(min_length=1, max_length=128)] | Literal["all"] | None = None
    dpi: Annotated[int, Field(strict=True, ge=72, le=1200)] | None = None
    background: Literal["graph", "transparent"] | None = None
