"""Workbook parsing shared by the import preview and the existing reader."""

import pandas as pd

from tailor.column_titles import letters


def excel_frame(source, sheet, options, *, preview=False):
    from tailor.csv_format_dialog import PREVIEW_ROWS

    header = options["header"]
    if isinstance(header, bool):  # Older callers passed a checkbox value.
        header = 0 if header else None
    start = options.get("skiprows", 0)
    end = options.get("skipfooter", 0)
    frame = pd.read_excel(
        source, sheet_name=sheet, header=header, skiprows=start,
        skipfooter=0 if preview else end,
        nrows=PREVIEW_ROWS + end if preview else None,
    )
    if preview:
        if end:
            frame = frame.iloc[:max(0, len(frame) - end)]
        frame = frame.iloc[:PREVIEW_ROWS]
    if header is None:
        frame.columns = [letters(i) for i in range(len(frame.columns))]
    return frame


def read_excel(filename, options):
    from tailor.data_model import DataModel
    from tailor.single_sheet import from_dataframe

    frame = excel_frame(filename, options["excel_sheet"], options)
    for column in frame.select_dtypes(include=["datetime"]).columns:
        series = frame[column]
        frame[column] = series.dt.strftime("%Y-%m-%d %H:%M:%S").where(series.notna(), "")
    normalizer = DataModel()
    names, used = [], set()
    for column in frame.columns:
        base = normalizer.normalize_column_name(str(column)) or "column"
        name, suffix = base, 2
        while name in used:
            name = f"{base}_{suffix}"
            suffix += 1
        names.append(name)
        used.add(name)
    frame.columns = names
    data = from_dataframe(frame)
    data.excel_sheet_name = options["excel_sheet"]
    return data
