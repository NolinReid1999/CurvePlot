"""Describe the same Qt standard shortcuts using the current platform's keys."""
import sys
from PySide6 import QtGui


def shortcut(name):
    key = getattr(QtGui.QKeySequence.StandardKey, name)
    return QtGui.QKeySequence(key).toString(QtGui.QKeySequence.NativeText)


def multi_select_modifier():
    return '⌘' if sys.platform == 'darwin' else 'Ctrl'
