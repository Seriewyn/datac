import sys

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory


def is_edit_enter(event):
    """Recognize Enter and keypad Enter without shortcut modifiers."""
    return (
        event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    )


def style_table(table):
    """Apply the shared table heading, row and selection style."""
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
    header.setSectionsClickable(False)
    header.setHighlightSections(False)
    font = header.font()
    font.setWeight(QFont.Weight.DemiBold)
    header.setFont(font)
    soften_table_selection(table)


def soften_table_selection(table):
    """Install a palette watcher and apply the softer selection color."""
    if sys.platform == "win32":
        # Native Windows item views can paint the system accent over the palette.
        style = QStyleFactory.create("Fusion")
        style.setParent(table)
        table.setStyle(style)
    watcher = SelectionPalette(table)
    table.installEventFilter(watcher)
    watcher.apply()


class SelectionPalette(QObject):
    """Keep selected table cells readable in both application themes."""
    def eventFilter(self, watched, event):
        """Refresh the selection colors when the palette changes."""
        if event.type() in (QEvent.Type.ApplicationPaletteChange, QEvent.Type.PaletteChange):
            self.apply()
        return super().eventFilter(watched, event)

    def apply(self):
        """Apply the derived selection palette to the watched table."""
        _apply_selection_palette(self.parent())


def _apply_selection_palette(table):
    """Blend the highlight with the table background and preserve text contrast."""
    palette = table.palette()
    system_palette = QApplication.palette()
    role = QPalette.ColorRole
    changed = False
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        base = system_palette.color(group, role.Base)
        highlight = system_palette.color(group, role.Highlight)
        weight = 0.32 if base.lightness() < 128 else 0.20
        if sys.platform == "win32":
            weight *= 0.75
        color = QColor.fromRgbF(
            base.redF() + weight * (highlight.redF() - base.redF()),
            base.greenF() + weight * (highlight.greenF() - base.greenF()),
            base.blueF() + weight * (highlight.blueF() - base.blueF()),
        )
        text = system_palette.color(group, role.Text)
        if palette.color(group, role.Highlight) != color or palette.color(group, role.HighlightedText) != text:
            palette.setColor(group, role.Highlight, color)
            palette.setColor(group, role.HighlightedText, text)
            changed = True
    if changed:
        table.setPalette(palette)
