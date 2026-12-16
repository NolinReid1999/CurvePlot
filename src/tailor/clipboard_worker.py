"""Prepare large clipboard rectangles away from the Qt event loop."""

import re
import time

import numpy as np
from PySide6 import QtCore

from tailor.clipboard_matrix import parse_matrix


def cell_text(value):
    return (
        ""
        if value is None or isinstance(value, (float, np.floating)) and np.isnan(value)
        else str(value)
    )


QUOTED_CELL = re.compile(r'[\t\r\n",;]')


def row_text(values):
    fields = [cell_text(value) for value in values]
    if fields == [""]:
        return '""'
    return "\t".join(
        '"' + field.replace('"', '""') + '"' if QUOTED_CELL.search(field) else field
        for field in fields
    )


class ClipboardReader(QtCore.QThread):
    def __init__(self, text, parent=None, formats=(), *, transpose=False):
        super().__init__(parent)
        self.text = text
        self.formats = formats
        self.transpose = transpose
        self.result = None
        self.error = None

    def run(self):
        try:
            rows = parse_matrix(self.text, self.formats, transpose=self.transpose)
            if rows:
                dtype = object if any(kind != "numeric" for kind in self.formats) else float
                self.result = np.asarray(rows, dtype=dtype)
        except (ValueError, TypeError, OverflowError, MemoryError) as error:
            self.error = str(error) or type(error).__name__
        finally:
            self.text = ""


class ClipboardWriter(QtCore.QThread):
    def __init__(self, values, parent=None):
        super().__init__(parent)
        self.values = values
        self.result = None
        self.error = None

    def run(self):
        try:
            chunks = []
            for start in range(0, len(self.values), 2048):
                chunks.append(
                    "\n".join(row_text(row) for row in self.values[start : start + 2048])
                )
                # CPython string joins can retain the GIL across generator resumes.
                # Yield between bounded chunks so Qt's main thread can handle input.
                time.sleep(0.001)
            self.result = "\n".join(chunks)
        except (ValueError, TypeError, OverflowError, MemoryError) as error:
            self.error = str(error) or type(error).__name__
        finally:
            self.values = None
