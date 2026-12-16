"""Spreadsheet commit and navigation rules, independent of table size."""

import shiboken6
from PySide6 import QtCore, QtWidgets

ARROWS={QtCore.Qt.Key_Left,QtCore.Qt.Key_Right,QtCore.Qt.Key_Up,QtCore.Qt.Key_Down}


class SpreadsheetDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, sheet):
        super().__init__(sheet)
        self.sheet = sheet
        self._session = None
        self._drafts={}

    def setEditorData(self,editor,index):
        super().setEditorData(editor,index)
        draft=self.draft(index)
        if draft is not None and isinstance(editor,QtWidgets.QLineEdit):editor.setText(draft);editor.end(False)

    def setModelData(self,editor,model,index):
        if isinstance(editor,QtWidgets.QLineEdit):
            self._last_commit_ok=model.setData(index,editor.text(),QtCore.Qt.EditRole)
            if self._last_commit_ok:self.clear_draft(index)
        else:super().setModelData(editor,model,index)

    def draft(self, index):
        return self._drafts.get(QtCore.QPersistentModelIndex(index))

    def save_draft(self, index, text):
        self._drafts[QtCore.QPersistentModelIndex(index)] = text
        self.sheet.ui.data_view.viewport().update()

    def clear_draft(self, index):
        self._drafts.pop(QtCore.QPersistentModelIndex(index), None)

    def createEditor(self, parent, option, index):
        editor=super().createEditor(parent,option,index)
        if isinstance(editor,QtWidgets.QLineEdit) and self.sheet.model.column_metadata(index.column()).get('format','numeric')=='numeric':
            view=self.sheet.ui.data_view
            self._session=(editor,QtCore.QPersistentModelIndex(index),view.focusPolicy())
            self._reference=None
            editor.textChanged.connect(lambda text:self._formula_focus(editor,text))
        return editor

    def _formula_focus(self,editor,text):
        if self._session and self._session[0] is editor:
            # Keep Qt from taking focus away from the editor before a viewport
            # mouse press can be interpreted as a cell reference.
            self.sheet.ui.data_view.setFocusPolicy(QtCore.Qt.TabFocus if text.lstrip().startswith('=') else self._session[2])

    def destroyEditor(self,editor,index):
        if self._session and self._session[0] is editor:
            self.sheet.ui.data_view.setFocusPolicy(self._session[2])
            self._session=None;self._reference=None
            self.sheet.ui.data_view.set_formula_reference()
        super().destroyEditor(editor,index)

    def formula_active(self):
        return self.reference_target() is not None

    def reference_target(self):
        if self._session:
            editor,index,_=self._session
            if (shiboken6.isValid(editor) and index.isValid() and editor.isVisible()
                and editor.text().lstrip().startswith('=')):
                return editor, index
        panel = getattr(self.sheet, "worksheet_formula", None)
        return panel.reference_target() if panel is not None else None

    def pick_reference(self, index, anchor=None):
        session = self.reference_target()
        if session is None:return False
        editor,target=session
        if not index.isValid() or index==target:return True
        from tailor.cell_formulas import REFERENCE
        from tailor.column_titles import letters
        source=self.sheet.page_model.mapToSource(index)
        if not source.isValid():return True
        text=editor.text();pos=editor.cursorPosition()
        start=editor.selectionStart()
        if start>=0:end=start+len(editor.selectedText())
        elif getattr(self, "_reference", None) and self._reference[0] is editor and self._reference[1]==text and self._reference[3]==pos:
            _,_,start,end=self._reference
        else:
            # Clicking again on the same formula operand replaces its A1
            # reference; typing an operator starts a new operand.
            token=next((m for m in REFERENCE.finditer(text) if m.start()<=pos<=m.end()),None)
            if token:start,end=token.span()
            elif text[:pos].rstrip().endswith(tuple('=+-*/%^(,')):start=end=pos
            else:
                self.sheet.main_window.statusBar().showMessage('请先输入运算符，或选中要替换的引用。',2500)
                editor.setFocus();return True
        start=max(start,text.index('=')+1)
        end=max(start,end)
        address=letters(source.column())+str(source.row()+1)
        if anchor is not None and anchor.isValid() and anchor != index:
            first = self.sheet.page_model.mapToSource(anchor)
            low_row, high_row = sorted((first.row(), source.row()))
            low_column, high_column = sorted((first.column(), source.column()))
            address = f"{letters(low_column)}{low_row+1}:{letters(high_column)}{high_row+1}"
        editor.setSelection(start,end-start);editor.insert(address)
        self._reference=(editor,editor.text(),start,start+len(address))
        self.sheet.ui.data_view.set_formula_reference(anchor if anchor is not None else index, index)
        editor.setFocus()
        return True

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self._drafts:
            draft=self._drafts.get(QtCore.QPersistentModelIndex(index))
            if draft is not None:option.text=draft
        meta = self.sheet.model.column_metadata(index.column())
        option.displayAlignment = {
            "left": QtCore.Qt.AlignLeft,
            "center": QtCore.Qt.AlignHCenter,
            "right": QtCore.Qt.AlignRight,
        }.get(meta.get("halign"), QtCore.Qt.AlignRight) | {
            "top": QtCore.Qt.AlignTop,
            "center": QtCore.Qt.AlignVCenter,
            "bottom": QtCore.Qt.AlignBottom,
        }.get(meta.get("valign"), QtCore.Qt.AlignVCenter)

    def eventFilter(self, editor, event):
        arrow=event.type()==QtCore.QEvent.KeyPress and event.key() in ARROWS and not (event.modifiers() & ~QtCore.Qt.KeypadModifier)
        if event.type() == QtCore.QEvent.KeyPress and (arrow or event.key() in (
            QtCore.Qt.Key_Return,
            QtCore.Qt.Key_Enter,
            QtCore.Qt.Key_Tab,
            QtCore.Qt.Key_Backtab,
        )):
            index=QtCore.QModelIndex(self._session[1]) if self._session and self._session[0] is editor else self.sheet.ui.data_view.currentIndex()
            entered=editor.text() if isinstance(editor,QtWidgets.QLineEdit) else None
            valid=True
            if isinstance(editor, QtWidgets.QLineEdit) and index.isValid() and self.sheet.model.column_metadata(index.column()).get("format", "numeric") == "numeric":
                try:
                    if editor.text().strip():
                        if editor.text().strip().startswith('='):
                            from tailor.cell_formulas import compile_formula
                            compile_formula(editor.text(),self.sheet.model.data_model)
                        else:float(editor.text())
                except (ValueError,SyntaxError,OverflowError):
                    valid=False
                    if arrow:
                        self._drafts[QtCore.QPersistentModelIndex(index)]=entered
                    else:
                        editor.setToolTip("请输入有效数值或 =A1+3 形式的公式，或按 Esc 保留原值。")
                        self.sheet.main_window.statusBar().showMessage("无效数值未写入；请修正或按 Esc 取消。")
                        editor.selectAll()
                        return True
            if valid:
                self._last_commit_ok=None
                self.commitData.emit(editor)
                if self._last_commit_ok is False:
                    if not arrow:return True
                    self._drafts[QtCore.QPersistentModelIndex(index)]=entered
            if arrow and QtCore.QPersistentModelIndex(index) in self._drafts:
                self.sheet.main_window.statusBar().showMessage('输入已保留在原格，返回可继续编辑。',3000)
            self.closeEditor.emit(editor, QtWidgets.QAbstractItemDelegate.NoHint)
            backwards = (
                bool(event.modifiers() & QtCore.Qt.ShiftModifier)
                or event.key() == QtCore.Qt.Key_Backtab
            )
            self.sheet.move_after_edit(index, event.key(), backwards)
            return True
        return super().eventFilter(editor, event)
