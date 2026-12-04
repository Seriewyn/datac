"""Move application tabs between the main window and floating windows."""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QTabBar, QTabWidget

from localization import tr


class DetachableTabBar(QTabBar):
    """Report a tab dragged beyond the bounds of its tab bar."""

    dragged_out = Signal(int, QPoint)

    def __init__(self):
        super().__init__()
        self.drag_start = None

    def mousePressEvent(self, event):
        self.drag_start = None
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            index = self.tabAt(position)
            if index >= 0:
                self.drag_start = index, position
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        start = self.drag_start
        self.drag_start = None
        super().mouseReleaseEvent(event)
        position = event.position().toPoint()
        if (start is not None and event.button() == Qt.MouseButton.LeftButton
                and not self.rect().contains(position)
                and (position - start[1]).manhattanLength() >= QApplication.startDragDistance()):
            self.dragged_out.emit(start[0], event.globalPosition().toPoint())


class FloatingTab(QMainWindow):
    """Host a single tab and return it to the main window on close."""

    reattach_requested = Signal()

    def closeEvent(self, event):
        self.reattach_requested.emit()
        super().closeEvent(event)


class DetachableTabs(QTabWidget):
    """Keep live tab widgets and their original order across window changes."""

    def __init__(self):
        super().__init__()
        self.setTabBar(DetachableTabBar())
        self.tabBar().dragged_out.connect(self._detach_at)
        self.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabBar().customContextMenuRequested.connect(self._show_detach_menu)
        self.labels = {}
        self.floating = {}

    def add_page(self, page, label):
        self.labels[page] = label
        self.addTab(page, tr(label))

    def retranslate(self):
        for page, label in self.labels.items():
            title = tr(label)
            floating = self.floating.get(page)
            if floating is None:
                self.setTabText(self.indexOf(page), title)
            else:
                floating.setWindowTitle(title)

    def set_page_enabled(self, page, enabled):
        if page in self.floating:
            page.setEnabled(enabled)
        else:
            self.setTabEnabled(self.indexOf(page), enabled)

    def _show_detach_menu(self, position):
        index = self.tabBar().tabAt(position)
        if index < 0:
            return
        menu = QMenu(self)
        action = menu.addAction(tr("Detach tab"))
        global_position = self.tabBar().mapToGlobal(position)
        if menu.exec(global_position) == action:
            self._detach_at(index, global_position)
        menu.deleteLater()

    def _detach_at(self, index, position):
        page = self.widget(index)
        if page is None:
            return
        title = self.tabText(index)
        enabled = self.isTabEnabled(index)
        size = self.size()
        self.removeTab(index)
        floating = FloatingTab(self)
        self.floating[page] = floating
        floating.setWindowTitle(title)
        floating.setCentralWidget(page)
        page.setEnabled(enabled)
        page.show()
        floating.reattach_requested.connect(lambda: self._attach(page))
        screen = QApplication.screenAt(position) or self.screen()
        area = screen.availableGeometry()
        floating.resize(size.boundedTo(area.size()))
        origin = position - QPoint(24, 16)
        floating.move(
            max(area.left(), min(origin.x(), area.right() - floating.width() + 1)),
            max(area.top(), min(origin.y(), area.bottom() - floating.height() + 1)),
        )
        floating.show()

    def _attach(self, page):
        floating = self.floating.pop(page)
        enabled = page.isEnabled()
        floating.takeCentralWidget()
        index = 0
        for other in self.labels:
            if other is page:
                break
            if other not in self.floating:
                index += 1
        self.insertTab(index, page, tr(self.labels[page]))
        self.setTabEnabled(index, enabled)
        if enabled:
            self.setCurrentIndex(index)
        floating.deleteLater()

    def attach_all(self):
        for floating in list(self.floating.values()):
            floating.close()
