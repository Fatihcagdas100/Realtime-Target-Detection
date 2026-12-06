from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot


class WorkerLifecycle(QObject):
    """Kalici worker'larin ortak, test edilebilir yasam dongusu sozlesmesi."""

    started = pyqtSignal()
    stopped = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False

    @property
    def active(self):
        return self._active

    @pyqtSlot()
    def start(self):
        if self._active:
            return
        self._active = True
        self.started.emit()

    @pyqtSlot()
    def stop(self):
        if not self._active:
            self.stopped.emit()
            return
        self._active = False
        self.stopped.emit()
