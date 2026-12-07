# DATAC interface font size

<p align="center">English | <a href="interface-font.md">Français</a></p>

**Settings → Font size** sets the interface font size from 12 to 22 logical pixels. The default is 15 px. The plot, axes, ticks, tooltip, and legend use a separate font size.

- In `src/preferences.py`, the `interface/font_size` key stores the selected value. In `src/mainwindow.py`, `MainWindow._apply_interface_font` applies it at startup and when settings are applied.
- In `src/tabs/sensorstab.py`, the table rows and columns are resized using the new font metrics.
- In `src/tabs/datatab.py`, the Play, Pause, and Stop buttons and their icons scale with the font. At 15 px, the buttons measure 42 × 36 px and their icons measure 18 px.
- In `src/tabs/graphtab.py`, fixed-width columns retain their base width and expand when a translated heading requires more space. The widths are recalculated when the language changes.
- In `src/mainwindow.py`, the menu bar uses the application font and, on Windows, the Qt Fusion style. To restore native menu bar rendering, remove the block starting at `if sys.platform == "win32"` and the call to `menu_bar.setFont(QApplication.font())` in `MainWindow.__init__`, along with the `sys` and `QStyleFactory` imports from that file.
- In `MainWindow.show_about`, a 16 px left margin indents the contributor names.

To restore the interface size used before the slider was introduced, select 15 px and click **Apply**.
