"""Transactional numeric spreadsheet edits with bounded undo and stable metadata."""

import copy
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np
import pandas as pd
from PySide6 import QtCore, QtGui

from tailor.qdata_model import QDataModel

INVALID = QtCore.QModelIndex()


@dataclass
class Edit:
    label: str
    backward: Callable
    forward: Callable
    size: int

    @classmethod
    def combine(cls, label, edits):
        def replay(sequence, method):
            applied = []
            for edit in sequence:
                if getattr(edit, method)() is False:
                    reverse = "backward" if method == "forward" else "forward"
                    for item in reversed(applied):
                        getattr(item, reverse)()
                    return False
                applied.append(edit)
            return True

        return cls(label, lambda: replay(reversed(edits), "backward"),
                   lambda: replay(edits, "forward"), sum(edit.size for edit in edits))


class SpreadsheetModel(QDataModel):
    historyChanged = QtCore.Signal()
    hiddenRowsChanged = QtCore.Signal()
    editRejected = QtCore.Signal(str)
    HISTORY_BYTES = 128 * 1024 * 1024
    HISTORY_ENTRIES = 1000

    def __init__(self, main_window):
        super().__init__(main_window)
        self._history = []
        self._cursor = 0
        self._replaying = False
        self._result_edits = None
        self.replaying_appended_columns = ()
        self._replayed_result_columns = False
        self._metadata = {}
        self.removal_guard = None
        self.configure_history()
        from tailor.app_preferences import preferences
        preferences().changed.connect(self.preferences_changed)

    @property
    def can_undo(self):
        return self._cursor > 0

    @property
    def can_redo(self):
        return self._cursor < len(self._history)

    @property
    def history_bytes(self):
        return sum(item.size for item in self._history)

    def clear_history(self):
        self._history.clear()
        self._cursor = 0
        self._replayed_result_columns = False
        self.historyChanged.emit()

    def _accept(self, estimate):
        if estimate > self.HISTORY_BYTES:
            self.editRejected.emit("此操作超过撤销内存上限，未修改数据。请分批操作。")
            return False
        return True

    def _record(self, edit):
        if self._replaying:
            return
        if self._result_edits is not None:
            self._result_edits.append(edit)
            return
        del self._history[self._cursor :]
        self._history.append(edit)
        size = self.history_bytes
        while len(self._history) > 1 and (
            size > self.HISTORY_BYTES
            or len(self._history) > self.HISTORY_ENTRIES
        ):
            size -= self._history.pop(0).size
        self._cursor = len(self._history)
        self.main_window.mark_project_dirty()
        self._replayed_result_columns = False
        self.historyChanged.emit()

    @contextmanager
    def group_results(self, title):
        """Collect the output columns and their plotted curves before trimming history."""
        edits = []
        self._result_edits = edits
        try:
            yield
        except BaseException:
            if edits:
                self._replaying = True
                try:
                    Edit.combine(title, edits).backward()
                finally:
                    self._replaying = False
            raise
        finally:
            self._result_edits = None
        if edits:
            self._record(Edit.combine(title, edits))

    def configure_history(self):
        from tailor.app_preferences import preferences
        state = preferences()
        self.HISTORY_BYTES = state.get('undo/mib') * 1024 * 1024
        self.HISTORY_ENTRIES = state.get('undo/entries')

    def preferences_changed(self, key):
        if key.startswith('undo/'):
            self.configure_history()

    def undo(self):
        if self.can_undo:
            self._replayed_result_columns = False
            self._replaying = True
            try:
                if self._history[self._cursor - 1].backward() is False:
                    return
            finally:
                self._replaying = False
            self._cursor -= 1
            self._finish_replay()

    def redo(self):
        if self.can_redo:
            self._replayed_result_columns = False
            self._replaying = True
            try:
                if self._history[self._cursor].forward() is False:
                    return
            finally:
                self._replaying = False
            self._cursor += 1
            self._finish_replay()

    def _finish_replay(self):
        try:
            self.main_window.mark_project_dirty()
            self.historyChanged.emit()
        finally:
            self._replayed_result_columns = False

    def column_metadata(self, column):
        from tailor.column_titles import letters

        label = self.columnLabel(column)
        return {
            "id": label,
            "title": letters(column),
            "name": self.columnName(column),
            "role": "none",
            "unit": "",
            "comment": "",
            "source": "",
            **self._metadata.get(label, {}),
        }

    def set_column_metadata(self, column, *, _record_edit=True, **values):
        if not 0 <= column < self.columnCount():
            return False
        if set(values) - {
            "name",
            "title",
            "role",
            "unit",
            "comment",
            "source",
            "format",
            "notation",
            "decimals",
            "halign",
            "valign",
            "hidden",
        }:
            raise ValueError("Unknown column metadata")
        if "role" in values and values["role"] not in {
            "none",
            "X",
            "Y",
            "XErr",
            "YErr",
        }:
            raise ValueError("Invalid column role")
        if not all(isinstance(value, str) for value in values.values()):
            raise ValueError("Column properties must be text")
        label = self.columnLabel(column)
        old_name = self.columnName(column)
        old = copy.deepcopy(self._metadata.get(label, {}))
        new = {**old, **{key: value for key, value in values.items() if key != "name"}}
        new_name = self.data_model.normalize_column_name(values.get("name", old_name))
        if not new_name or any(
            name == new_name and key != label
            for key, name in self.data_model._col_names.items()
        ):
            self.editRejected.emit("列名不能为空或与其他列重复。")
            return False
        if old == new and old_name == new_name:
            return True

        def apply(name, metadata):
            self.data_model._col_names[label] = name
            self._metadata[label] = copy.deepcopy(metadata)
            self.headerDataChanged.emit(
                QtCore.Qt.Horizontal, 0, max(0, self.columnCount() - 1)
            )
            if "title" in values and hasattr(self, "title_callback"):
                self.title_callback(label)
            callback = getattr(self, "metadata_callback", None)
            if callback is not None:
                callback(label)

        size = (
            512
            + len(old_name.encode())
            + len(new_name.encode())
            + sum(
                len(str(value).encode())
                for mapping in (old, new)
                for value in mapping.values()
            )
        )
        if not self._accept(size):
            return False
        apply(new_name, new)
        if _record_edit:
            self._record(
                Edit(
                    "列属性",
                    lambda: apply(old_name, old),
                    lambda: apply(new_name, new),
                    size,
                )
            )
        return True

    def renameColumn(self, column, name):
        self.set_column_metadata(column, name=name)
        return self.columnName(column)

    def set_columns_metadata(self, columns, *, title='设置所选列属性', **values):
        """Group metadata-only column edits into one bounded undo operation."""
        if 'name' in values:
            raise ValueError('Batch names must be assigned individually')
        keys=[self.columnLabel(c) for c in sorted(set(columns)) if 0<=c<self.columnCount()]
        before={key:copy.deepcopy(self._metadata.get(key,{})) for key in keys}
        size=1024*len(keys)+2*sum(len(repr(meta).encode()) for meta in before.values())
        if not self._accept(size):return False
        def restore(state):
            for key,meta in state.items():
                if key not in self.columnLabels():continue
                self._metadata[key]=copy.deepcopy(meta)
            self.headerDataChanged.emit(QtCore.Qt.Horizontal,0,max(0,self.columnCount()-1))
            callback=getattr(self,'metadata_callback',None)
            if callback:
                for key in state:
                    if key in self.columnLabels():callback(key)
        try:
            for key in keys:
                if not self.set_column_metadata(list(self.columnLabels()).index(key),_record_edit=False,**values):
                    restore(before);return False
        except Exception:
            restore(before)
            raise
        after={key:copy.deepcopy(self._metadata.get(key,{})) for key in keys}
        if before!=after:self._record(Edit(title,lambda:restore(before),lambda:restore(after),size))
        return True

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if orientation == QtCore.Qt.Horizontal and 0 <= section < self.columnCount():
            meta = self.column_metadata(section)
            if role == QtCore.Qt.ToolTipRole:
                details = f"ID: {meta['id']}\n单位: {meta['unit']}\n名称: {meta['comment']}\n来源: {meta['source']}"
                warning = meta.get("import_warning")
                return f"{details}\n{warning}" if warning else details
            if role == QtCore.Qt.DisplayRole:
                designation = f" [{meta['role']}]" if meta["role"] != "none" else ""
                unit = f" ({meta['unit']})" if meta["unit"] else ""
                return f"{meta['name']}{designation}{unit}"
        return super().headerData(section, orientation, role)

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        if role not in (QtCore.Qt.DisplayRole, QtCore.Qt.EditRole, QtCore.Qt.ToolTipRole,
                        QtCore.Qt.ForegroundRole, QtCore.Qt.FontRole):
            return super().data(index, role)
        column, row = index.column(), index.row()
        label = self.columnLabel(column)
        from tailor.cell_formulas import ERROR_DETAILS, key, formula_text
        identity=key(label,row)
        formula=self.data_model._cell_formulas.get(identity)
        error = self.data_model._cell_errors.get(identity)
        if error:
            if role == QtCore.Qt.DisplayRole:
                return error
            if role == QtCore.Qt.ToolTipRole:
                return f"{ERROR_DETAILS.get(error, error)}\n{formula_text(formula, self.data_model)}"
            if role == QtCore.Qt.ForegroundRole:
                return QtGui.QBrush(QtGui.QColor("#bb3340"))
        if formula and role in (QtCore.Qt.EditRole,QtCore.Qt.ToolTipRole):return formula_text(formula,self.data_model)
        excluded = row in self.data_model._excluded.get(label, ())
        if excluded and role == QtCore.Qt.ForegroundRole:
            return QtGui.QBrush(QtGui.QColor("#bc702b"))
        if excluded and role == QtCore.Qt.FontRole:
            font = QtGui.QFont()
            font.setStrikeOut(True)
            return font
        if excluded and role == QtCore.Qt.ToolTipRole:
            return "已排除：原值保留，不参与拟合与统计。"
        if role in (QtCore.Qt.DisplayRole, QtCore.Qt.EditRole):
            value = self.data_model.get_value(row, column)
            if pd.isna(value):
                return ""
            if role == QtCore.Qt.EditRole:
                return str(value)
            meta = self._metadata.get(label, {})
            kind = meta.get("format", "numeric")
            if kind == "text":
                return str(value)
            if kind in {"date", "time"}:
                try:
                    if isinstance(value, (int, float, np.number)):
                        stamp = pd.Timestamp("1899-12-30") + pd.to_timedelta(
                            float(value), unit="D"
                        )
                    else:
                        stamp = pd.Timestamp(value)
                    return stamp.strftime("%Y-%m-%d" if kind == "date" else "%H:%M:%S")
                except (ValueError, TypeError, OverflowError):
                    return str(value)
            try:
                number = float(value)
                digits = int(meta.get("decimals", "6"))
                style = meta.get("notation", "decimal")
                if style == "grouped":
                    return f"{number:,.{digits}f}"
                if style == "scientific":
                    return f"{number:.{digits}e}"
                if style == "power":
                    mantissa, exponent = f"{number:.{digits}e}".split("e")
                    sup = str(int(exponent)).translate(
                        str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
                    )
                    return mantissa + "×10" + sup
                return (
                    f"{number:.{digits}f}" if "decimals" in meta else f"{number:.10g}"
                )
            except (ValueError, TypeError):
                return str(value)
        return super().data(index, role)

    def setData(self, index, value, role=QtCore.Qt.EditRole):
        if (
            role != QtCore.Qt.EditRole
            or not index.isValid()
            or not (
                0 <= index.row() < self.rowCount()
                and 0 <= index.column() < self.columnCount()
            )
        ):
            return False
        if self.isCalculatedColumn(index.column()):
            self.editRejected.emit("计算列为只读，请修改源数据或计算表达式。")
            return False
        kind = self.column_metadata(index.column()).get("format", "numeric")
        if kind=='numeric' and str(value).strip().startswith('='):
            from tailor.cell_formulas import compile_formula,key
            try:formula=compile_formula(value,self.data_model)
            except (ValueError,SyntaxError,OverflowError) as error:
                self.editRejected.emit(f'公式无效：{error}')
                return False
            formulas=copy.deepcopy(self.data_model._cell_formulas)
            formulas[key(self.columnLabel(index.column()),index.row())]=formula
            return self._numeric_formula_edit(index,np.array([[np.nan]]),formulas,'编辑单元格公式')
        if kind in {"text", "date", "time"}:
            key = self.columnLabel(index.column())
            if kind in {"date", "time"} and str(value).strip():
                try:
                    pd.Timestamp(value)
                except (ValueError, TypeError):
                    self.editRejected.emit(
                        "请输入有效日期或时间，例如 2026-10-23 12:00:00。"
                    )
                    return False

            def apply():
                from tailor.cell_formulas import clear_block
                clear_block(self.data_model,index.row(),index.column(),1,1)
                self.data_model._data[key] = self.data_model._data[key].astype(object)
                self.data_model._data.iat[index.row(), index.column()] = str(value)
                self.data_model.recalculate_columns_from(key)
                self._notify_data()

            return self._structural("编辑单元格", apply)
        try:
            number = float(value) if str(value).strip() else np.nan
        except (TypeError, ValueError):
            self.editRejected.emit(
                f"第 {index.row() + 1} 行、第 {index.column() + 1} 列不是有效数值；原值保留。"
            )
            return False
        return self.setDataFromArray(index, np.array([[number]]))

    def _notify_data(self, first_column=0):
        if self.rowCount() and self.columnCount() > first_column:
            self.dataChanged.emit(
                self.index(0, first_column),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
            )

    def _snapshot(self, columns=None):
        data = self.data_model
        frame = data._data
        if columns is None:
            frame = frame.copy(deep=True)
        else:
            frame = pd.DataFrame({key: frame[key].copy(deep=True) for key in columns},
                                 index=frame.index, copy=False)
        return (
            frame,
            copy.deepcopy(data._col_names),
            copy.deepcopy(data._calculated_column_expression),
            copy.deepcopy(data._is_calculated_column_valid),
            copy.deepcopy(self._metadata),
            data._new_col_num,
            copy.deepcopy(data._excluded),
            copy.deepcopy(data._cell_formulas),
            data._hidden_rows.copy(),
        )

    def _restore(self, state, extent=None):
        target_columns = state[0].columns if extent is None else extent[1]
        removed = set(self.data_model._data.columns) - set(target_columns)
        if (
            removed
            and self.removal_guard is not None
            and self.removal_guard(list(removed))
        ):
            self.editRejected.emit(
                "此操作会移除图形引用的列；请先移除相应图形，再撤销或重做。"
            )
            return False
        self.beginResetModel()
        data = self.data_model
        counter = data._new_col_num
        frame, names, expressions, valid, metadata, sequence, excluded, cell_formulas, hidden_rows = state
        if extent is None:
            data._data = frame.copy(deep=True)
        else:
            rows, columns = extent
            current = data._data
            index = pd.RangeIndex(rows)
            values = {key: frame[key].copy(deep=True) if key in frame else current[key]
                      for key in columns if key in frame or key in current}
            data._data = pd.DataFrame(values, index=index, columns=columns, copy=False)
        data._col_names = copy.deepcopy(names)
        data._calculated_column_expression = copy.deepcopy(expressions)
        data._is_calculated_column_valid = copy.deepcopy(valid)
        data._new_col_num = max(counter, sequence)
        self._metadata = copy.deepcopy(metadata)
        data._excluded = copy.deepcopy(excluded)
        data._cell_formulas=copy.deepcopy(cell_formulas)
        data._hidden_rows = hidden_rows.copy()
        data.recalculate_all_columns()
        self.endResetModel()
        return True

    def _restore_appended_results(self, state, target, other):
        """Replay an appended result span over a worksheet with unchanged rows."""
        rows, columns = target
        _, other_columns = other
        if self.rowCount() != rows or self.columnLabels() != other_columns:
            return self._restore(state, target)
        data = self.data_model
        first = min(len(columns), len(other_columns))
        inserting = len(columns) > len(other_columns)
        changed = (columns if inserting else other_columns)[first:]
        if not inserting and self.removal_guard is not None and self.removal_guard(changed):
            return self._restore(state, target)
        saved, names, _, _, metadata, sequence, *_ = state
        current = data._data
        values = {key: current[key] for key in columns[:first]}
        if inserting:
            values.update({key: saved[key].copy(deep=True) for key in changed})
        frame = pd.DataFrame(values, index=current.index, columns=columns, copy=False)
        self.replaying_appended_columns = tuple(changed)
        try:
            if inserting:
                self.beginInsertColumns(INVALID, first, first + len(changed) - 1)
                data._data = frame
                for key in changed:
                    data._col_names[key] = names[key]
                    self._metadata[key] = copy.deepcopy(metadata[key])
                data._new_col_num = max(data._new_col_num, sequence)
                self.endInsertColumns()
            else:
                self.beginRemoveColumns(INVALID, first, first + len(changed) - 1)
                data._data = frame
                for key in changed:
                    del data._col_names[key]
                    self._metadata.pop(key, None)
                    data._excluded.pop(key, None)
                self.endRemoveColumns()
            if columns:
                last = len(columns) - 1
                self.headerDataChanged.emit(QtCore.Qt.Horizontal, min(first, last), last)
        finally:
            self.replaying_appended_columns = ()
        self._replayed_result_columns = True
        return True

    def _structural(
        self, label, operation, *, changed_columns=None, result_columns=0,
        removed_columns=(), history_overhead=0, result_edit=False,
    ):
        if self._replaying:
            return operation() is not False
        # A targeted edit keeps independent columns in the live frame and
        # stores only changed columns in the undo entry.
        frame = self.data_model._data
        if removed_columns:
            changed_columns = removed_columns
        before_extent = (len(frame), list(frame.columns)) if changed_columns is not None else None
        affected = [key for key in frame.columns if key in changed_columns] if before_extent is not None else None
        if not result_edit:
            measured = frame if affected is None else frame.loc[:, affected]
            copies = 1 if removed_columns else 2
            estimate = int(measured.memory_usage(index=True, deep=True).sum()) * copies
            estimate += 8192 + history_overhead
            if before_extent is not None:
                estimate += len(frame) * result_columns * 8
            if not self._accept(estimate):
                return False
        from tailor.column_titles import letters

        for column, key in enumerate(self.columnLabels()):
            self._metadata.setdefault(key, {}).setdefault("title", letters(column))
        before = self._snapshot(affected)
        try:
            self._replaying = True
            if operation() is False:
                self._restore(before, before_extent)
                return False
        except Exception:
            self._restore(before, before_extent)
            raise
        finally:
            self._replaying = False
        self._metadata = {
            key: value
            for key, value in self._metadata.items()
            if key in self.data_model._data.columns
        }
        for column, key in enumerate(self.columnLabels()):
            self._metadata.setdefault(key, {}).setdefault("title", letters(column))
        after_extent = None
        if before_extent is not None:
            keys = list(self.columnLabels())
            after_extent = (self.rowCount(), keys)
            affected = (set(affected) | (set(keys) - set(before_extent[1])))
            affected = [key for key in keys if key in affected]
        after = self._snapshot(affected)
        data_size = sum(int(state[0].memory_usage(index=True, deep=True).sum())
                        for state in (before, after))
        metadata_size = 8192 + history_overhead + sum(
            len(repr(state[7]).encode("utf-8")) + len(state[8]) * 48
            for state in (before, after)
        )
        size = data_size + metadata_size
        if result_edit:
            append_only = self._is_result_append(before, before_extent, after, after_extent)

            def restore_result(state, target, other):
                if append_only:
                    return self._restore_appended_results(state, target, other)
                return self._restore(state, target)

            if size + self.history_bytes > self.HISTORY_BYTES and data_size:
                from tailor.result_history import ResultHistory

                try:
                    disk = ResultHistory(before[0], after[0])
                except OSError:
                    # A failed cache write must not lose either the result or its undo.
                    pass
                else:
                    old_meta, new_meta = before[1:], after[1:]
                    self._record(Edit(
                        label,
                        lambda: restore_result((disk.read(False), *old_meta), before_extent, after_extent),
                        lambda: restore_result((disk.read(True), *new_meta), after_extent, before_extent),
                        metadata_size,
                    ))
                    return True
            self._record(Edit(label, lambda: restore_result(before, before_extent, after_extent),
                              lambda: restore_result(after, after_extent, before_extent), size))
            return True
        if size > self.HISTORY_BYTES:
            self._restore(before, before_extent)
            self.editRejected.emit("扩展后的表格超过撤销上限，已保留原始数据。")
            return False
        self._record(
            Edit(
                label, lambda: self._restore(before, before_extent), lambda: self._restore(after, after_extent), size
            )
        )
        return True

    @staticmethod
    def _is_result_append(before, before_extent, after, after_extent):
        if before_extent is None or after_extent is None or before[0].shape[1]:
            return False
        rows, columns = before_extent
        new_rows, new_columns = after_extent
        if rows != new_rows or new_columns[:len(columns)] != columns or len(new_columns) <= len(columns):
            return False
        if any(before[index] != after[index] for index in (2, 3, 6, 7, 8)):
            return False
        return all(before[index].get(key) == after[index].get(key)
                   for index in (1, 4) for key in columns)

    def setDataFromArray(self, index, values):
        mixed = any(
            self.column_metadata(c).get("format", "numeric") != "numeric"
            for c in range(
                max(0, index.column()),
                min(self.columnCount(), index.column() + np.asarray(values).shape[1]),
            )
        )
        if mixed:
            return self.set_mixed_block(index, values)
        try:
            values = np.asarray(values, dtype=float)
        except (ValueError, TypeError):
            self.editRejected.emit("数值列不能写入文本，原数据保留。")
            return False
        if values.ndim != 2 or not values.size or not index.isValid():
            return False
        row, col = index.row(), index.column()
        height, width = values.shape
        if row < 0 or col < 0:
            return False
        for column in range(col, min(col + width, self.columnCount())):
            if self.isCalculatedColumn(column):
                self.editRejected.emit("粘贴区域包含计算列，未修改数据。")
                return False
        if row + height > self.rowCount() or col + width > self.columnCount():
            keys = list(self.columnLabels())
            affected = keys[col:col + width]
            if self.data_model._cell_formulas or self.data_model._calculated_column_expression:
                affected = keys  # Dependent columns may also change.
            def expand_and_paste():
                new_columns = col + width - self.columnCount()
                new_rows = row + height - self.rowCount()
                if new_columns > 0:
                    QDataModel.insertColumns(self, self.columnCount(), new_columns)
                if new_rows > 0:
                    QDataModel.insertRows(self, self.rowCount(), new_rows)
                return QDataModel.setDataFromArray(self, self.index(row, col), values)

            return self._structural(
                "粘贴并扩展表格",
                expand_and_paste,
                changed_columns=affected,
                result_columns=max(0, col + width - len(keys)),
            )
        old = self.data_model.get_values(
            row, col, row + height - 1, col + width - 1
        ).copy()
        new = values.copy()
        if self.data_model._cell_formulas and not self._replaying:
            formulas=copy.deepcopy(self.data_model._cell_formulas)
            labels=set(self.data_model._data.columns[col:col+width])
            formulas={k:v for k,v in formulas.items() if not (k.rsplit(':',1)[0] in labels and row<=int(k.rsplit(':',1)[1])<row+height)}
            return self._numeric_formula_edit(index,new,formulas,'编辑单元格' if new.size==1 else '粘贴')
        if not self._accept(old.nbytes + new.nbytes + 512):
            return False

        def apply(block):
            self.data_model.set_values_from_array(row, col, block)
            self._notify_data()

        apply(new)
        self._record(
            Edit(
                "编辑单元格" if values.size == 1 else "粘贴",
                lambda: apply(old),
                lambda: apply(new),
                old.nbytes + new.nbytes + 512,
            )
        )
        return True

    def _numeric_formula_edit(self,index,values,formulas,label):
        """Keep numeric/formula edits sparse even in a million-row worksheet."""
        row,col=index.row(),index.column();height,width=values.shape
        data=self.data_model
        old=data.get_values(row,col,row+height-1,col+width-1).copy()
        before=copy.deepcopy(data._cell_formulas)
        after=copy.deepcopy(formulas)
        size=old.nbytes+values.nbytes+len(repr(before).encode())+len(repr(after).encode())+512
        if not self._accept(size):return False
        def apply(block,expressions):
            data._data.iloc[row:row+height,col:col+width]=block
            data._cell_formulas=copy.deepcopy(expressions)
            if data._cell_formulas:
                from tailor.cell_formulas import recalculate

                recalculate(data, changed=(row, col, height, width))
            else:
                data.recalculate_all_columns()
            self._notify_data()
        new=values.copy()
        apply(new,after)
        self._record(Edit(label,lambda:apply(old,before),lambda:apply(new,after),size))
        return True

    def write_worksheet_block(self, index, values, records, label="填充选区"):
        """Write one rectangle while shifting pasted or filled formula references."""
        if not records:
            return self.setDataFromArray(index, values)
        from tailor.cell_formulas import key, shifted_formula

        row, column = index.row(), index.column()
        height, width = values.shape
        columns = range(column, min(column + width, self.columnCount()))
        if any(self.isCalculatedColumn(c) for c in columns):
            self.editRejected.emit("目标区域包含计算列，原数据已保留。")
            return False

        def formulas_for_destination():
            data = self.data_model
            labels = self.columnLabels()
            written = set(labels[column:column+width])
            formulas = {}
            for identity, record in data._cell_formulas.items():
                source_key, source_row = identity.rsplit(":", 1)
                if source_key not in written or not row <= int(source_row) < row+height:
                    formulas[identity] = record
            for r, c, source_row, source_col, record in records:
                if not (0 <= r < height and 0 <= c < width):
                    continue
                if self.column_metadata(column+c).get("format", "numeric") == "numeric":
                    destination = key(labels[column+c], row+r)
                    formulas[destination] = shifted_formula(record, data, row+r-source_row, column+c-source_col)
            return formulas

        if (row + height <= self.rowCount() and column + width <= self.columnCount()
            and all(self.column_metadata(c).get("format", "numeric") == "numeric" for c in columns)):
            try:
                numeric = np.asarray(values, dtype=float)
            except (ValueError, TypeError):
                self.editRejected.emit("目标区域需要数值，原数据已保留。")
                return False
            return self._numeric_formula_edit(index, numeric, formulas_for_destination(), label)

        def apply():
            if not self.setDataFromArray(index, values):
                return False
            self.data_model._cell_formulas = formulas_for_destination()
            self.data_model.recalculate_all_columns()
            self._notify_data()
            return True

        return self._structural(label, apply)

    def set_mixed_block(self, index, values):
        values = np.asarray(values, dtype=object)
        if values.ndim != 2 or not values.size or not index.isValid():
            return False
        row, col = index.row(), index.column()
        height, width = values.shape
        converted = []
        try:
            for i in range(width):
                column = col + i
                if column < self.columnCount() and self.isCalculatedColumn(column):
                    raise ValueError("计算列为只读")
                kind = (
                    self.column_metadata(column).get("format", "numeric")
                    if column < self.columnCount()
                    else "numeric"
                )
                block = values[:, i]
                if kind == "numeric":
                    block = np.asarray(
                        [float(v) if str(v).strip() else np.nan for v in block]
                    )
                else:
                    block = np.asarray(
                        ["" if pd.isna(v) else str(v) for v in block], dtype=object
                    )
                    if kind in {"date", "time"}:
                        for v in block:
                            if v:
                                pd.Timestamp(v)
                converted.append((kind, block))
        except (ValueError, TypeError):
            self.editRejected.emit("粘贴内容不符合目标列格式，原数据保留。")
            return False

        def apply():
            if row + height > self.rowCount():
                QDataModel.insertRows(
                    self, self.rowCount(), row + height - self.rowCount()
                )
            if col + width > self.columnCount():
                QDataModel.insertColumns(
                    self, self.columnCount(), col + width - self.columnCount()
                )
            for i, (kind, block) in enumerate(converted):
                from tailor.cell_formulas import clear_block
                clear_block(self.data_model,row,col+i,height,1)
                key = self.columnLabel(col + i)
                if kind != "numeric":
                    self.data_model._data[key] = self.data_model._data[key].astype(
                        object
                    )
                self.data_model._data.iloc[row : row + height, col + i] = block
                self.data_model.recalculate_columns_from(key)
            self._notify_data()

        keys = list(self.columnLabels())
        affected = keys if (self.data_model._cell_formulas or
                            self.data_model._calculated_column_expression) else keys[col:col + width]
        return self._structural("粘贴混合格式单元格", apply, changed_columns=affected,
                                result_columns=max(0, col + width - len(keys)))

    def clearData(self, selection):
        ranges = list(selection)
        if not ranges:
            return False
        blocks = []
        for block in ranges:
            for column in range(block.left(), block.right() + 1):
                if self.isCalculatedColumn(column):
                    self.editRejected.emit("选区包含计算列，未清空。")
                    return False
            values = self.data_model.get_values(
                block.top(), block.left(), block.bottom(), block.right()
            ).copy()
            blocks.append((block.top(), block.left(), values))
        before=copy.deepcopy(self.data_model._cell_formulas)
        after=copy.deepcopy(before)
        for row,col,values in blocks:
            labels=set(self.data_model._data.columns[col:col+values.shape[1]])
            after={k:v for k,v in after.items() if not (k.rsplit(':',1)[0] in labels and row<=int(k.rsplit(':',1)[1])<row+values.shape[0])}
        size = sum(values.nbytes + 512 for _, _, values in blocks)+len(repr(before).encode())+len(repr(after).encode())
        if not self._accept(size):
            return False

        def apply(clear):
            for row, col, values in blocks:
                height,width=values.shape
                self.data_model._data.iloc[row:row+height,col:col+width]=np.full_like(values,np.nan) if clear else values
            self.data_model._cell_formulas=copy.deepcopy(after if clear else before)
            self.data_model.recalculate_all_columns()
            self._notify_data()

        apply(True)
        self._record(Edit("清空", lambda: apply(False), lambda: apply(True), size))
        return True

    def append_results(self, columns, title="生成处理结果", *, comment_matches_name=False):
        """Append a result bundle in one existing structural undo transaction."""
        if not columns:
            return []
        arrays = [np.asarray(c["values"], dtype=float) for c in columns]
        if any(a.ndim != 1 for a in arrays):
            raise ValueError("结果必须是一维数值列。")
        rows = max(self.rowCount(), *(len(a) for a in arrays))
        added = []
        data = self.data_model
        first = self.columnCount()
        names = set(data._col_names.values())
        affected = self.result_dependencies()

        def apply():
            from tailor.column_titles import letters

            prepared = []
            for offset, (spec, values) in enumerate(zip(columns, arrays, strict=True)):
                key = data._create_new_column_label()
                base = data.normalize_column_name(spec["name"]) or "Result"
                name, suffix = base, 2
                while name in names:
                    name = f"{base}_{suffix}"
                    suffix += 1
                names.add(name)
                source = self.result_source(spec, added[-1] if added else None)
                prepared.append((name, {
                    "role": spec.get("role", "Y"), "title": letters(first + offset),
                    "comment": name if comment_matches_name else spec["name"],
                    "source": source, "unit": spec.get("unit", ""),
                }, values))
                added.append(key)
            self.grow_result_rows(rows)
            self.beginInsertColumns(INVALID, first, first + len(added) - 1)
            try:
                for key, (name, metadata, values) in zip(added, prepared, strict=True):
                    data._data.insert(len(data._data.columns), key, self.result_values(values, rows))
                    data._col_names[key] = name
                    self._metadata[key] = metadata
            finally:
                self.endInsertColumns()
            if affected:
                data.recalculate_all_columns()
            self._notify_data(0 if affected else first)
            self.headerDataChanged.emit(QtCore.Qt.Horizontal, first, self.columnCount() - 1)

        self._structural(title, apply, changed_columns=affected, result_edit=True)
        return added

    def replace_results(self, columns, keys, title="重新计算"):
        labels = list(self.columnLabels())
        if len(columns) != len(keys) or len(set(keys)) != len(keys) or any(k not in labels for k in keys):
            raise ValueError("原结果列不完整，请另存为新结果。")
        if not keys:
            return []
        arrays = [np.asarray(c["values"], dtype=float) for c in columns]
        if any(a.ndim != 1 for a in arrays):
            raise ValueError("结果必须是一维数值列。")
        if any(self.isCalculatedColumn(labels.index(key)) for key in keys):
            raise ValueError("原结果列已改为计算列，不能覆盖。")
        sources = [self.result_source(spec, keys[i-1] if i else None)
                   for i, spec in enumerate(columns)]
        data = self.data_model
        affected = self.result_dependencies()
        rows = max(self.rowCount(), *(len(a) for a in arrays))

        def apply():
            self.grow_result_rows(rows)
            for spec, values, key, source in zip(columns, arrays, keys, sources, strict=True):
                data._data[key] = self.result_values(values, rows)
                self._metadata.setdefault(key, {}).update(
                    source=source,
                    comment=spec["name"],
                    role=spec.get("role", "Y"),
                    unit=spec.get("unit", self._metadata[key].get("unit", "")),
                )
            if affected:
                data._cell_formulas = {k: formula for k, formula in data._cell_formulas.items()
                                       if k.rsplit(":", 1)[0] not in keys}
                data.recalculate_all_columns()
            self._notify_data(0 if affected else min(labels.index(key) for key in keys))

        self._structural(title, apply, changed_columns=affected.union(keys), result_edit=True)
        return keys

    def result_dependencies(self):
        data = self.data_model
        return set(data._calculated_column_expression).union(
            key.rsplit(":", 1)[0] for key in data._cell_formulas
        )

    @staticmethod
    def result_source(spec, prev_key):
        source = spec.get("source", "")
        if spec.get("paired_x") and prev_key:
            import json

            info = json.loads(source or "{}")
            info["result_x"] = prev_key
            return json.dumps(info, ensure_ascii=False)
        return source

    @staticmethod
    def result_values(values, rows):
        if len(values) == rows:
            return values
        output = np.full(rows, np.nan)
        output[:len(values)] = values
        return output

    def grow_result_rows(self, rows):
        current = self.rowCount()
        if rows > current:
            frame = self.data_model._data.reindex(pd.RangeIndex(rows))
            self.beginInsertRows(INVALID, current, rows - 1)
            self.data_model._data = frame
            self.endInsertRows()

    def append_column(self, values, name="Result", role="none", source=""):
        return self.insert_filled_column(self.columnCount(), values, name, role, source)

    def insert_filled_column(
        self, column, values, name="Result", role="none", source="", *, title="生成新列"
    ):
        values = np.asarray(values, dtype=float)
        if (
            not 0 <= column <= self.columnCount()
            or values.ndim != 1
            or len(values) != self.rowCount()
            or role not in {"none", "X", "Y", "XErr", "YErr"}
        ):
            return False
        if not self._accept(self.rowCount() * (2 * self.columnCount() + 1) * 8 + 8192):
            return False

        def apply():
            QDataModel.insertColumns(self, column, 1)
            label = self.columnLabel(column)
            base = self.data_model.normalize_column_name(name) or "Result"
            unique, suffix = base, 2
            while unique in self.data_model._col_names.values():
                unique = f"{base}_{suffix}"
                suffix += 1
            self.data_model._col_names[label] = unique
            self._metadata[label] = {"role": role, "source": source}
            if values.size:
                self.data_model.set_values_from_array(0, column, values.reshape(-1, 1))
            self._notify_data()
            self.headerDataChanged.emit(QtCore.Qt.Horizontal, column, column)

        return self._structural(title, apply)

    def keep_rows(self, mask, shift_column=None, shift=0.0, *, title=None):
        """Crop all columns together in one existing undo transaction."""
        mask = np.asarray(mask, dtype=bool)
        if mask.shape != (self.rowCount(),) or not mask.any():
            return False
        if shift_column is not None and self.isCalculatedColumn(shift_column):
            self.editRejected.emit("X 为计算列，不能直接归零；请先复制到普通列。")
            return False
        if mask.all() and (shift_column is None or shift == 0):
            return True

        def apply():
            self.beginResetModel()
            try:
                from tailor.exclusions import remap_rows

                remap_rows(self.data_model, np.flatnonzero(mask))
                self.data_model._data = self.data_model._data.loc[mask].reset_index(
                    drop=True
                )
                if shift_column is not None:
                    key = self.columnLabel(shift_column)
                    self.data_model._data[key] = self.data_model._data[key] - shift
                self.data_model.recalculate_all_columns()
            finally:
                self.endResetModel()

        return self._structural(
            title or ("裁切并归零" if shift_column is not None else "裁切范围外数据"), apply
        )

    def set_rows_hidden(self, spans, hidden):
        data = self.data_model
        before = data._hidden_rows
        rows = {
            row for first, count in spans
            for row in range(max(0, first), min(self.rowCount(), first + count))
        }
        after = before | rows if hidden else before - rows
        if after == before:
            return False
        size = (len(before) + len(after)) * 48 + 1024
        if not self._accept(size):
            return False

        def apply(state):
            data._hidden_rows = state.copy()
            self.hiddenRowsChanged.emit()

        apply(after)
        self._record(Edit("隐藏行" if hidden else "取消隐藏行",
                          lambda: apply(before), lambda: apply(after), size))
        return True

    def remove_spans(self, spans, columns=False, *, history_overhead=0, result_edit=False):
        maximum = self.columnCount() if columns else self.rowCount()
        merged = []
        for first, count in sorted(spans):
            if first < 0 or count < 1 or first + count > maximum:
                return False
            end = first + count
            if merged and first <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((first, end))
        if not merged:
            return False
        operation = QDataModel.removeColumns if columns else QDataModel.removeRows
        removed = {
            self.columnLabel(i) for first, end in merged for i in range(first, end)
        } if columns else set()

        def apply():
            for first, end in reversed(merged):
                operation(self, first, end - first)

        return self._structural(
            "删除选中列" if columns else "删除选中行", apply,
            removed_columns=removed, history_overhead=history_overhead, result_edit=result_edit,
        )

    def insertRows(self, row, count, parent=INVALID):
        if (
            parent.isValid()
            or count < 1
            or not 0 <= row <= self.rowCount()
            or not self.columnCount()
        ):
            return False
        if not self._accept(
            (2 * self.rowCount() + count) * self.columnCount() * 8 + 8192
        ):
            return False
        return self._structural(
            "插入行", lambda: QDataModel.insertRows(self, row, count, parent)
        )

    def removeRows(self, row, count, parent=INVALID):
        if parent.isValid() or count < 1 or row < 0 or row + count > self.rowCount():
            return False
        return self._structural(
            "删除行", lambda: QDataModel.removeRows(self, row, count, parent)
        )

    def insertColumns(self, column, count, parent=INVALID):
        if parent.isValid() or count < 1 or not 0 <= column <= self.columnCount():
            return False
        if not self._accept(
            self.rowCount() * (2 * self.columnCount() + count) * 8 + 8192
        ):
            return False
        return self._structural(
            "插入列", lambda: QDataModel.insertColumns(self, column, count, parent)
        )

    def removeColumns(self, column, count, parent=INVALID):
        if (
            parent.isValid()
            or count < 1
            or column < 0
            or column + count > self.columnCount()
        ):
            return False
        return self._structural(
            "删除列", lambda: QDataModel.removeColumns(self, column, count, parent),
            removed_columns=self.columnLabels()[column:column + count],
        )

    def moveColumn(
        self,
        sourceParent=INVALID,
        sourceColumn=0,
        destinationParent=INVALID,
        destinationChild=0,
    ):
        if (
            sourceParent.isValid()
            or destinationParent.isValid()
            or not 0 <= sourceColumn < self.columnCount()
            or not 0 <= destinationChild <= self.columnCount()
            or destinationChild in (sourceColumn, sourceColumn + 1)
        ):
            return False
        return self._structural(
            "移动列",
            lambda: QDataModel.moveColumn(
                self, sourceParent, sourceColumn, destinationParent, destinationChild
            ),
        )

    def insertCalculatedColumn(self, column, parent=INVALID):
        if parent.isValid() or not 0 <= column <= self.columnCount():
            return False
        return self._structural(
            "添加计算列",
            lambda: QDataModel.insertCalculatedColumn(self, column, parent),
        )

    def updateColumnExpression(self, column, expression):
        if not self.isCalculatedColumn(column):
            return False
        return self._structural(
            "计算表达式",
            lambda: QDataModel.updateColumnExpression(self, column, expression),
        )
