from math import atan2, cos, hypot, pi, sin, tau

from PySide6.QtCore import QPointF, QRectF, QRegularExpression, QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor, QConicalGradient, QIcon, QPainter, QPen, QPixmap, QRadialGradient,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from localization import tr


def color_swatch(color):
    """Draw a small solid-color icon for a curve or palette entry."""
    square = QPixmap(14, 14)
    square.fill(color)
    return QIcon(square)


def palette_order(entry):
    """Sort neutral colors first, then group other shades by hue and brightness."""
    color = entry[1]
    hue = color.hsvHueF()
    components = (color.red(), color.green(), color.blue())
    neutral = max(components) - min(components) <= 32
    # Keep reds on both sides of 0° together at the start of the hue sequence.
    return (-1 if neutral else (hue + 1 / 12) % 1, -color.valueF())


class ColorWheel(QWidget):
    """Draw and select the hue and saturation of a color."""
    changed = Signal(float, float)
    radius = 62

    def __init__(self):
        """Set the wheel geometry and initialize its color components."""
        super().__init__()
        self.setFixedSize(134, 134)
        self.setToolTip(tr("Choose hue and saturation"))
        self.hue = 0.0
        self.saturation = 0.0
        self.value = 1.0

    def paintEvent(self, event):
        """Paint the color wheel, brightness overlay and selection marker."""
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = self.radius
        bounds = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
        hue = QConicalGradient(center, 0)
        for step in range(7):
            hue.setColorAt(step / 6, QColor.fromHsvF((step % 6) / 6, 1, 1))

        saturation = QRadialGradient(center, radius)
        saturation.setColorAt(0, QColor("white"))
        saturation.setColorAt(1, QColor(255, 255, 255, 0))
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            for brush in (hue, saturation, QColor(0, 0, 0, round(255 * (1 - self.value)))):
                painter.setBrush(brush)
                painter.drawEllipse(bounds)
            angle = self.hue * tau
            distance = radius * self.saturation
            marker = center + QPointF(distance * cos(angle), -distance * sin(angle))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("black"), 3))
            painter.drawEllipse(marker, 4, 4)
            painter.setPen(QPen(QColor("white"), 1))
            painter.drawEllipse(marker, 4, 4)

    def mousePressEvent(self, event):
        """Select a color when the left button is pressed on the wheel."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._select(event.position())

    def mouseMoveEvent(self, event):
        """Update the selected color while the left button is held."""
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._select(event.position())

    def _select(self, position):
        """Convert a pointer position into hue and saturation."""
        x = position.x() - self.width() / 2
        y = self.height() / 2 - position.y()
        self.changed.emit((atan2(y, x) / (2 * pi)) % 1, min(1.0, hypot(x, y) / self.radius))


class CurveColorMenu(QMenu):
    """Choose a curve color from presets, recent colors or editable values."""
    selected = Signal(QColor)

    def __init__(self, presets, parent=None):
        """Build the palette grid, color wheel and numerical editors."""
        super().__init__(parent)
        self.color = QColor()
        self.hue = 0.0
        self.saturation = 0.0
        self.swatches = []
        self.recent_colors = []

        panel = QWidget()
        layout = QHBoxLayout(panel)
        palettes = QVBoxLayout()
        layout.addLayout(palettes)

        preset_grid = QGridLayout()
        palettes.addLayout(preset_grid)
        colors = [(name, QColor(code)) for name, code in presets]
        colors.sort(key=palette_order)
        rows = (len(colors) + 5) // 6
        for index, (name, color) in enumerate(colors):
            column, row = divmod(index, rows)
            self._add_swatch(preset_grid, row, column, color, tr(name))

        self.recent_label = QLabel(tr("Recent colors"))
        palettes.addWidget(self.recent_label)
        self.recent_grid = QGridLayout()
        palettes.addLayout(self.recent_grid)
        palettes.addStretch()

        custom = QVBoxLayout()
        layout.addLayout(custom)
        self.wheel = ColorWheel()
        self.wheel.changed.connect(self._select_hue)
        custom.addWidget(self.wheel, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setRange(0, 255)
        self.brightness.setAccessibleName(tr("Brightness"))
        self.brightness.setToolTip(tr("Brightness"))
        self.brightness.valueChanged.connect(self._change_brightness)
        custom.addWidget(self.brightness)

        fields = QFormLayout()
        custom.addLayout(fields)
        self.rgb = [QSpinBox() for _ in range(3)]
        for label, field in zip(("R", "G", "B"), self.rgb):
            field.setRange(0, 255)
            field.valueChanged.connect(self._edit_rgb)
            fields.addRow(label, field)
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setValidator(QRegularExpressionValidator(QRegularExpression("#?[0-9a-fA-F]{6}"), self.hex))
        self.hex.textEdited.connect(self._edit_hex)
        fields.addRow("Hex", self.hex)
        self.apply_button = QPushButton(tr("Apply"))
        self.apply_button.clicked.connect(self._apply)
        custom.addWidget(self.apply_button)

        action = QWidgetAction(self)
        action.setDefaultWidget(panel)
        self.addAction(action)

    def prepare(self, current, recent):
        """Restore the current color and refresh the swatches for recent choices."""
        if recent != self.recent_colors:
            for index in reversed(range(self.recent_grid.count())):
                button = self.recent_grid.takeAt(index).widget()
                self.swatches = [(swatch, color) for swatch, color in self.swatches if swatch is not button]
                button.deleteLater()
            for index, code in enumerate(recent):
                color = QColor(code)
                rgb = f"R = {color.red()}, G = {color.green()}, B = {color.blue()}"
                self._add_swatch(self.recent_grid, 0, index, color, f"{rgb} · {color.name().upper()}")
            self.recent_colors = list(recent)
        self.recent_label.setVisible(bool(recent))
        self.hue = 0.0
        self.saturation = 0.0
        self._set_color(current)

    def _add_swatch(self, grid, row, column, color, label):
        """Add a palette button with its color, tooltip and activation handler."""
        button = QToolButton()
        button.setIcon(color_swatch(color))
        button.setFixedSize(29, 29)
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.clicked.connect(lambda: self._commit(color))
        grid.addWidget(button, row, column)
        self.swatches.append((button, color))

    def _set_color(self, color, *, source=None):
        """Synchronize the swatches, wheel and numerical editors after a color change."""
        self.color = color
        hue, saturation, value, _ = color.getHsvF()
        if source != "wheel" and value > 0:
            self.hue = hue if hue >= 0 else self.hue
            self.saturation = saturation
        self.wheel.hue = self.hue
        self.wheel.saturation = self.saturation
        self.wheel.value = value
        self.wheel.update()
        for field, component in zip(self.rgb, (color.red(), color.green(), color.blue())):
            with QSignalBlocker(field):
                field.setValue(component)
        with QSignalBlocker(self.brightness):
            self.brightness.setValue(round(value * 255))
        if source != "hex":
            self.hex.setText(color.name().upper())
        self.apply_button.setEnabled(True)
        self.apply_button.setIcon(color_swatch(color))
        for button, sample in self.swatches:
            if sample.name() == color.name():
                button.setStyleSheet("QToolButton { border: 2px solid palette(highlight); border-radius: 3px; }")
            else:
                button.setStyleSheet("")

    def _select_hue(self, hue, saturation):
        """Update hue and saturation using the current brightness."""
        self.hue = hue
        self.saturation = saturation
        brightness = self.brightness.value()
        self._set_color(QColor.fromHsvF(hue, saturation, brightness / 255), source="wheel")

    def _change_brightness(self, value):
        """Update brightness while keeping the selected hue and saturation."""
        self._set_color(QColor.fromHsvF(self.hue, self.saturation, value / 255), source="wheel")

    def _edit_rgb(self):
        """Update the color from the three RGB fields."""
        self._set_color(QColor(*(field.value() for field in self.rgb)))

    def _edit_hex(self, text):
        """Apply valid hexadecimal input and disable Apply for incomplete values."""
        if self.hex.hasAcceptableInput():
            self._set_color(QColor("#" + text.removeprefix("#")), source="hex")
        else:
            self.apply_button.setEnabled(False)

    def _apply(self):
        """Commit the edited color if it is valid."""
        if self.apply_button.isEnabled():
            self._commit(self.color)

    def _commit(self, color):
        """Emit the chosen color and close the popup."""
        self.selected.emit(color)
        self.close()
