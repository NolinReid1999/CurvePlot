"""Small settings icons drawn at the device's native resolution."""

from PySide6 import QtCore, QtGui


def ai_icon(color, variant="A"):
    icon = QtGui.QIcon()
    for scale in (1, 2, 3):
        pixmap = QtGui.QPixmap(20 * scale, 20 * scale)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtGui.QPen(QtGui.QColor(color), 1.55, QtCore.Qt.SolidLine,
                                  QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))

        def path(points, close=False):
            vertices = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in points])
            (painter.drawPolygon if close else painter.drawPolyline)(vertices)

        def sparkle(x, y, r):
            path([(x,y-r),(x+r*.28,y-r*.28),(x+r,y),(x+r*.28,y+r*.28),
                  (x,y+r),(x-r*.28,y+r*.28),(x-r,y),(x-r*.28,y-r*.28)], True)

        if variant == "A":
            path([(3,4),(3,16),(17,16)])
            path([(5.5,12.5),(8.5,9),(11,11),(14,7.5)])
            sparkle(15.8,4.2,2.5)
        elif variant == "B":
            sparkle(8.2,11.4,5.7)
            sparkle(15.3,5.1,2.8)
        elif variant == "C":
            path([(4,6),(8,10),(4,14)])
            path([(10.5,14),(16.5,14)])
            sparkle(14.9,5.6,2.9)
        elif variant == "D":
            path([(5.2,11.9),(8.8,8.1),(14.8,5.4)])
            path([(8.8,8.1),(13.3,14.3)])
            for x,y in ((4.6,12.4),(15.2,5.2),(13.5,14.8)):
                painter.drawEllipse(QtCore.QPointF(x,y),1.65,1.65)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
