from pathlib import Path

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QToolButton

from ui.appearance import action_icon
from ui.file_icons import ThemedFileIcons, file_dialog_icon
from localization import tr
from ui.messages import MessageBox


NAVIGATION_ICONS = {
    "backButton": "back",
    "forwardButton": "forward",
    "toParentButton": "up",
    "newFolderButton": "new-folder",
    "listModeButton": "list",
    "detailModeButton": "details",
}


class ThemedFileDialog(QFileDialog):
    """Apply DATAC icons and overwrite confirmation to the Qt file chooser."""
    def __init__(self, parent, title, directory, filters, *, accept_mode, file_mode, options,
                 suggested_name, confirm_overwrite=True):
        """Configure filters, selection mode, initial directory and appearance."""
        super().__init__(parent)
        self.setOption(QFileDialog.Option.DontUseNativeDialog)
        self.setOptions(self.options() | options)
        self._file_icons = ThemedFileIcons(self.palette())
        self.setIconProvider(self._file_icons)
        self.setWindowTitle(title)
        self.setAcceptMode(accept_mode)
        self._confirm_overwrite = accept_mode == QFileDialog.AcceptMode.AcceptSave and confirm_overwrite
        if accept_mode == QFileDialog.AcceptMode.AcceptSave:
            self.setOption(QFileDialog.Option.DontConfirmOverwrite)
        self.setFileMode(file_mode)
        if filters:
            self.setNameFilter(filters)
        self.setDirectory(str(directory))
        if suggested_name:
            self.selectFile(suggested_name)
        self._update_icons()

    def accept(self):
        """Confirm file replacement when enabled before closing the chooser."""
        if self._confirm_overwrite:
            files = self.selectedFiles()
            if files:
                path = Path(files[0])
                if not path.is_dir() and not confirm_file_replacement(self, path):
                    return
        super().accept()

    def changeEvent(self, event):
        """Refresh themed icons when Qt changes the dialog palette."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_file_icons"):
            self._update_icons()

    def _update_icons(self):
        """Recolor navigation, file and confirmation icons to match the palette."""
        palette = self.palette()
        self._file_icons.update_palette(palette)
        self.setIconProvider(self._file_icons)
        self.setSidebarUrls(self.sidebarUrls())
        for name, glyph in NAVIGATION_ICONS.items():
            button = self.findChild(QToolButton, name)
            if button is not None:
                button.setIcon(file_dialog_icon(palette, glyph))
        box = self.findChild(QDialogButtonBox)
        if box is None:
            return
        icons = {
            QDialogButtonBox.ButtonRole.AcceptRole: action_icon(palette, "check"),
            QDialogButtonBox.ButtonRole.RejectRole: action_icon(palette, "cross"),
        }
        for button in box.buttons():
            icon = icons.get(box.buttonRole(button))
            if icon is not None:
                button.setIcon(icon)


def confirm_file_replacement(parent, path, *, title="Replace existing file?"):
    """Confirm the replacement of an existing path or accept a new path immediately."""
    if not path.exists() and not path.is_symlink():
        return True
    return confirm_yes_no(
        parent, tr(title), tr("The file already exists:\n{path}\n\nReplace it?", path=path),
        MessageBox.Icon.Warning,
    )


def confirm_yes_no(parent, title, message, icon=MessageBox.Icon.Question):
    """Ask a themed yes-or-no question with No selected by default."""
    yes = MessageBox.StandardButton.Yes
    no = MessageBox.StandardButton.No
    dialog = MessageBox(
        icon, title, message, yes | no, parent,
    )
    dialog.setDefaultButton(no)
    return dialog.exec() == yes


def choose_file(parent, title, initial_directory, filters="", *, save=False, directory=False,
                confirm_overwrite=True, suggested_name="", multiple=False):
    """Open a themed file or folder picker and return the chosen path and filter."""
    options = QFileDialog.Option(0)
    if directory:
        options |= QFileDialog.Option.ShowDirsOnly
    dialog = ThemedFileDialog(
        parent, title, initial_directory, filters,
        accept_mode=QFileDialog.AcceptMode.AcceptSave if save else QFileDialog.AcceptMode.AcceptOpen,
        file_mode=(QFileDialog.FileMode.Directory if directory else
                   QFileDialog.FileMode.AnyFile if save else
                   QFileDialog.FileMode.ExistingFiles if multiple else QFileDialog.FileMode.ExistingFile),
        options=options,
        suggested_name=suggested_name,
        confirm_overwrite=confirm_overwrite,
    )
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            files = dialog.selectedFiles()
            return (files if multiple else files[0]), dialog.selectedNameFilter()
        return "", ""
    finally:
        dialog.deleteLater()
