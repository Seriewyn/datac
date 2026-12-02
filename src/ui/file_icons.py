from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFileIconProvider


def _polyline(painter, points):
    """Draw a file-dialog glyph from connected line segments."""
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def _draw_glyph(painter, glyph):
    """Paint the requested icon using the current painter and palette colors."""
    if glyph == "file":
        _polyline(painter, ((5, 2), (11, 2), (15, 6), (15, 16), (5, 16), (5, 2)))
        _polyline(painter, ((11, 2), (11, 6), (15, 6)))
        for y in (9, 12):
            painter.drawLine(QPointF(7.5, y), QPointF(12.5, y))
    elif glyph in ("folder", "new-folder"):
        path = QPainterPath(QPointF(2, 5))
        path.lineTo(7, 5)
        path.lineTo(8.5, 7)
        path.lineTo(16, 7)
        path.lineTo(16, 15)
        path.lineTo(2, 15)
        path.closeSubpath()
        painter.drawPath(path)
        if glyph == "new-folder":
            painter.drawLine(QPointF(7, 11), QPointF(11, 11))
            painter.drawLine(QPointF(9, 9), QPointF(9, 13))
    elif glyph == "computer":
        painter.drawRoundedRect(QRectF(2, 3, 14, 10), 1, 1)
        painter.drawLine(QPointF(9, 13), QPointF(9, 16))
        painter.drawLine(QPointF(6, 16), QPointF(12, 16))
    elif glyph == "drive":
        painter.drawRoundedRect(QRectF(2, 5, 14, 9), 1, 1)
        painter.drawLine(QPointF(2, 10), QPointF(16, 10))
        painter.drawPoint(QPointF(13, 12))
    elif glyph == "trash":
        _polyline(painter, ((4, 5), (5, 15), (13, 15), (14, 5)))
        painter.drawLine(QPointF(3, 5), QPointF(15, 5))
        painter.drawLine(QPointF(7, 3), QPointF(11, 3))
    elif glyph in ("back", "forward", "up"):
        painter.translate(9, 9)
        painter.rotate({"back": 0, "forward": 180, "up": 90}[glyph])
        _polyline(painter, ((0, -4), (-4, 0), (0, 4)))
        painter.drawLine(QPointF(-4, 0), QPointF(5, 0))
    elif glyph == "list":
        for y in (4, 9, 14):
            painter.drawPoint(QPointF(3, y))
            painter.drawLine(QPointF(6, y), QPointF(15, y))
    elif glyph == "details":
        painter.drawRoundedRect(QRectF(2, 3, 14, 12), 1, 1)
        painter.drawLine(QPointF(7, 3), QPointF(7, 15))
        for y in (7, 11):
            painter.drawLine(QPointF(2, y), QPointF(16, y))


def file_dialog_icon(palette, glyph):
    """Render a named file-dialog symbol to a Qt icon."""
    icon = QIcon()
    role = QPalette.ColorRole
    colors = {
        QIcon.Mode.Normal: palette.color(role.Link if glyph in ("folder", "drive") else role.Text),
        QIcon.Mode.Disabled: palette.color(QPalette.ColorGroup.Disabled, role.Text),
        QIcon.Mode.Selected: palette.color(role.HighlightedText),
    }
    for mode, color in colors.items():
        canvas = QPixmap(36, 36)
        canvas.setDevicePixelRatio(2)
        canvas.fill(Qt.GlobalColor.transparent)
        with QPainter(canvas) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            _draw_glyph(painter, glyph)
        icon.addPixmap(canvas, mode)
    return icon


class ThemedFileIcons(QFileIconProvider):
    """Provide file and folder icons that follow the dialog theme."""
    def __init__(self, palette):
        """Initialize the icon provider with the dialog palette."""
        super().__init__()
        self.update_palette(palette)

    def update_palette(self, palette):
        """Update the colors used for the next icon requests."""
        self.icons = {glyph: file_dialog_icon(palette, glyph)
                      for glyph in ("file", "folder", "computer", "drive", "trash")}

    def icon(self, item):
        """Return an icon appropriate to the requested file or provider icon type."""
        if isinstance(item, QFileInfo):
            glyph = "folder" if item.isDir() else "file"
        else:
            types = self.IconType
            glyph = {
                types.Computer: "computer",
                types.Desktop: "computer",
                types.Trashcan: "trash",
                types.Network: "computer",
                types.Drive: "drive",
                types.Folder: "folder",
                types.File: "file",
            }.get(item, "file")
        return self.icons[glyph]
