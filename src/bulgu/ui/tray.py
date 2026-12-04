from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME
from .icons import app_icon


class Tray(QSystemTrayIcon):
    openRequested = Signal()
    scanRequested = Signal()
    pauseToggled = Signal(bool)
    settingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self) -> None:
        super().__init__(app_icon())
        self._paused = False
        menu = QMenu()
        self._open = menu.addAction("Ara")
        self._open.triggered.connect(self.openRequested)
        self._status = menu.addAction("")
        self._status.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Şimdi tara").triggered.connect(self.scanRequested)
        self._pause = menu.addAction("Duraklat")
        self._pause.triggered.connect(lambda: self.pauseToggled.emit(not self._paused))
        menu.addAction("Ayarlar…").triggered.connect(self.settingsRequested)
        menu.addSeparator()
        menu.addAction("Çıkış").triggered.connect(self.quitRequested)
        self._menu = menu
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self.setToolTip(APP_NAME)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.openRequested.emit()

    def set_hotkey(self, hotkey: str) -> None:
        self._open.setText(f"Ara ({hotkey})" if hotkey else "Ara")

    def set_state(self, status: str, paused: bool, busy: bool) -> None:
        self._paused = paused
        self._pause.setText("Sürdür" if paused else "Duraklat")
        self._status.setText(status)
        self.setIcon(app_icon(paused, busy))
        self.setToolTip(f"{APP_NAME} · {status}"[:120])
