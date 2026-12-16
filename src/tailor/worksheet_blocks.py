"""Copy and fill rectangular selections without evaluating clipboard text."""

from copy import deepcopy

import numpy as np


FORMULA_MIME = "application/x-curve-worksheet-selection"


def fill_destination(source, row, column):
    top, left, bottom, right = source
    vertical = max(top - row, row - bottom, 0)
    horizontal = max(left - column, column - right, 0)
    if vertical and vertical >= horizontal:
        return (row, left, top-1, right) if row < top else (bottom+1, left, row, right)
    if horizontal:
        return (top, column, bottom, left-1) if column < left else (top, right+1, bottom, column)
    return None


def copied_formulas(model, selections):
    data = model.data_model
    if not data._cell_formulas:
        return []
    positions = {key: i for i, key in enumerate(model.columnLabels())}
    top = min(block.top() for block in selections)
    left = min(block.left() for block in selections)
    records = []
    for address, record in data._cell_formulas.items():
        key, row = address.rsplit(":", 1)
        row, col = int(row), positions.get(key, -1)
        if any(block.top() <= row <= block.bottom() and block.left() <= col <= block.right()
               for block in selections):
            records.append((row-top, col-left, row, col, deepcopy(record)))
    return records


def fill_rectangle(model, source, destination, *, sequential=False, detect=False):
    top, left, bottom, right = source
    row, col, last_row, last_col = destination
    height, width = last_row-row+1, last_col-col+1
    if height <= 0 or width <= 0:
        return False
    if not model._accept(height * width * 16 + 512):
        return False
    data = model.data_model
    array = data.get_values(top, left, bottom, right)
    source_records = data._cell_formulas
    keys = model.columnLabels()
    numeric = False
    along_rows = row < top or row > bottom
    seeds = array[:, 0] if along_rows and array.shape[1] == 1 else (
        array[0] if not along_rows else np.empty(0)
    )
    if (sequential or detect) and seeds.size:
        try:
            seed_values = np.asarray(seeds, dtype=float)
            differences = np.diff(seed_values)
            numeric = np.isfinite(seed_values).all() and (
                sequential or len(differences) and np.allclose(differences, differences[0])
            )
            if numeric and detect and source_records:
                numeric = not any(f"{keys[c]}:{r}" in source_records
                                  for r in range(top, bottom+1) for c in range(left, right+1))
        except (ValueError, TypeError):
            numeric = False
    if numeric:
        step = differences[0] if len(differences) else 1.
        offsets = np.arange(row-top, last_row-top+1) if along_rows else np.arange(col-left, last_col-left+1)
        series = seed_values[0] + offsets * step
        values = series[:, np.newaxis] if along_rows else series[np.newaxis, :]
        return model.setDataFromArray(model.index(row, col), values)
    if sequential:
        model.editRejected.emit("请选中同一行或同一列的数值单元格作为序列起点。")
        return False
    r = (np.arange(row, last_row+1) - top) % array.shape[0]
    c = (np.arange(col, last_col+1) - left) % array.shape[1]
    values = array[np.ix_(r, c)]
    records = []
    if source_records:
        pattern = {(i-top, j-left): source_records[f"{keys[j]}:{i}"]
                   for i in range(top, bottom+1) for j in range(left, right+1)
                   if f"{keys[j]}:{i}" in source_records}
        if pattern:
            records = [(out_r, out_c, top+i, left+j, pattern[i, j])
                       for out_r, i in enumerate(r) for out_c, j in enumerate(c) if (i, j) in pattern]
    return model.write_worksheet_block(model.index(row, col), values, records)
