"""Message boxes using the same palette and action icons as DATAC."""

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QMessageBox

from ui.appearance import action_icon


class MessageBox(QMessageBox):
    """Present Qt messages with DATAC icons that follow the active theme."""
    def showEvent(self, event):
        """Apply themed icons when the message becomes visible."""
        self._update_icons()
        super().showEvent(event)

    def changeEvent(self, event):
        """Refresh the icons after a palette change."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and self.isVisible():
            self._update_icons()

    def _update_icons(self):
        """Set the dialog symbol and update its standard button icons."""
        palette = self.palette()
        kind = self.icon()
        if kind != self.Icon.NoIcon:
            self.setIconPixmap(_message_icon(palette, kind))
            # Retain the semantic type when Qt only stores the custom pixmap.
            self._message_kind = kind
        elif hasattr(self, "_message_kind"):
            self.setIconPixmap(_message_icon(palette, self._message_kind))
        accept = (self.ButtonRole.AcceptRole, self.ButtonRole.YesRole)
        reject = (self.ButtonRole.RejectRole, self.ButtonRole.NoRole, self.ButtonRole.DestructiveRole)
        for button in self.buttons():
            role = self.buttonRole(button)
            symbol = "check" if role in accept else "cross" if role in reject else None
            if self.standardButton(button) == self.StandardButton.Retry or button.property("retryAction"):
                symbol = "retry"
            if symbol is not None:
                button.setIcon(action_icon(palette, symbol))

    @classmethod
    def _show(cls, icon, parent, title, text, buttons, default, *, pixmap=None):
        """Construct a themed modal message and return the selected standard button."""
        box = cls(icon, title, text, buttons, parent)
        if pixmap is not None:
            box.setIconPixmap(pixmap)
        if default != cls.StandardButton.NoButton:
            box.setDefaultButton(default)
        try:
            return cls.StandardButton(box.exec())
        finally:
            box.deleteLater()

    @classmethod
    def information(cls, parent, title, text, buttons=QMessageBox.StandardButton.Ok,
                    default=QMessageBox.StandardButton.NoButton):
        """Show a modal information message."""
        return cls._show(cls.Icon.Information, parent, title, text, buttons, default)

    @classmethod
    def warning(cls, parent, title, text, buttons=QMessageBox.StandardButton.Ok,
                default=QMessageBox.StandardButton.NoButton):
        """Show a modal warning message."""
        return cls._show(cls.Icon.Warning, parent, title, text, buttons, default)

    @classmethod
    def critical(cls, parent, title, text, buttons=QMessageBox.StandardButton.Ok,
                 default=QMessageBox.StandardButton.NoButton):
        """Show a modal error message."""
        return cls._show(cls.Icon.Critical, parent, title, text, buttons, default)

    @classmethod
    def question(cls, parent, title, text, buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                 default=QMessageBox.StandardButton.NoButton):
        """Show a modal question with the given choices."""
        return cls._show(cls.Icon.Question, parent, title, text, buttons, default)

    @classmethod
    def about(cls, parent, title, text):
        """Show the DATAC About dialog with the application logo."""
        logo = parent.windowIcon().pixmap(QSize(64, 64), parent.devicePixelRatioF())
        cls._show(cls.Icon.NoIcon, parent, title, text, cls.StandardButton.Ok,
                  cls.StandardButton.NoButton, pixmap=logo)


def _message_icon(palette, kind):
    """Draw the symbol for the specified message severity."""
    dark = palette.window().color().lightness() < 128
    severity = QMessageBox.Icon
    colors = {
        severity.Information: ("#2561a4", "#8cc5ff", "i"),
        severity.Question: ("#2561a4", "#8cc5ff", "?"),
        severity.Warning: ("#8a520f", "#f0c574", "!"),
        severity.Critical: ("#a5303d", "#ff969d", "!"),
    }
    light, dark_color, symbol = colors[kind]
    pixmap = QPixmap(72, 72)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(dark_color if dark else light))
        if kind == severity.Warning:
            painter.drawPolygon(QPolygonF([QPointF(18, 2), QPointF(35, 32), QPointF(1, 32)]))
        else:
            painter.drawEllipse(QRectF(2, 2, 32, 32))
        painter.setPen(QColor("#202328" if dark else "#ffffff"))
        font = painter.font()
        font.setPixelSize(21)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(QRectF(0, 7 if kind == severity.Warning else 0, 36, 36 if kind != severity.Warning else 28),
                         Qt.AlignmentFlag.AlignCenter, symbol)
    return pixmap
