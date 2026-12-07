"""Edit one sensor's custom scaling function."""

from io import StringIO
import keyword
import tokenize

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QFontDatabase, QPalette, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from acquisition.scaling import CONSTANTS, DEFAULT_SCALING, FUNCTIONS, parse_scaling
from localization import tr


INDENT_WIDTH = 4


class ScalingHighlighter(QSyntaxHighlighter):
    """Color the Python tokens used in the formula editor."""

    def __init__(self, editor):
        super().__init__(editor.document())
        self.editor = editor

    def highlightBlock(self, text):
        dark = self.editor.palette().color(QPalette.ColorRole.Base).lightness() < 128
        colors = {
            "keyword": "#c792ea" if dark else "#7732a8",
            "function": "#82aaff" if dark else "#174ea6",
            "number": "#f0aa73" if dark else "#934000",
            "comment": "#a0b595" if dark else "#4c6b3b",
            "string": "#a3d786" if dark else "#256436",
        }
        token_styles = {
            tokenize.NUMBER: "number", tokenize.COMMENT: "comment", tokenize.STRING: "string",
        }
        try:
            for token in tokenize.generate_tokens(StringIO(text).readline):
                style = token_styles.get(token.type)
                if token.type == tokenize.NAME:
                    if keyword.iskeyword(token.string):
                        style = "keyword"
                    elif token.string in FUNCTIONS or token.string == "scaling":
                        style = "function"
                    elif token.string in CONSTANTS:
                        style = "number"
                if style is None:
                    continue
                start = len(text[:token.start[1]].encode("utf-16-le")) // 2
                length = len(token.string.encode("utf-16-le")) // 2
                formatting = QTextCharFormat()
                formatting.setForeground(QColor(colors[style]))
                self.setFormat(start, length, formatting)
        except (tokenize.TokenError, SyntaxError):
            # Incomplete lines are normal while editing.
            pass


class ScalingEditor(QPlainTextEdit):
    """Use four-space tab stops in the formula source."""

    def __init__(self, source, parent):
        super().__init__(source, parent)
        interface_font = parent.font()
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        if interface_font.pixelSize() > 0:
            font.setPixelSize(interface_font.pixelSize())
        else:
            font.setPointSizeF(interface_font.pointSizeF())
        self.setFont(font)
        self.setTabStopDistance(INDENT_WIDTH * self.fontMetrics().horizontalAdvance(" "))
        self.highlighter = ScalingHighlighter(self)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Tab and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            cursor = self.textCursor()
            column = cursor.selectionStart() - self.document().findBlock(cursor.selectionStart()).position()
            self.insertPlainText(" " * (INDENT_WIDTH - column % INDENT_WIDTH))
            return
        super().keyPressEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "highlighter"):
            self.highlighter.rehighlight()


class ScalingDialog(QDialog):
    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Custom formula"))
        self.resize(540, 360)
        self.source = source

        layout = QVBoxLayout(self)
        help_label = QLabel(tr("Use x for the raw reading. Available functions: abs, sqrt, exp, log, log10, sin, cos, tan."))
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        self.editor = ScalingEditor(source or DEFAULT_SCALING, self)
        self.editor.setAccessibleName(tr("Custom formula"))
        layout.addWidget(self.editor)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)

        buttons = QDialogButtonBox()
        save = buttons.addButton(tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        reset = buttons.addButton(tr("Reset"), QDialogButtonBox.ButtonRole.ResetRole)
        remove = buttons.addButton(tr("Don't use"), QDialogButtonBox.ButtonRole.DestructiveRole)
        save.clicked.connect(self.save)
        reset.clicked.connect(self.reset)
        remove.clicked.connect(self.remove)
        layout.addWidget(buttons)
        self.editor.setFocus()

    def save(self):
        source = self.editor.toPlainText().strip()
        try:
            parse_scaling(source)
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.source = source
        self.accept()

    def reset(self):
        self.editor.setPlainText(DEFAULT_SCALING)
        self.error.hide()

    def remove(self):
        self.source = ""
        self.accept()
