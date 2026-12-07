"""Application branding, themes and Qt action icons."""

from math import cos, sin, tau
from pathlib import Path
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF


LIGHT_BACKGROUND = "#ffffff"
DARK_BACKGROUND = "#1d1f22"


def application_icon() -> QIcon:
    """Load the platform's DATAC icon, with a transparent PNG fallback."""
    resources = Path(__file__).resolve().parents[1] / "resources"
    if sys.platform == "darwin":
        logo = QPixmap(str(resources / "logo-1024.png"))
        if not logo.isNull():
            canvas = QPixmap(logo.size())
            canvas.fill(Qt.GlobalColor.transparent)
            inset_x = logo.width() // 10
            inset_y = logo.height() // 10
            with QPainter(canvas) as painter:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(canvas.rect().adjusted(inset_x, inset_y, -inset_x, -inset_y), logo)
            return QIcon(canvas)
    filename = "datac.ico" if sys.platform == "win32" else "logo.svg"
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
        "expand": ("#202328", "#ffffff"),
        "collapse": ("#202328", "#ffffff"),
        "zoom": ("#202328", "#ffffff"),
        "highlight": ("#202328", "#ffffff"),
        "gear": ("#202328", "#ffffff"),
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
                painter.drawArc(QRectF(3, 3, 12, 12), 45 * 16, 285 * 16)
                painter.drawPolyline(QPolygonF([
                    QPointF(9.5, 4.75), QPointF(13.25, 4.75), QPointF(13.25, 1),
                ]))
            elif symbol in ("expand", "collapse"):
                points = ((2, 7, 2, 2, 7, 2) if symbol == "expand" else (2, 7, 7, 7, 7, 2))
                corner = [QPointF(x, y) for x, y in zip(points[::2], points[1::2])]
                for flip_x in (False, True):
                    for flip_y in (False, True):
                        painter.drawPolyline(QPolygonF([
                            QPointF(18 - p.x() if flip_x else p.x(), 18 - p.y() if flip_y else p.y())
                            for p in corner
                        ]))
            elif symbol == "zoom":
                painter.drawEllipse(QRectF(2, 2, 10, 10))
                painter.drawLine(QPointF(11, 11), QPointF(16, 16))
            elif symbol == "highlight":
                painter.drawPolygon(QPolygonF([
                    QPointF(7, 3), QPointF(8.5, 7.5), QPointF(13, 9), QPointF(8.5, 10.5),
                    QPointF(7, 15), QPointF(5.5, 10.5), QPointF(1, 9), QPointF(5.5, 7.5),
                ]))
                painter.drawLine(QPointF(14, 2), QPointF(14, 6))
                painter.drawLine(QPointF(12, 4), QPointF(16, 4))
            elif symbol == "gear":
                points = []
                for tooth in range(8):
                    for offset, radius in ((-0.36, 5.8), (-0.20, 7.6), (0.20, 7.6), (0.36, 5.8)):
                        angle = tau * (tooth + offset) / 8
                        points.append(QPointF(9 + radius * cos(angle), 9 + radius * sin(angle)))
                painter.drawPolygon(QPolygonF(points))
                painter.drawEllipse(QRectF(6.5, 6.5, 5, 5))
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
    """Apply DATAC's light or dark palette, following the system in Auto mode."""
    if app is None:
        return
    hints = app.styleHints()
    if not hasattr(app, "_datac_theme_mode") and hasattr(hints, "colorSchemeChanged"):
        def system_theme_changed():
            if app._datac_theme_mode == "auto":
                _apply_auto_theme(app)

        # Qt updates the system palette after emitting colorSchemeChanged.
        hints.colorSchemeChanged.connect(system_theme_changed, Qt.ConnectionType.QueuedConnection)
    app._datac_theme_mode = theme if theme in ("light", "dark") else "auto"
    if hasattr(hints, "setColorScheme"):
        schemes = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
        hints.setColorScheme(schemes.get(app._datac_theme_mode, Qt.ColorScheme.Unknown))

    if app._datac_theme_mode == "auto":
        _apply_auto_theme(app)
    else:
        _apply_datac_palette(app, dark=theme == "dark")


def _apply_auto_theme(app):
    hints = app.styleHints()
    scheme = hints.colorScheme() if hasattr(hints, "colorScheme") else None
    if scheme is None or scheme == Qt.ColorScheme.Unknown:
        dark = app.style().standardPalette().window().color().lightness() < 128
    else:
        dark = scheme == Qt.ColorScheme.Dark
    _apply_datac_palette(app, dark=dark)


def _apply_datac_palette(app, *, dark):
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
