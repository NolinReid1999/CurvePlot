"""Detect a data region before applying Curve's normal column conversions."""

import codecs
import csv
import hashlib
import io
import math
import re
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

import numpy as np
import pandas as pd

from tailor.column_titles import letters
from tailor.csv_options import convert_import_columns

FORMATS = {".csv", ".txt", ".xlsx", ".xls"}
DELIMITERS = (",", "\t", ";", "|", " ")
INSTRUMENT_LINE = re.compile(
    r"^(?:[#%]|(?:instrument|device|serial(?: number)?|model|仪器|设备|序列号|型号)\s*[:：=])",
    re.IGNORECASE,
)
ISO_DATE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T].*)?$")


class InputError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def missing(value):
    return (
        value is None
        or (isinstance(value, str) and not value.strip())
        or bool(pd.isna(value))
    )


def finite(value):
    if isinstance(value, (bool, date, time)) or missing(value):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def cell_text(value):
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def nonblank(values):
    return any(not missing(value) for value in values)


def header_candidate(values, width):
    return (
        len(values) == width
        and all(
            isinstance(value, str) and value.strip() and not finite(value)
            for value in values
        )
        and not any(INSTRUMENT_LINE.match(value.strip()) for value in values)
    )


def decode_text(raw):
    if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        choices = ("utf-32",)
    elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        choices = ("utf-16",)
    elif raw.startswith(codecs.BOM_UTF8):
        choices = ("utf-8-sig",)
    else:
        choices = ("utf-8", "gb18030")
    for encoding in choices:
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text, encoding
    raise InputError(
        "encoding", "无法识别文本编码。请使用 UTF-8、带 BOM 的 UTF-16/32 或 GB18030。"
    )


def text_records(text, delimiter):
    with io.StringIO(text, newline="") as stream:
        reader = csv.reader(
            stream, delimiter=delimiter, skipinitialspace=delimiter == " ", strict=True
        )
        while True:
            row = reader.line_num + 1
            try:
                values = next(reader)
            except StopIteration:
                return
            if delimiter == " ":
                values = [value for value in values if value]
            yield row, values


def detect_delimiter(text):
    # Restrict delimiter scoring to the prefix; parse the selected dialect once.
    from itertools import islice

    sample = "".join(islice(io.StringIO(text), 160))
    try:
        preferred = (
            csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
        )
    except csv.Error:
        preferred = ","

    def score(delimiter):
        try:
            numeric_widths = {}
            for _, values in text_records(sample, delimiter):
                if len(values) > 1 and any(finite(value) for value in values):
                    numeric_widths[len(values)] = numeric_widths.get(len(values), 0) + 1
            count, width = max(
                ((count, width) for width, count in numeric_widths.items()),
                default=(0, 0),
            )
            return count, delimiter == preferred, width
        except csv.Error:
            return -1, False, 0

    return max(DELIMITERS, key=score)


def locate_region(records):
    for index, (_, values) in enumerate(records):
        if (
            values
            and isinstance(values[0], str)
            and INSTRUMENT_LINE.match(values[0].strip())
        ):
            continue
        if any(finite(value) for value in values):
            width = len(values)
            # A single numeric token on a one-field metadata line is ambiguous
            # when the following row clearly begins a wider data block.
            if width == 1 and index + 1 < len(records):
                following = records[index + 1 : index + 3]
                if any(
                    len(fields) > 1 and any(finite(v) for v in fields)
                    for _, fields in following
                ):
                    continue
            return index, width
    raise InputError("no_numeric_data", "未找到包含有效数值的数据行。")


def workbook_records(raw, requested):
    with pd.ExcelFile(io.BytesIO(raw)) as workbook:
        names = workbook.sheet_names
        if requested is not None and requested not in names:
            raise InputError("sheet_not_found", "找不到指定的 Excel 工作表。")
        for name in [requested] if requested is not None else names:
            frame = workbook.parse(
                name, header=None, dtype=object, keep_default_na=False
            )
            records = [
                (index, list(values))
                for index, values in enumerate(
                    frame.itertuples(index=False, name=None), 1
                )
            ]
            try:
                locate_region(records)
            except InputError:
                if requested is not None:
                    raise
                continue
            return records, name, names
    raise InputError("no_numeric_data", "工作簿中未找到包含有效数值的数据工作表。")


def data_frame(records, width):
    values = []
    padded = 0
    for number, fields in records:
        if len(fields) > width:
            raise InputError(
                "row_width",
                f"第 {number} 行有 {len(fields)} 列，数据区预期 {width} 列。",
            )
        padded += len(fields) < width
        values.append(
            [
                None
                if missing(value)
                else cell_text(value)
                if isinstance(value, (date, time))
                else value
                for value in fields
            ]
            + [None] * (width - len(fields))
        )
    raw = pd.DataFrame(values, dtype=object)
    converted = convert_import_columns(raw)
    stats = []
    numeric_rows = np.zeros(len(raw), dtype=bool)
    for column in raw:
        original = raw[column]
        numeric = pd.to_numeric(converted[column], errors="coerce")
        valid = np.isfinite(numeric.to_numpy(dtype=float, na_value=np.nan))
        valid &= ~original.map(
            lambda value: isinstance(value, (bool, np.bool_))
        ).to_numpy()
        numeric_rows |= valid
        absent = original.isna()
        invalid = int((~valid & ~absent).sum())
        count = int(valid.sum())
        if count and not invalid:
            # Keep exact large integers when missing values would otherwise
            # make pandas promote the whole column to float.
            present = original[~absent]
            if (
                pd.api.types.is_float_dtype(numeric.dtype)
                and numeric.abs().max() >= 2**53
            ):
                integers = present.map(
                    lambda value: re.fullmatch(r"[+-]?\d+", str(value)) is not None
                )
                if any(abs(int(value)) > 2**53 for value in present[integers]):
                    converted[column] = pd.Series(
                        [
                            None
                            if missing(value)
                            else int(value)
                            if re.fullmatch(r"[+-]?\d+", str(value))
                            else float(value)
                            for value in original
                        ],
                        dtype=object,
                    )
        else:
            converted[column] = original
        kind = "empty"
        if count:
            kind = "mixed" if invalid else "number"
        elif invalid:
            present = original[~absent]
            if present.map(lambda value: isinstance(value, (bool, np.bool_))).all():
                kind = "boolean"
            elif present.map(
                lambda value: isinstance(value, str) and ISO_DATE.fullmatch(value)
            ).all():
                kind = (
                    "datetime"
                    if pd.to_datetime(present, errors="coerce", format="mixed")
                    .notna()
                    .all()
                    else "text"
                )
            else:
                kind = "text"
        stats.append(
            {
                "id": letters(column),
                "type": kind,
                "numeric_values": count,
                "missing_values": int(absent.sum()),
                "non_numeric_values": invalid,
            }
        )
    return converted, stats, padded, int(numeric_rows.sum())


@dataclass
class Inspection:
    path: Path
    digest: str
    sheet: str | None
    leading: list
    width: int
    frame: pd.DataFrame
    numeric_columns: list[int]
    summary: dict

    def column_names(self, header_mode=None, header_row=None, column_names=None):
        if header_mode is None:
            if self.summary["requires_header_choice"]:
                raise InputError(
                    "header_choice_required",
                    "请先选择使用指定行、自定义列名或 Curve 默认列名。",
                )
            header_mode = (
                "file_row" if self.summary["recommended_header_row"] else "default"
            )
            header_row = self.summary["recommended_header_row"]
        if header_mode == "default" and header_row is None and column_names is None:
            return [letters(index) for index in range(self.width)]
        if (
            header_mode == "file_row"
            and header_row is not None
            and column_names is None
        ):
            for number, values in self.leading:
                if number == header_row and header_candidate(values, self.width):
                    return [value.strip() for value in values]
            raise InputError(
                "invalid_header", "指定表头行不在数据起点之前，或内容与数据列不匹配。"
            )
        if (
            header_mode == "custom"
            and header_row is None
            and column_names is not None
            and len(column_names) == self.width
            and all(name.strip() for name in column_names)
        ):
            return [name.strip() for name in column_names]
        raise InputError(
            "invalid_header", "表头选项不完整，或自定义列名的数量与数据列不一致。"
        )


def inspect(path, sheet=None, *, expected_digest=None):
    extension = path.suffix.lower()
    if extension not in FORMATS:
        raise InputError("unsupported_format", "支持 CSV、TXT、XLSX 和 XLS。")
    try:
        raw = path.read_bytes()
    except OSError:
        raise InputError(
            "file_access", "无法读取输入文件，请检查文件是否仍存在及读取权限。"
        ) from None
    digest = hashlib.sha256(raw).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise InputError("stale_analysis", "源文件自分析后已改变，请重新分析。")
    encoding = delimiter = None
    sheet_names = []
    if extension in {".xlsx", ".xls"}:
        records, sheet, sheet_names = workbook_records(raw, sheet)
    else:
        if sheet is not None:
            raise InputError("invalid_sheet", "只有 Excel 文件支持指定工作表。")
        text, encoding = decode_text(raw)
        delimiter = detect_delimiter(text)
        try:
            records = [
                (row, values) for row, values in text_records(text, delimiter) if values
            ]
        except csv.Error as error:
            raise InputError(
                "parse_error", "文本文件包含未闭合引号或无效分隔结构。"
            ) from error
    start, width = locate_region(records)
    leading = [record for record in records[:start] if nonblank(record[1])]
    data, stats, padded, valid_rows = data_frame(records[start:], width)
    candidates = [row for row, values in leading if header_candidate(values, width)]
    recommended = leading[-1][0] if leading and leading[-1][0] in candidates else None
    choices = len(leading) > 1 or bool(leading and recommended is None)
    names = (
        leading[-1][1]
        if recommended is not None
        else [letters(index) for index in range(width)]
    )
    for stat, name in zip(stats, names, strict=True):
        stat["name"] = cell_text(name)[:120]
    numeric = [stat["id"] for stat in stats if stat["numeric_values"]]
    summary = {
        "file_name": path.name,
        "format": extension[1:],
        "sheet": sheet,
        "worksheets": sheet_names[:30],
        "worksheet_count": len(sheet_names),
        "encoding": encoding,
        "delimiter": delimiter,
        "data_start_row": records[start][0],
        "non_data_row_count": len(leading),
        "non_data_rows": [
            {
                "row": number,
                "cells": [cell_text(value)[:100] for value in values[:12]],
                "cell_count": len(values),
                "header_candidate": number in candidates,
            }
            for number, values in leading[:20]
        ],
        "header_preview_truncated": len(leading) > 20
        or any(len(values) > 12 for _, values in leading[:20]),
        "header_candidates": candidates[-20:],
        "recommended_header_row": recommended,
        "requires_header_choice": choices,
        "row_count": len(data),
        "valid_numeric_row_count": valid_rows,
        "column_count": width,
        "numeric_column_count": len(numeric),
        "columns": stats[:100],
        "columns_truncated": len(stats) > 100,
        "recommended_xy": {
            "x": numeric[0] if len(numeric) > 1 else None,
            "y": numeric[1:101] if len(numeric) > 1 else numeric,
            "y_truncated": len(numeric) > 101,
            "generate_x": len(numeric) == 1,
        },
        "short_rows_padded": padded,
        "preview": [
            [None if missing(value) else cell_text(value)[:60] for value in row]
            for row in data.iloc[:3, :8].itertuples(index=False, name=None)
        ],
    }
    return Inspection(
        path,
        digest,
        sheet,
        leading,
        width,
        data,
        [index for index, stat in enumerate(stats) if stat["numeric_values"]],
        summary,
    )


def cache_inspection(inspection):
    """Handoff for bounded, already parsed tables; preserve per-column dtypes."""
    import json

    if inspection.frame.size > 250_000:
        return None
    try:
        encoded = json.dumps({
            "sheet": inspection.sheet, "leading": inspection.leading,
            "width": inspection.width, "numeric_columns": inspection.numeric_columns,
            "summary": inspection.summary,
            "columns": [(str(series.dtype), series.tolist()) for _, series in inspection.frame.items()],
        }, ensure_ascii=False, separators=(",", ":")).encode()
    except TypeError:
        return None
    return encoded if len(encoded) <= 8 * 1024 * 1024 else None


def read_cached_inspection(source, cached, expected_digest):
    import json

    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_digest:
            raise InputError("stale_analysis", "源文件自分析后已改变，请重新分析。")
    data = json.loads(cached.read_bytes())
    frame = pd.DataFrame({index: pd.Series(values, dtype=dtype)
                          for index, (dtype, values) in enumerate(data["columns"])})
    return Inspection(source, expected_digest, data["sheet"], data["leading"],
                      data["width"], frame, data["numeric_columns"], data["summary"])
