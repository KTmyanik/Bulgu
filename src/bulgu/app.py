"""Uygulama denetleyicisi: tepsi, kısayol, arama penceresi, arka plan hizmeti ve izleme."""
from __future__ import annotations

import logging
import logging.handlers
import sys

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from . import APP_NAME, __version__, autostart, config, paths, winapi
from .hotkey import GlobalHotkey, HotkeyError
from .index import db
from .index import repository as repo
from .indexer import Progress, Summary
from .service import IndexService, first_run_setup, open_reader
from .ui.icons import app_icon
from .ui.search_window import SearchWindow
from .ui.settings_dialog import SettingsDialog
from .ui.tray import Tray
from .watcher import Watcher

log = logging.getLogger(__name__)

_PHASES = {"tarama": "Taranıyor", "indeksleme": "İndeksleniyor", "temizlik": "Temizleniyor"}


def setup_logging() -> None:
    handler = logging.handlers.RotatingFileHandler(
        paths.log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("watchdog").setLevel(logging.WARNING)


class Controller(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.conn = open_reader()
        first = first_run_setup(self.conn)
        self.settings = config.load(self.conn)
        if first and self.settings.autostart:
            try:
                autostart.set_enabled(True)
            except OSError:
                pass

        self.service = IndexService()
        self.service.progress.connect(self._on_progress)
        self.service.finished.connect(self._on_finished)
        self.service.cleared.connect(self._on_cleared)

        self.window = SearchWindow(self.conn)
        self.window.settingsRequested.connect(self.open_settings)

        self.tray = Tray()
        self.tray.openRequested.connect(self.window.present)
        self.tray.scanRequested.connect(lambda: self.service.full_scan(force_network=True))
        self.tray.pauseToggled.connect(self._set_paused)
        self.tray.settingsRequested.connect(self.open_settings)
        self.tray.quitRequested.connect(self.quit)
        self.tray.show()

        self.hotkey = GlobalHotkey()
        self.hotkey.activated.connect(self._toggle_window)
        self._register_hotkey()

        self.watcher = Watcher()
        self._start_watcher()
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(1000)
        self._watch_timer.timeout.connect(self._flush_watcher)
        self._watch_timer.start()

        self._progress_text = ""
        self._stats, self._stats_at = None, 0.0
        self._refresh_status()
        self.service.start()
        self.service.full_scan()  # açılışta uzlaştırma taraması (değişmeyen dosyalar hızlı geçer)

        if first:
            roots = ", ".join(r.path for r in repo.list_roots(self.conn)) or "-"
            self.tray.showMessage(
                APP_NAME,
                f"İndeksleme başladı: {roots}. Aramak için {self.settings.hotkey}. Klasörleri "
                "Ayarlar'dan değiştirebilirsiniz.",
                QSystemTrayIcon.MessageIcon.Information,
                8000,
            )

    # ---- kısayol ve pencere -------------------------------------------------------------
    def _register_hotkey(self) -> None:
        try:
            self.hotkey.register(self.settings.hotkey)
            self.tray.set_hotkey(self.settings.hotkey)
        except HotkeyError as exc:
            self.tray.set_hotkey("")
            self.tray.showMessage(APP_NAME, f"{exc} Ayarlar'dan başka bir kısayol seçin.",
                                  QSystemTrayIcon.MessageIcon.Warning, 8000)

    def _toggle_window(self) -> None:
        if self.window.isVisible() and self.window.isActiveWindow():
            self.window.hide()
        else:
            self.window.present()

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.conn, self.window if self.window.isVisible() else None)
        dlg.setWindowIcon(app_icon())
        dlg.scanRequested.connect(lambda: self.service.full_scan(force_network=True))
        dlg.rebuildRequested.connect(self.service.rebuild)
        dlg.wipeRequested.connect(self._wipe)
        if dlg.exec():
            old_hotkey = self.settings.hotkey
            self.settings = config.load(self.conn)
            if self.settings.hotkey != old_hotkey:
                self._register_hotkey()
            self.service.reload_settings()
            if dlg.roots_changed or dlg.excludes_changed:
                self._start_watcher()
                self.service.full_scan()
        self._refresh_status(force_stats=True)

    def _wipe(self) -> None:
        self.service.wipe()
        self._refresh_status()

    # ---- izleme -------------------------------------------------------------------------
    def _start_watcher(self) -> None:
        roots = [r.path for r in repo.list_roots(self.conn, enabled_only=True)]
        local = [r for r in roots if not winapi.is_network_path(r)]
        failed = self.watcher.start(local)
        if failed:
            log.info("izlenemeyen klasörler: %s", failed)

    def _flush_watcher(self) -> None:
        items = self.watcher.take_ready()
        if items:
            self.service.changes(items)

    # ---- durum --------------------------------------------------------------------------
    def _set_paused(self, paused: bool) -> None:
        self.service.set_paused(paused)
        if not paused:
            self.service.full_scan()
        self._refresh_status()

    def _on_progress(self, p: Progress) -> None:
        if p.phase == "duraklatildi":
            self._progress_text = f"Duraklatıldı: {p.message}"
        elif p.phase in _PHASES:
            count = f" {p.done:,}/{p.total:,}" if p.total else (f" {p.done:,}" if p.done else "")
            self._progress_text = f"{_PHASES[p.phase]}{count}".replace(",", ".")
        else:
            self._progress_text = ""
        self._refresh_status()

    def _on_finished(self, summary: Summary) -> None:
        self._progress_text = ""
        self._refresh_status(force_stats=True)
        if summary.indexed or summary.deleted or summary.moved:
            self.window.refresh_if_visible()

    def _on_cleared(self) -> None:
        self.window.reset_connection(self.conn)
        self._refresh_status(force_stats=True)

    def _refresh_status(self, force_stats: bool = False) -> None:
        # İstatistik sorgusu büyük indekste pahalı: ilerleme bildirimlerinde en fazla 5 sn'de bir.
        import time

        now = time.monotonic()
        if force_stats or self._stats is None or now - self._stats_at > 5:
            self._stats, self._stats_at = repo.stats(self.conn), now
        st = self._stats
        parts = [f"{st.total:,} dosya".replace(",", ".")]
        if st.failed:
            parts.append(f"{st.failed} okunamadı")
        paused = self.service.user_paused.is_set()
        if self._progress_text:
            parts.append(self._progress_text)
        elif paused:
            parts.append("Duraklatıldı")
        elif st.last_scan:
            parts.append(f"son tarama {st.last_scan[11:16]}")
        text = " · ".join(parts)
        self.window.set_index_status(text)
        busy = bool(self._progress_text) and not self._progress_text.startswith("Duraklat")
        self.tray.set_state(text, paused, busy)

    def quit(self) -> None:
        self._watch_timer.stop()
        self.watcher.stop()
        self.hotkey.unregister()
        self.service.stop()
        self.window.close_searcher()
        self.tray.hide()
        self.conn.close()
        self.app.quit()


def run_gui() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    if not winapi.acquire_single_instance("Local\\Bulgu.SingleInstance"):
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} zaten çalışıyor (tepsi ikonuna bakın).")
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "Sistem tepsisi kullanılamıyor.")
        return 1
    try:
        db.check_fts_support()
    except db.FtsUnavailable as exc:
        QMessageBox.critical(None, APP_NAME, str(exc))
        return 1
    setup_logging()
    log.info("%s %s başladı", APP_NAME, __version__)
    controller = Controller(app)  # noqa: F841 (referans yaşamalı)
    return app.exec()
