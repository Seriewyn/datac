# Repository Guidelines

## Project Structure

DATAC is a Python desktop application for instrument discovery and data acquisition. Source files live in `src/`. The Qt entry point is `main.py`, and `mainwindow.py` assembles the views in `tabs/`. Shared Qt dialogs, icons and appearance live in `ui/`. Use `instruments/device_manager.py` for VISA discovery, `instruments/drivers.py` for instrument commands and `instruments/serial_probe.py` for serial probing and settings. The `acquisition/` package contains the scan worker, configuration and recording formats, and the standalone plot export template. `resources/` contains the application logo and icon assets.

## Local Development

Use Python 3.10 or newer in a virtual environment. Install the runtime dependencies with:

```sh
python -m pip install pyvisa pyserial pyvisa-py gpib-ctypes zeroconf psutil PySide6 pyqtgraph numpy pandas
```

From the repository root, run `cd src`, then `python main.py`. Launch from `src/` because the app uses relative paths for assets and acquisition files. On Linux, check serial-port permissions when detection fails. The root README describes the Ubuntu and Debian `dialout` setup.

## Coding Style

Use four-space indentation, `snake_case` for new Python helpers and variables, and `PascalCase` for classes. Preserve Qt override names such as `rowCount` and `showEvent`. Keep VISA communication in the driver and probe modules, and keep UI updates in Qt widgets and slots.

## Interface Conventions

### Sensors table

- Keep the Scan and Scale checkboxes centered, with their clickable area aligned to the indicator.
- Use the table's alternating row colors for Function and Range. Show the current value and a dropdown arrow at rest. Open the dropdown with one unmodified click and show the button appearance only while the popup is open. Restore the normal cell appearance after choosing a value or dismissing the popup.
- Preserve multi-cell selection with Shift and Ctrl. Use Tab and Shift+Tab for cell navigation. Tab with Ctrl, Alt, or Super must leave the current cell in place, including while editing.
- Delete resets selected editable cells to their defaults. Copy and paste use CSV with a configurable clipboard separator that defaults to a comma. Keep channel numbers read-only.

For configuration dialogs, remember the last directory chosen for opening or saving across launches. Fall back to the user's Documents folder if the saved directory is unavailable.

## Testing

The current tree has no standalone automated test suite or coverage target. From `src/`, run `python -m compileall -q .` to check syntax. Launch the app and exercise the affected tab for UI changes. For instrument changes, verify discovery and acquisition with the relevant hardware and record the model, VISA backend, and connection type. Acquisition overwrites the local `output` file, so use disposable data for smoke tests.

## Commits and Pull Requests

Git history uses short subjects such as `update` and `still testing`. Keep subjects short and name the behavior that changed. In pull requests, summarize the change, record the checks performed, and link the relevant issue if one exists. Include a screenshot for visible UI changes.
