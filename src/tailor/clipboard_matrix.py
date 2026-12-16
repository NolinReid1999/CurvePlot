"""Numeric spreadsheet clipboard parsing, independent of Qt."""

import csv
import io


def parse_matrix(text: str, formats=(), *, transpose=False) -> list[list]:
    """Parse a pasted spreadsheet or CSV rectangle without dropping empty cells."""
    text = text.lstrip("\ufeff")
    if not text.strip():
        return []
    if "\t" in text:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter="\t"))
    else:
        delimiter = ";" if ";" in text and "," not in text else ","
        if delimiter in text or text.startswith('"'):
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        else:
            rows = [[row] for row in text.splitlines()]
    width = max(map(len, rows))
    if transpose:
        rows = list(zip(*(row + [""] * (width-len(row)) for row in rows), strict=True))
        width = len(rows[0])
    result = []
    for row_number, row in enumerate(rows, 1):
        values = []
        for column, cell in enumerate(row, 1):
            try:
                kind = formats[column - 1] if column <= len(formats) else "numeric"
                values.append(
                    cell
                    if kind != "numeric"
                    else float(cell.strip())
                    if cell.strip()
                    else float("nan")
                )
            except ValueError as exc:
                raise ValueError(
                    f"第 {row_number} 行、第 {column} 列不是有效数值"
                ) from exc
        values.extend([float("nan")] * (width - len(values)))
        result.append(values)
    return result
