"""Numeric editor shared by acquisition and graph timing controls."""

from PySide6.QtWidgets import QDoubleSpinBox

from preferences import display_decimal


class TimingSpinBox(QDoubleSpinBox):
    """Accept the keypad decimal point while displaying the interface locale."""

    def validate(self, text, position):
        return super().validate(display_decimal(text, self.locale().decimalPoint()), position)

    def valueFromText(self, text):
        return super().valueFromText(display_decimal(text, self.locale().decimalPoint()))
