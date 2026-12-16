"""Whole-row edits and nondestructive worksheet predicates."""

import operator

import numpy as np
import pandas as pd


COMPARISONS = {
    "eq": ("等于", operator.eq), "ne": ("不等于", operator.ne),
    "ge": ("大于或等于", operator.ge), "gt": ("大于", operator.gt),
    "le": ("小于或等于", operator.le), "lt": ("小于", operator.lt),
}


def filter_mask(frame, rules, *, strict=True):
    result = None
    for key, operation, text, join in rules:
        if key not in frame or operation not in COMPARISONS:
            if not strict:
                return np.zeros(len(frame), dtype=bool)
            continue
        column = frame[key]
        if pd.api.types.is_numeric_dtype(column):
            try:
                value = float(text)
            except (TypeError, ValueError) as error:
                if strict:
                    raise ValueError("数值列筛选条件需要输入数字。") from error
                return np.zeros(len(frame), dtype=bool)
            if not np.isfinite(value):
                if strict:
                    raise ValueError("筛选值必须是有限数字。")
                return np.zeros(len(frame), dtype=bool)
        else:
            value = text
            column = column.astype("string")
        mask = (COMPARISONS[operation][1](column, value) & column.notna()).fillna(False)
        mask = mask.to_numpy(dtype=bool)
        result = mask if result is None else (result | mask if join == "or" else result & mask)
    return result if result is not None else np.ones(len(frame), dtype=bool)


def sort_rows(preferences, columns, ascending):
    model = preferences.sheet.model
    keys = [model.columnLabel(column) for column in columns]

    def apply():
        from tailor.exclusions import remap_rows

        data = model.data_model
        frame = data._data
        order = pd.DataFrame({
            key: pd.to_numeric(frame[key], errors="coerce")
            if model.column_metadata(column).get("format", "numeric") == "numeric"
            else frame[key].astype(str)
            for column, key in zip(columns, keys, strict=True)
        })
        indexes = order.sort_values(keys, ascending=ascending, kind="mergesort", na_position="last").index
        remap_rows(data, indexes)
        data._data = frame.loc[indexes].reset_index(drop=True)
        data.recalculate_all_columns()

    return preferences.change("整行联动排序", apply)


def deduplicate(model, keys, keep):
    frame = model.data_model._data
    # The default worksheet includes unused rows. Keep those rows available
    # for later input even if their selected keys are all blank.
    populated = frame.loc[:, keys].notna().any(axis=1)
    mask = ~(frame.duplicated(subset=keys, keep=keep) & populated)
    return model.keep_rows(mask.to_numpy(dtype=bool), title="工作表去重")
