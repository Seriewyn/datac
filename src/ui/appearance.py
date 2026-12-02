"""Application branding, themes and Qt action icons."""

from pathlib import Path
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF


LIGHT_BACKGROUND = "#ffffff"
DARK_BACKGROUND = "#1d1f22"


def application_icon() -> QIcon:
    """Load the platform's DATAC icon, with a transparent PNG fallback."""
    resources = Path(__file__).resolve().parents[1] / "resources"
    filename = {"win32": "datac.ico", "darwin": "datac.icns"}.get(sys.platform, "logo.svg")
    icon = QIcon(str(resources / filename))
    if icon.pixmap(32, 32).isNull():
        return QIcon(str(resources / "logo-1024.png"))
    return icon


def action_icon(palette, symbol, size=18, *, stroke=2):
    """Draw an action symbol in colors appropriate to the active palette."""
    dark = palette.window().color().lightness() < 128
    colors = {
        "check": ("#267442", "#86dba1"),
        "play": ("#00a840", "#48f489"),
        "pause": ("#c47b00", "#ffca38"),
        "stop": ("#f12d47", "#ff5268"),
        "cross": ("#a5303d", "#ff969d"),
        "retry": ("#2561a4", "#8cc5ff"),
    }
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled):
        color = (QColor(colors[symbol][dark]) if mode == QIcon.Mode.Normal
                 else palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText))
        canvas = QPixmap(size * 2, size * 2)
        canvas.setDevicePixelRatio(2)
        canvas.fill(Qt.GlobalColor.transparent)
        with QPainter(canvas) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(size / 18, size / 18)
            painter.setPen(QPen(color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            if symbol == "check":
                painter.drawPolyline(QPolygonF([QPointF(3, 9), QPointF(7, 13), QPointF(15, 5)]))
            elif symbol == "cross":
                painter.drawLine(QPointF(5, 5), QPointF(13, 13))
                painter.drawLine(QPointF(13, 5), QPointF(5, 13))
            elif symbol == "retry":
                painter.drawArc(QRectF(3, 3, 12, 12), 40 * 16, 275 * 16)
                painter.drawPolyline(QPolygonF([QPointF(11, 4), QPointF(15, 5), QPointF(15, 1)]))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                if symbol == "play":
                    painter.drawPolygon(QPolygonF([QPointF(5, 2), QPointF(15, 9), QPointF(5, 16)]))
                elif symbol == "pause":
                    painter.drawRect(QRectF(4, 3, 3.5, 12))
                    painter.drawRect(QRectF(10.5, 3, 3.5, 12))
                else:
                    painter.drawRect(QRectF(4, 4, 10, 10))
        icon.addPixmap(canvas, mode)
    return icon


def apply_theme(app, theme):
    """Apply the system, light or dark palette to the Qt application."""
    if app is None:
        return
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        schemes = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
        hints.setColorScheme(schemes.get(theme, Qt.ColorScheme.Unknown))

    if theme not in ("light", "dark"):
        app.setPalette(QPalette())
        return

    dark = theme == "dark"
    role = QPalette.ColorRole
    palette = QPalette()
    colors = {
        role.Window: ("#f0f1f3", "#26282c"),
        role.Base: (LIGHT_BACKGROUND, DARK_BACKGROUND),
        role.AlternateBase: ("#f4f6f8", "#292c30"),
        role.Button: ("#e9ebef", "#34373c"),
        role.WindowText: ("#202328", "#eceef1"),
        role.Text: ("#202328", "#eceef1"),
        role.ButtonText: ("#202328", "#eceef1"),
        role.PlaceholderText: ("#666d78", "#a3a9b2"),
        role.ToolTipBase: ("#fffff0", "#34373c"),
        role.ToolTipText: ("#202328", "#eceef1"),
        role.Highlight: ("#2363ab", "#4080bf"),
        role.HighlightedText: ("#ffffff", "#ffffff"),
        role.Link: ("#1e59a0", "#8cc5ff"),
    }
    for key, (light_color, dark_color) in colors.items():
        palette.setColor(key, QColor(dark_color if dark else light_color))
    for key in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor("#878c95" if dark else "#767c85"))
    app.setPalette(palette)
