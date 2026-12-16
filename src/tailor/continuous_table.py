"""Continuous virtual table with range-based selection and bounded header painting."""

import weakref

from PySide6 import QtCore, QtGui, QtWidgets


class ContinuousTable(QtCore.QIdentityProxyModel):
    """Expose all source rows; QTableView requests only visible cell values."""

    offset = 0  # Compatibility for source-coordinate helpers; never a page offset.

    def show_row(self, row):
        """No model reset is needed to scroll to a source row."""

    def mapSelectionToSource(self, selection):
        result = QtCore.QItemSelection()
        for block in selection:
            result.select(
                self.mapToSource(block.topLeft()), self.mapToSource(block.bottomRight())
            )
        return result

    def mapSelectionFromSource(self, selection):
        result = QtCore.QItemSelection()
        for block in selection:
            result.select(
                self.mapFromSource(block.topLeft()),
                self.mapFromSource(block.bottomRight()),
            )
        return result


class FastHeader(QtWidgets.QHeaderView):
    """Avoid Qt's full-column flag scan when painting selected header sections."""

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setHighlightSections(False)
        self.setSectionsClickable(True)

    def paintSection(self, painter, rect, section):
        # initStyleOptionForIndex/paintSection can call isColumnSelected(),
        # which walks every row even when only a header needs repainting.
        option = QtWidgets.QStyleOptionHeader()
        self.initStyleOption(option)
        option.rect = rect
        option.section = section
        option.orientation = self.orientation()
        option.textAlignment = QtCore.Qt.AlignCenter
        text = str(
            self.model().headerData(section, self.orientation(), QtCore.Qt.DisplayRole)
            or ""
        )
        option.text = self.fontMetrics().elidedText(
            text, QtCore.Qt.ElideRight, max(0, rect.width() - 12)
        )
        painter.save()
        self.style().drawControl(QtWidgets.QStyle.CE_Header, option, painter, self)
        painter.restore()
        selection = self.selectionModel()
        if selection is None:
            return
        horizontal = self.orientation() == QtCore.Qt.Horizontal
        for block in selection.selection():
            first, last = (
                (block.left(), block.right())
                if horizontal
                else (block.top(), block.bottom())
            )
            if first <= section <= last:
                painter.save()
                color = self.palette().color(QtGui.QPalette.Highlight)
                stripe = QtCore.QRect(rect.left(), rect.bottom() - 2, rect.width(), 3)
                painter.fillRect(stripe, color)
                painter.restore()
                break


class RowHeader(FastHeader):
    """Keep the row reached during a header drag in view."""

    def __init__(self, sheet):
        super().__init__(QtCore.Qt.Vertical, sheet)
        self.sheet = sheet
        self.anchor = None
        self._drag_origin = None
        self._scroll = QtCore.QTimer(self, interval=70)
        self._scroll.timeout.connect(self.scroll_selection)

    def mousePressEvent(self, event):
        number = self.logicalIndexAt(event.position().toPoint())
        if event.button() != QtCore.Qt.LeftButton or number < 0 or not self.model().columnCount():
            return super().mousePressEvent(event)
        selection = self.selectionModel()
        modifiers = event.modifiers()
        if (self.anchor is None or self.anchor >= self.model().rowCount()
            or not modifiers & QtCore.Qt.ShiftModifier):
            self.anchor = number
        self._drag_origin = self.anchor
        self._drag_row = number
        self._drag_base = QtCore.QItemSelection()
        if modifiers & (QtCore.Qt.ControlModifier | QtCore.Qt.MetaModifier):
            self._drag_base = QtCore.QItemSelection(selection.selection())
            flags = QtCore.QItemSelectionModel.Toggle
        else:
            flags = QtCore.QItemSelectionModel.ClearAndSelect
        block = self.selection_between(self.anchor, number)
        self.sheet.set_header_selection("row")
        selection.select(block, flags)
        selection.setCurrentIndex(self.model().index(number, 0), QtCore.QItemSelectionModel.NoUpdate)
        event.accept()

    def selection_between(self, first, last):
        model = self.model()
        return QtCore.QItemSelection(model.index(min(first, last), 0),
                                     model.index(max(first, last), model.columnCount()-1))

    def select_drag_row(self, number):
        if number < 0 or number == self._drag_row:
            return
        self._drag_row = number
        block = QtCore.QItemSelection(self._drag_base)
        block.merge(self.selection_between(self._drag_origin, number), QtCore.QItemSelectionModel.Select)
        self.selectionModel().select(block, QtCore.QItemSelectionModel.ClearAndSelect)
        self.sheet.ui.data_view.reveal_row(number, direction=-1 if number < self._drag_origin else 1)

    def mouseMoveEvent(self, event):
        if self._drag_origin is None or not event.buttons() & QtCore.Qt.LeftButton:
            return super().mouseMoveEvent(event)
        coordinate = int(event.position().y())
        height = self.viewport().height()
        self.select_drag_row(self.logicalIndexAt(max(0, min(height-1, coordinate))))
        self._direction = -1 if coordinate < 14 else 1 if coordinate >= height-14 else 0
        if self._direction:
            if not self._scroll.isActive():
                self._scroll.start()
        else:
            self._scroll.stop()
        event.accept()

    def scroll_selection(self):
        number = self.sheet.ui.data_view.adjacent_row(self._drag_row, self._direction)
        if number < 0:
            self._scroll.stop()
        else:
            self.select_drag_row(number)

    def mouseReleaseEvent(self, event):
        if self._drag_origin is None or event.button() != QtCore.Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        self._scroll.stop()
        self._drag_origin = None
        event.accept()


class VirtualTableAccessibility(QtWidgets.QAccessibleWidget):
    """Expose keyboard focus and a current-cell summary, never millions of AX children.

    macOS eagerly constructs native children for a Qt table notification. The
    full data grid remains in the model; cell-by-cell screen-reader navigation
    needs a separate virtual accessibility implementation in a later stage.
    """

    def __init__(self, view):
        super().__init__(view, QtGui.QAccessible.Pane, "工作表数据")
        self._view = weakref.ref(view)

    def childCount(self):
        return 0

    def child(self, index):
        return None

    def childAt(self, x, y):
        return None

    def indexOfChild(self, child):
        return -1

    def text(self, kind):
        view = self._view()
        if (
            kind in (QtGui.QAccessible.Description, QtGui.QAccessible.Value)
            and view is not None
        ):
            model = view.model()
            if model is not None:
                index = view.currentIndex()
                count = sum(
                    block.width() * block.height()
                    for block in view.selectionModel().selection()
                )
                value = model.data(index) if index.isValid() else ""
                return (
                    f"{model.rowCount():,} 行 × {model.columnCount()} 列；"
                    f"当前第 {index.row() + 1} 行，第 {index.column() + 1} 列，值 {value}；"
                    f"选中 {count:,} 个单元格。方向键移动，F2 编辑。"
                )
        return super().text(kind)


def table_accessibility_factory(class_name, obj):
    if isinstance(obj, ContinuousTableView):
        interface = VirtualTableAccessibility(obj)
        obj._virtual_accessibility = interface
        return interface
    return None


class ContinuousTableView(QtWidgets.QTableView):
    """Keep bulk selection notifications bounded with accessibility enabled.

    Qt 6.9 QTableView expands both selection deltas just to obtain their first
    cell for accessibility. A range notification avoids enumerating all source
    rows; the selection model remains intact for navigation and data operations.
    """

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._cell_drag_scroll=QtCore.QTimer(self)
        self._cell_drag_scroll.setInterval(70)
        self._cell_drag_scroll.timeout.connect(self._advance_cell_drag)
        self._saved_autoscroll=None
        self._formula_range = None
        self._formula_anchor = QtCore.QModelIndex()
        self._fill_drag = None
        self._fill_target = QtCore.QModelIndex()

    def fill_corner(self):
        selection = self.selectionModel()
        if selection is None or not hasattr(self, "parent_sheet"):
            return QtCore.QRect(), None
        blocks = selection.selection()
        if len(blocks) != 1:
            return QtCore.QRect(), None
        block = blocks[0]
        rect = self.visualRect(block.bottomRight())
        if not rect.isValid() or not self.viewport().rect().intersects(rect):
            return QtCore.QRect(), None
        position = rect.bottomRight()
        return QtCore.QRect(position.x()-4, position.y()-4, 8, 8), block

    def set_formula_reference(self, start=None, end=None):
        self._formula_range = (QtCore.QPersistentModelIndex(start), QtCore.QPersistentModelIndex(end)) if start is not None else None
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        corner, _ = self.fill_corner()
        painter = QtGui.QPainter(self.viewport())
        if not corner.isEmpty() and self._formula_range is None and self.state() != QtWidgets.QAbstractItemView.State.EditingState:
            painter.fillRect(corner, self.palette().highlight())
            painter.setPen(self.palette().base().color())
            painter.drawRect(corner.adjusted(0, 0, -1, -1))
        if self._fill_drag is not None and self._fill_target.isValid():
            self.paint_fill_range(painter)
        if self._formula_range is not None:
            first, last = self._formula_range
            if not (first.isValid() and last.isValid()):
                return
            rect = self.visualRect(QtCore.QModelIndex(first)).united(self.visualRect(QtCore.QModelIndex(last)))
            painter.fillRect(rect, QtGui.QColor(30, 137, 112, 22))
            painter.setPen(QtGui.QPen(QtGui.QColor("#22866f"), 2))
            painter.drawRect(rect.adjusted(1, 1, -1, -1))

    def paint_fill_range(self, painter):
        from tailor.worksheet_blocks import fill_destination

        block, target = self._fill_drag, self._fill_target
        source = block.top(), block.left(), block.bottom(), block.right()
        destination = fill_destination(source, target.row(), target.column())
        if destination is not None:
            top, left, bottom, right = source
            first_row, first_col, last_row, last_col = destination
            model = self.model()
            first = model.index(min(top, first_row), min(left, first_col))
            last = model.index(max(bottom, last_row), max(right, last_col))
            preview = self.visualRect(first).united(self.visualRect(last))
            dark = self.palette().base().color().lightness() < 128
            stroke = QtGui.QColor("#9ad6ff" if dark else "#00519c")
            halo = QtGui.QColor("#17212b" if dark else "#ffffff")
            tint = QtGui.QColor(stroke)
            tint.setAlpha(32)
            painter.fillRect(preview.intersected(self.viewport().rect()), tint)
            bounds = preview.adjusted(2, 2, -2, -2)
            painter.setPen(QtGui.QPen(halo, 4))
            painter.drawRect(bounds)
            painter.setPen(QtGui.QPen(stroke, 2))
            painter.drawRect(bounds)

    def _stop_cell_drag_scroll(self):
        self._cell_drag_scroll.stop()
        if self._saved_autoscroll is not None:
            self.setAutoScroll(self._saved_autoscroll);self._saved_autoscroll=None

    def _advance_cell_drag(self):
        if self.state()!=QtWidgets.QAbstractItemView.DragSelectingState:
            self._stop_cell_drag_scroll();return
        column=self.adjacent_column(self._drag_column,self._drag_edge)
        if column<0:self._cell_drag_scroll.stop();return
        self.reveal_column(column,direction=-1 if column<self._drag_origin else 1)
        viewport=self.viewport()
        x=self.columnViewportPosition(column)+self.columnWidth(column)//2
        point=QtCore.QPoint(max(0,min(viewport.width()-1,x)),max(0,min(viewport.height()-1,self._drag_point.y())))
        move=QtGui.QMouseEvent(QtCore.QEvent.MouseMove,QtCore.QPointF(point),QtCore.QPointF(viewport.mapToGlobal(point)),QtCore.Qt.NoButton,QtCore.Qt.LeftButton,self._drag_modifiers)
        # Extend Qt's own selection anchor/keyboard modifiers after scrolling,
        # rather than rebuilding the user's selection from visible cells.
        super().mouseMoveEvent(move)
        self._drag_column=column

    def adjacent_column(self,column,direction):
        header=self.horizontalHeader()
        visual=header.visualIndex(column)+direction
        while 0<=visual<header.count():
            logical=header.logicalIndex(visual)
            if not header.isSectionHidden(logical):return logical
            visual+=direction
        return -1

    def reveal_column(self, column, peek=40, direction=1):
        """Show the whole target plus some context without moving the row."""
        if not 0<=column<self.model().columnCount() or self.isColumnHidden(column):return
        bar=self.horizontalScrollBar()
        left=self.columnViewportPosition(column)
        right=left+self.columnWidth(column)
        width=self.viewport().width()
        peek=min(peek,max(0,width-self.columnWidth(column)))
        if self.adjacent_column(column,direction)<0:peek=0
        low=peek if direction<0 else 0
        high=width-(peek if direction>0 else 0)
        if right>high:bar.setValue(bar.value()+right-high)
        elif left<low:bar.setValue(bar.value()+left-low)

    def adjacent_row(self, row, direction):
        row += direction
        while 0 <= row < self.model().rowCount():
            if not self.isRowHidden(row):
                return row
            row += direction
        return -1

    def reveal_row(self, row, peek=10, direction=1):
        if not 0 <= row < self.model().rowCount() or self.isRowHidden(row):
            return
        bar = self.verticalScrollBar()
        top = self.rowViewportPosition(row)
        height = self.viewport().height()
        bottom = top + self.rowHeight(row)
        peek = min(peek, max(0, height-self.rowHeight(row))) if self.adjacent_row(row, direction) >= 0 else 0
        low, high = (peek, height) if direction < 0 else (0, height-peek)
        if bottom > high:
            bar.setValue(bar.value()+bottom-high)
        elif top < low:
            bar.setValue(bar.value()+top-low)

    def mousePressEvent(self,event):
        self._stop_cell_drag_scroll()
        index=self.indexAt(event.position().toPoint())
        delegate=self.itemDelegate()
        if event.button()==QtCore.Qt.LeftButton and hasattr(delegate,'pick_reference') and delegate.pick_reference(index):
            self._formula_anchor = index
            self._formula_press=True;event.accept();return
        self._formula_press=False
        if event.button() == QtCore.Qt.LeftButton:
            panel = getattr(getattr(self, "parent_sheet", None), "worksheet_formula", None)
            if panel is not None and panel.target.isValid() and not panel.commit():
                event.accept()
                return
            corner, block = self.fill_corner()
            if corner.contains(event.position().toPoint()):
                self._fill_drag = block
                self._fill_target = index
                event.accept()
                return
        self._drag_origin=index.column()
        self._drag_column=self._drag_origin
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self,event):
        delegate=self.itemDelegate()
        if event.button()==QtCore.Qt.LeftButton and hasattr(delegate,'pick_reference') and delegate.pick_reference(self.indexAt(event.position().toPoint())):
            self._formula_anchor = self.indexAt(event.position().toPoint())
            self._formula_press=True;event.accept();return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self,event):
        if getattr(self,'_formula_press',False):
            self.itemDelegate().pick_reference(self.indexAt(event.position().toPoint()), self._formula_anchor)
            event.accept()
            return
        if self._fill_drag is not None:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self._fill_target = index
                self.viewport().update()
            event.accept()
            return
        self._drag_point=event.position().toPoint()
        dragging=bool(event.buttons() & QtCore.Qt.LeftButton) and getattr(self,'_drag_origin',-1)>=0
        self._drag_edge=(-1 if self._drag_point.x()<16 else 1 if self._drag_point.x()>=self.viewport().width()-16 else 0) if dragging else 0
        if self._drag_edge and self._saved_autoscroll is None:
            self._saved_autoscroll=self.hasAutoScroll();self.setAutoScroll(False)
        elif not self._drag_edge:self._stop_cell_drag_scroll()
        super().mouseMoveEvent(event)
        if dragging and self.state()==QtWidgets.QAbstractItemView.DragSelectingState:
            index=self.indexAt(self._drag_point)
            if index.isValid() and index.column()!=getattr(self,'_drag_column',-1):
                self._drag_column=index.column()
                self.reveal_column(index.column(),direction=-1 if index.column()<getattr(self,'_drag_origin',0) else 1)
            if self._drag_edge and not self._cell_drag_scroll.isActive():
                self._drag_modifiers=event.modifiers();self._cell_drag_scroll.start()

    def mouseReleaseEvent(self,event):
        self._stop_cell_drag_scroll()
        if self._fill_drag is not None and event.button() == QtCore.Qt.LeftButton:
            block, self._fill_drag = self._fill_drag, None
            target, self._fill_target = self._fill_target, QtCore.QModelIndex()
            if target.isValid():
                self.parent_sheet.fill_by_handle(block, target)
            self.viewport().update()
            event.accept()
            return
        if getattr(self,'_formula_press',False):
            self._formula_press=False;event.accept();return
        super().mouseReleaseEvent(event)

    def selectionChanged(self, selected, deselected):
        QtWidgets.QAbstractItemView.selectionChanged(self, selected, deselected)
        if QtGui.QAccessible.isActive():
            event = QtGui.QAccessibleEvent(self, QtGui.QAccessible.SelectionWithin)
            QtGui.QAccessible.updateAccessibility(event)
        self.horizontalHeader().viewport().update()
        self.verticalHeader().viewport().update()

    def currentChanged(self, current, previous):
        # QTableView's currentChanged also emits a flattened virtual child ID.
        # Our accessible pane reports the source coordinates on the root instead.
        QtWidgets.QAbstractItemView.currentChanged(self, current, previous)
        if QtGui.QAccessible.isActive():
            kind = (
                QtGui.QAccessible.Focus
                if self.hasFocus()
                else QtGui.QAccessible.DescriptionChanged
            )
            QtGui.QAccessible.updateAccessibility(QtGui.QAccessibleEvent(self, kind))


# Register only our table type; other widgets retain Qt's normal accessibility.
QtGui.QAccessible.installFactory(table_accessibility_factory)
