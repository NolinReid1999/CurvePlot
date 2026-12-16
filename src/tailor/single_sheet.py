"""Replace or append worksheet data and migrate older multi-sheet projects."""

import copy
import json
import re
from types import SimpleNamespace

from PySide6 import QtCore

from tailor.qdata_model import QDataModel


def overwrite_import(sheet, data, origin=""):
    """Import at A, preserving positional identities and one structural undo."""
    model = sheet.model
    from tailor.element_actions import combine, remove_column_graphs, rollback
    from tailor.result_pages import delete_fit, refresh_processing
    from tailor.spreadsheet_model import Edit

    history = list(model._history[:model._cursor])
    previous = list(model.columnLabels())
    incoming = list(data.get_column_labels())
    if not incoming or not data.num_rows():
        raise ValueError("新文件没有可导入的数据，已保留原表。")
    removed = set(previous[len(incoming):])
    keys = previous[:len(incoming)]

    def apply():
        target = model.data_model
        for _ in range(len(incoming) - len(keys)):
            keys.append(target._create_new_column_label())
        replacement = data._data.copy()
        replacement.columns = keys
        target._data = replacement.reset_index(drop=True)
        target._hidden_rows.clear()
        target._cell_formulas.clear()
        target._cell_errors.clear()
        target._calculated_column_expression.clear()
        target._is_calculated_column_valid.clear()
        target._excluded.clear()
        target._col_names.clear()
        model._metadata.clear()
        for i, (old, key) in enumerate(zip(incoming, keys, strict=True)):
            original = data.get_column_name(old)
            base = data.normalize_column_name(original) or "Column"
            name, n = base, 2
            while name in target._col_names.values():
                name = f"{base}_{n}"
                n += 1
            target._col_names[key] = name
            model._metadata[key] = {
                "source": origin if i == 0 else json.dumps({"import": origin, "result_x": keys[0]}, ensure_ascii=False),
                "import_name": original, "comment": original,
                "role": "X" if i == 0 else "Y" if i == 1 else "none",
                "format": "numeric" if data._data[old].dtype.kind in "biufc" else "text",
            }

    def replace():
        model.beginResetModel()
        try:
            apply()
        finally:
            model.endResetModel()

    try:
        for plot in sheet.main_window.get_plots():
            if plot.data_sheet is sheet:
                for record in tuple(plot.fit_records):
                    delete_fit(SimpleNamespace(plot=plot, record=record), delete_data=False)
        remove_column_graphs(sheet.main_window, sheet, removed)
        if not model._structural("替换工作表数据", replace):
            raise ValueError("导入超过撤销内存上限，已保留原表。")
    except Exception:
        rollback(model, history)
        raise
    edit = model._history[model._cursor - 1]

    def sync(action):
        if action() is False:
            return False
        refresh_processing(sheet.main_window)
        return True

    model._history[model._cursor - 1] = Edit(
        edit.label, lambda: sync(edit.backward), lambda: sync(edit.forward), edit.size
    )
    combine(model, history, "导入并替换工作表数据")
    refresh_processing(sheet.main_window)
    sheet._last_imported_keys = keys
    return keys


def insert_import_x(sheet):
    """Reserve the actual col1 identifier for a new empty X column."""
    from tailor.analysis_records import input_references, input_signature, records, stale
    from tailor.column_identity import ColumnKeyChange
    from tailor.result_pages import refresh_processing
    from tailor.spreadsheet_model import Edit

    model = sheet.model
    data = model.data_model
    existing = set(model.columnLabels())
    key = "col1"
    forward = backward = None
    previous_results = {}
    if key in existing:
        counter = data._new_col_num + 1
        replacement = f"col{counter}"
        while replacement in existing:
            counter += 1
            replacement = f"col{counter}"
        forward = ColumnKeyChange(sheet, key, replacement)
        backward = ColumnKeyChange(sheet, replacement, key)
        for record in records(sheet.main_window):
            recipe = record["recipe"]
            try:
                refs = input_references(sheet.main_window, recipe)
            except (KeyError, ValueError, TypeError):
                continue
            mapped = forward.payload(refs)
            if (mapped != refs or forward.payload(recipe, sheet.id) != recipe) and not stale(sheet.main_window, record):
                previous_results[recipe["id"]] = mapped

    def reseal_processing():
        if not previous_results:
            return
        cache = {}
        for metadata in model._metadata.values():
            try:
                payload = json.loads(metadata.get("source", ""))
                recipe = payload.get("recipe")
            except (ValueError, AttributeError, TypeError):
                continue
            if not recipe or recipe["id"] not in previous_results:
                continue
            if recipe["id"] not in cache:
                cache[recipe["id"]] = input_signature(sheet.main_window, recipe, refs=previous_results[recipe["id"]])
            recipe["signature"] = cache[recipe["id"]]
            metadata["source"] = json.dumps(payload, ensure_ascii=False)

    def insert():
        model.beginResetModel()
        try:
            if forward is not None:
                data._new_col_num = counter
                forward.worksheet()
            else:
                data._new_col_num = max(1, data._new_col_num)
            names = set(data._col_names.values())
            name, suffix = key, 2
            while name in names:
                name = f"{key}_{suffix}"
                suffix += 1
            data._data.insert(0, key, float("nan"))
            data._col_names[key] = name
            for entry in model._metadata.values():
                if entry.get("role") == "X":
                    entry["role"] = "none"
            model._metadata[key] = {"role": "X"}
            reseal_processing()
        finally:
            model.endResetModel()

    if not model._structural("在最左侧添加列并作为X", insert,
                             changed_columns={key}, result_columns=1):
        return False
    if forward is not None:
        forward.plots()
        base_edit = model._history[model._cursor - 1]

        def undo():
            if sheet.main_window.get_plots_which_use_columns(sheet, [key]):
                model.editRejected.emit("新增 X 列仍被图形引用，请先移除相关图形。")
                return False
            backward.plots()
            if base_edit.backward() is False:
                forward.plots()
                return False
            refresh_processing(sheet.main_window)
            return True

        def redo():
            if base_edit.forward() is False:
                return False
            forward.plots()
            refresh_processing(sheet.main_window)
            return True

        model._history[model._cursor - 1] = Edit(base_edit.label, undo, redo, base_edit.size)
    refresh_processing(sheet.main_window)
    sheet.main_window.mark_project_dirty()
    return True


def append_import(sheet, data, origin="", *, columns=None, use_header=True):
    from tailor.column_titles import letters

    model = sheet.model
    target = model.data_model
    added = []
    incoming = list(data.get_column_labels())
    placeholders = []
    if columns is not None:
        if any(not 0 <= index < len(incoming) for index in columns):
            raise ValueError("所选列不存在，已保留原工作表。")
        incoming = [incoming[index] for index in columns]
        if not incoming:
            sheet._last_imported_keys = []
            return []
        if any(not data._data[key].notna().any() for key in incoming):
            raise ValueError("所选列中包含空列，已保留原工作表。")
        formula_columns = {address.rsplit(":", 1)[0] for address in target._cell_formulas}
        formula_columns.update(ref[0] for record in target._cell_formulas.values()
                               for ref in record["refs"].values())
        for position, (key, name, default_role) in enumerate(
            zip(model.columnLabels()[:2], ("x", "y"), ("X", "Y"))
        ):
            metadata = model._metadata.get(key, {})
            defaults = {"role": default_role, "title": letters(position)}
            if (model.columnName(position) != name
                or any(value and value != defaults.get(field)
                       for field, value in metadata.items())
                or target._data[key].notna().any()
                or target._excluded.get(key)
                or target.is_calculated_column(key)
                or key in formula_columns
                or sheet.main_window.get_plots_which_use_columns(sheet, [key])
                or sheet.main_window.get_columns_which_use_columns(sheet, [key])):
                continue
            placeholders.append(position)
            if len(placeholders) == len(incoming):
                break

    def apply():
        rows = max(model.rowCount(), data.num_rows())
        if rows > model.rowCount():
            QDataModel.insertRows(model, model.rowCount(), rows - model.rowCount())
        first = model.columnCount()
        extra = len(incoming) - len(placeholders)
        if extra:
            QDataModel.insertColumns(model, first, extra)
        destinations = [*placeholders, *range(first, first + extra)]
        written = {model.columnLabel(column) for column in destinations}
        occupied = {name for key, name in target._col_names.items() if key not in written}
        for column, old in zip(destinations, incoming, strict=True):
            key = model.columnLabel(column)
            added.append(key)
            original = data.get_column_name(old)
            display_name = original if use_header else letters(column)
            base = target.normalize_column_name(display_name) or "Column"
            name, n = base, 2
            while name in occupied:
                name = f"{base}_{n}"
                n += 1
            occupied.add(name)
            role = model.column_metadata(column)["role"] if column in placeholders else "none"
            target._col_names[key] = name
            target._data[key] = (
                data._data[old].reset_index(drop=True).reindex(range(rows))
            )
            metadata = {
                "source": origin,
                "import_name": original,
                "role": role if columns is not None else "X" if len(added) == 1 else "Y",
                "format": "numeric"
                if data._data[old].dtype.kind in "biufc"
                else "text",
            }
            if columns is not None:
                metadata["comment"] = display_name
            model._metadata[key] = metadata
        if added and columns is None:
            for key in added[1:]:
                model._metadata[key]["source"] = json.dumps(
                    {"import": origin, "result_x": added[0]}, ensure_ascii=False
                )
        model._notify_data()
        model.headerDataChanged.emit(
            QtCore.Qt.Horizontal, 0, max(0, model.columnCount() - 1)
        )

    if not model._structural("导入并追加列", apply):
        raise ValueError("导入超过当前撤销内存上限，原表已保留，请拆分文件。")
    sheet._last_imported_keys = added
    return added


def migrate_project(project):
    sheets = project.get("sheets", [])
    if len(sheets) <= 1:
        if sheets:
            sheets[0]["default_sheet"] = True
        return project
    project = copy.deepcopy(project)
    sheets = project["sheets"]
    main = sheets[0]
    sid = main["id"]
    mapping = {}
    names = {}
    counter = max([s.get("new_col_num", 0) for s in sheets] + [0])
    used = set(main["data"])
    used_names = set(main["col_names"].values())
    rows = max(len(v) for s in sheets for v in s["data"].values())
    for sheet in sheets:
        for key in sheet["data"]:
            if sheet is main:
                new = key
            else:
                counter += 1
                new = f"col{counter}"
                while new in used:
                    counter += 1
                    new = f"col{counter}"
            used.add(new)
            mapping[(sheet["id"], key)] = new
            name = sheet["col_names"][key]
            base = name
            n = 2
            if sheet is not main:
                while name in used_names:
                    name = f"{base}_{n}"
                    n += 1
                used_names.add(name)
            names[(sheet["id"], sheet["col_names"][key])] = name
    column_fields = {
        "x",
        "y",
        "x_col",
        "y_col",
        "x_err_col",
        "y_err_col",
        "column_id",
        "xkey",
        "key",
        "column",
        "result_x",
    }

    def remap(value, context=None, field=""):
        if isinstance(value, list):
            if (
                len(value) >= 2
                and isinstance(value[0], int)
                and isinstance(value[1], str)
                and (value[0], value[1]) in mapping
            ):
                return [
                    sid,
                    mapping[(value[0], value[1])],
                    *[remap(v, context, field) for v in value[2:]],
                ]
            return [remap(v, context, field) for v in value]
        if isinstance(value, dict):
            context = value.get("data_sheet_id", value.get("sheet", context))
            result = {}
            for k, v in value.items():
                if (
                    k in {"data_sheet_id", "sheet"}
                    and isinstance(v, int)
                    and any(old == v for old, _ in mapping)
                ):
                    result[k] = sid
                elif k in column_fields and isinstance(v, str):
                    result[k] = mapping.get((context, v), v)
                else:
                    result[k] = remap(v, context, k)
            return result
        return value

    combined = {
        k: {}
        for k in (
            "data",
            "col_names",
            "column_metadata",
            "calculated_column_expression",
            "excluded",
        )
    }
    for sheet in sheets:
        source_x = next(
            (
                k
                for k, m in sheet.get("column_metadata", {}).items()
                if m.get("role") == "X"
            ),
            None,
        )
        for old, values in sheet["data"].items():
            new = mapping[(sheet["id"], old)]
            combined["data"][new] = values + [None] * (rows - len(values))
            combined["col_names"][new] = names[(sheet["id"], sheet["col_names"][old])]
            meta = copy.deepcopy(sheet.get("column_metadata", {}).get(old, {}))
            source = meta.get("source", "")
            try:
                payload = remap(json.loads(source), sheet["id"]) if source else {}
            except (ValueError, TypeError):
                payload = {"import": source}
            if source_x and old != source_x:
                payload["result_x"] = mapping[(sheet["id"], source_x)]
            if payload:
                meta["source"] = json.dumps(payload, ensure_ascii=False)
            combined["column_metadata"][new] = meta
            if old in sheet.get("excluded", {}):
                combined["excluded"][new] = sheet["excluded"][old]
            expr = sheet.get("calculated_column_expression", {}).get(old)
            if expr:
                replacements = {
                    **{k: v for (s, k), v in mapping.items() if s == sheet["id"]},
                    **{k: v for (s, k), v in names.items() if s == sheet["id"]},
                }
                combined["calculated_column_expression"][new] = re.sub(
                    r"\b[A-Za-z_]\w*\b",
                    lambda m, replacements=replacements: replacements.get(m[0], m[0]),
                    expr,
                )
    project = remap(project)
    main = project["sheets"][0]
    main.update(combined, new_col_num=counter, default_sheet=True)
    project["sheets"] = [main]
    project["sheet_num"] = max(project.get("sheet_num", 1), sid)
    project["tab_order"] = [
        t
        for t in project.get("tab_order", [])
        if not t.startswith("sheet_") or t == f"sheet_{sid}"
    ]
    project["current_tab"] = min(
        project.get("current_tab", 0), max(0, len(project["tab_order"]) - 1)
    )
    return project


def from_dataframe(frame):
    from tailor.data_model import DataModel

    data = DataModel()
    labels = [f"col{i + 1}" for i in range(len(frame.columns))]
    data._data = frame.copy()
    data._data.columns = labels
    data._col_names = dict(zip(labels, map(str, frame.columns)))
    data._new_col_num = len(labels)
    data._calculated_column_expression = {}
    data._is_calculated_column_valid = {}
    data._excluded = {}
    return data
