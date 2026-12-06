"""Ayarlar: klasörler, hariç tutma kuralları, genel ayarlar ve indeks yönetimi."""
from __future__ import annotations

import os
import sqlite3
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import autostart, config, paths, winapi
from ..extract.base import REASON_LABELS
from ..hotkey import HotkeyError, parse_hotkey
from ..index import repository as repo


class SettingsDialog(QDialog):
    scanRequested = Signal()
    rebuildRequested = Signal()
    wipeRequested = Signal()

    def __init__(self, conn: sqlite3.Connection, parent=None) -> None:
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("Bulgu · Ayarlar")
        self.resize(640, 520)
        self.settings = config.load(conn)
        self.roots_changed = False
        self.excludes_changed = False

        tabs = QTabWidget()
        tabs.addTab(self._folders_tab(), "Klasörler")
        tabs.addTab(self._excludes_tab(), "Hariç tutma")
        tabs.addTab(self._general_tab(), "Genel")
        tabs.addTab(self._index_tab(), "İndeks")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Kaydet")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(buttons)

    # ---- klasörler ----------------------------------------------------------------------
    def _folders_tab(self) -> QWidget:
        w = QWidget()
        self.roots = QListWidget()
        for r in repo.list_roots(self.conn):
            self._add_root_item(r.path, r.enabled, r.id)
        add = QPushButton("Klasör ekle…")
        add.clicked.connect(self._pick_root)
        remove = QPushButton("Kaldır")
        remove.clicked.connect(self._remove_root)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        note = QLabel(
            "İşareti kaldırılan klasör indekste kalır ama taranmaz. Kaldırılan klasörün kayıtları "
            "indeksten silinir.<br>OneDrive klasörlerinde yalnızca bilgisayarda bulunan dosyaların "
            "içeriği okunur; bulutta duranlar indirilmez, adlarıyla aranır.<br>"
            "Ağ paylaşımları (\\\\sunucu\\…) izlenmez, günde bir kez taranır."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#6b7280")
        lay = QVBoxLayout(w)
        lay.addWidget(self.roots)
        lay.addLayout(row)
        lay.addWidget(note)
        return w

    def _add_root_item(self, path: str, enabled: bool, root_id: int | None) -> None:
        label = path + ("   (ağ)" if winapi.is_network_path(path) else "")
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, (path, root_id))
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
        self.roots.addItem(item)

    def _pick_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "İndekslenecek klasör")
        if not path:
            return
        path = os.path.normpath(path)
        existing = [self.roots.item(i).data(Qt.ItemDataRole.UserRole)[0].lower()
                    for i in range(self.roots.count())]
        if path.lower() not in existing:
            self._add_root_item(path, True, None)
            self.roots_changed = True

    def _remove_root(self) -> None:
        row = self.roots.currentRow()
        if row >= 0:
            self.roots.takeItem(row)
            self.roots_changed = True

    # ---- hariç tutma --------------------------------------------------------------------
    def _excludes_tab(self) -> QWidget:
        w = QWidget()
        self.excludes = QPlainTextEdit("\n".join(repo.list_excludes(self.conn)))
        note = QLabel(
            "Her satıra bir kural. Ayraç içermeyen kural dosya ya da klasör <b>adına</b> uyar "
            "(<code>node_modules</code>, <code>~$*</code>, <code>*.bak</code>); ayraç içeren kural "
            "<b>tam yola</b> uyar (<code>D:\\Arşiv\\Eski</code>, <code>*\\yedek\\*</code>). "
            "Büyük/küçük harf fark etmez. Hariç tutulan klasörlere girilmez; daha önce "
            "indekslenmiş içerikleri bir sonraki taramada silinir."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#6b7280")
        reset = QPushButton("Varsayılanları geri yükle")
        reset.clicked.connect(
            lambda: self.excludes.setPlainText("\n".join(config.DEFAULT_EXCLUDES))
        )
        lay = QVBoxLayout(w)
        lay.addWidget(self.excludes)
        lay.addWidget(note)
        lay.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
        return w

    # ---- genel --------------------------------------------------------------------------
    def _general_tab(self) -> QWidget:
        s = self.settings
        w = QWidget()
        form = QFormLayout(w)
        self.hotkey = QLineEdit(s.hotkey)
        self.hotkey.setPlaceholderText("Ctrl+Alt+Space")
        form.addRow("Arama kısayolu", self.hotkey)
        hk_note = QLabel("Türkçe klavyede Ctrl+Alt = AltGr: AltGr ile karakter yazan tuşları "
                         "(Q, Ğ, Ü…) kullanmayın.")
        hk_note.setWordWrap(True)
        hk_note.setStyleSheet("color:#6b7280")
        form.addRow("", hk_note)
        self.autostart = QCheckBox("Windows ile başlat")
        self.autostart.setChecked(autostart.is_enabled())
        form.addRow("", self.autostart)
        self.workers = QSpinBox()
        self.workers.setRange(1, max(1, os.cpu_count() or 2))
        self.workers.setValue(s.workers)
        form.addRow("İşçi süreç sayısı", self.workers)
        self.pause_battery = QCheckBox("Pil %30'un altındayken ya da pil tasarrufu açıkken duraklat")
        self.pause_battery.setChecked(s.pause_on_battery)
        form.addRow("", self.pause_battery)
        self.pause_full = QCheckBox("Tam ekran uygulama ya da sunum varken duraklat")
        self.pause_full.setChecked(s.pause_on_fullscreen)
        form.addRow("", self.pause_full)
        self.max_mb = QSpinBox()
        self.max_mb.setRange(1, 2000)
        self.max_mb.setSuffix(" MB")
        self.max_mb.setValue(s.max_file_mb)
        form.addRow("En büyük dosya", self.max_mb)
        self.min_free = QDoubleSpinBox()
        self.min_free.setRange(0, 500)
        self.min_free.setSuffix(" GB")
        self.min_free.setValue(s.min_free_gb)
        form.addRow("Diskte en az boş alan", self.min_free)
        self.net_hours = QSpinBox()
        self.net_hours.setRange(1, 24 * 30)
        self.net_hours.setSuffix(" saat")
        self.net_hours.setValue(s.network_scan_hours)
        form.addRow("Ağ paylaşımı tarama aralığı", self.net_hours)
        return w

    # ---- indeks -------------------------------------------------------------------------
    def _index_tab(self) -> QWidget:
        w = QWidget()
        st = repo.stats(self.conn)
        size = sum(f.stat().st_size for f in paths.db_files() if f.exists())
        types = ", ".join(f"{e} {n}" for e, n in st.by_ext[:12]) or "-"
        info = QLabel(
            f"<b>{st.total:,}</b> dosya · {st.indexed:,} indekslendi · {st.partial:,} kısmi · "
            f"{st.failed:,} okunamadı · {st.skipped:,} yalnızca adı · {st.pending:,} bekliyor"
            f"<br>Türler: {types}<br>Son tam tarama: {st.last_scan or '-'}"
            f"<br>İndeks boyutu: {size / 1024 / 1024:,.1f} MB<br>"
            f"Konum: {paths.app_dir()}".replace(",", ".")
        )
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        problems = QPushButton("Sorunlu dosyalar…")
        problems.clicked.connect(self._show_problems)
        scan = QPushButton("Şimdi tara")
        scan.clicked.connect(self.scanRequested)
        rebuild = QPushButton("İndeksi yeniden oluştur")
        rebuild.clicked.connect(self._confirm_rebuild)
        wipe = QPushButton("Tüm indeksi sil")
        wipe.setStyleSheet("color:#b42318")
        wipe.clicked.connect(self._confirm_wipe)
        hist = QPushButton("Arama geçmişini temizle")
        hist.clicked.connect(lambda: (repo.clear_history(self.conn),
                                      QMessageBox.information(self, "Bulgu", "Temizlendi.")))
        open_dir = QPushButton("Konumu aç")
        open_dir.clicked.connect(lambda: os.startfile(paths.app_dir()))
        privacy = QLabel(
            "İndeks belgelerinizin <b>düz metnini</b> içerir ve yalnızca bu bilgisayarda durur "
            "(Windows Search'ün indeksi de böyledir). Bulgu internete hiçbir şey göndermez. "
            "Kurum bilgisayarında kullanmadan önce bilgi güvenliği kurallarınıza uygunluğunu "
            "kontrol edin."
        )
        privacy.setWordWrap(True)
        privacy.setStyleSheet("color:#6b7280")
        lay = QVBoxLayout(w)
        lay.addWidget(info)
        for row in ((problems, scan, open_dir), (rebuild, hist, wipe)):
            h = QHBoxLayout()
            for b in row:
                h.addWidget(b)
            h.addStretch(1)
            lay.addLayout(h)
        lay.addStretch(1)
        lay.addWidget(privacy)
        return w

    def _show_problems(self) -> None:
        ProblemsDialog(repo.problem_files(self.conn), self).exec()

    def _confirm_rebuild(self) -> None:
        if QMessageBox.question(
            self, "Bulgu",
            "İndeks silinip bütün klasörler baştan taranacak. Bu, dosya sayısına göre saatler "
            "sürebilir. Devam edilsin mi?",
        ) == QMessageBox.StandardButton.Yes:
            self.rebuildRequested.emit()

    def _confirm_wipe(self) -> None:
        if QMessageBox.warning(
            self, "Bulgu",
            "Belgelerden çıkarılan bütün metin, dosya kayıtları ve arama geçmişi kalıcı olarak "
            "silinecek; geri alınamaz. Klasör listesi ve ayarlar korunur.\n\n"
            "Silindikten sonra indeksleme duraklatılır; yeniden başlatmak için tepsi menüsünden "
            "'Sürdür'ü seçin. Silinsin mi?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self.wipeRequested.emit()

    # ---- kaydet -------------------------------------------------------------------------
    def _save(self) -> None:
        hk = self.hotkey.text().strip() or config.DEFAULT_HOTKEY
        try:
            parse_hotkey(hk)
        except HotkeyError as exc:
            QMessageBox.warning(self, "Bulgu", str(exc))
            return
        # klasörler
        wanted = {}
        for i in range(self.roots.count()):
            item = self.roots.item(i)
            path, rid = item.data(Qt.ItemDataRole.UserRole)
            wanted[path.lower()] = (path, item.checkState() == Qt.CheckState.Checked)
        current = {r.path.lower(): r for r in repo.list_roots(self.conn)}
        for key, r in current.items():
            if key not in wanted:
                repo.remove_root(self.conn, r.id)
                self.roots_changed = True
            elif wanted[key][1] != r.enabled:
                repo.set_root_enabled(self.conn, r.id, wanted[key][1])
                self.roots_changed = True
        for key, (path, enabled) in wanted.items():
            if key not in current:
                rid = repo.add_root(self.conn, path)
                if not enabled:
                    repo.set_root_enabled(self.conn, rid, False)
                self.roots_changed = True
        # hariç tutma
        new_ex = [l.strip() for l in self.excludes.toPlainText().splitlines() if l.strip()]
        if sorted(x.lower() for x in new_ex) != sorted(
            x.lower() for x in repo.list_excludes(self.conn)
        ):
            repo.set_excludes(self.conn, new_ex)
            self.excludes_changed = True
        # genel
        self.settings = replace(
            config.load(self.conn),
            hotkey=hk,
            workers=self.workers.value(),
            pause_on_battery=self.pause_battery.isChecked(),
            pause_on_fullscreen=self.pause_full.isChecked(),
            max_file_mb=self.max_mb.value(),
            min_free_gb=self.min_free.value(),
            network_scan_hours=self.net_hours.value(),
            autostart=self.autostart.isChecked(),
        )
        config.save(self.conn, self.settings)
        try:
            autostart.set_enabled(self.autostart.isChecked())
        except OSError as exc:
            QMessageBox.warning(self, "Bulgu", f"Başlangıç ayarı yazılamadı: {exc}")
        self.accept()


class ProblemsDialog(QDialog):
    def __init__(self, rows: list[tuple[str, str, str]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Sorunlu dosyalar ({len(rows)})")
        self.resize(820, 480)
        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["Neden", "Dosya"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        for i, (path, status, reason) in enumerate(rows):
            table.setItem(i, 0, QTableWidgetItem(REASON_LABELS.get(reason, reason or status)))
            table.setItem(i, 1, QTableWidgetItem(path))
        table.cellDoubleClicked.connect(
            lambda r, _c: winapi.show_in_explorer(table.item(r, 1).text())
        )
        note = QLabel("Çift tıklayınca dosya klasöründe gösterilir. Bu dosyaların adları yine de "
                      "aranabilir.")
        note.setStyleSheet("color:#6b7280")
        lay = QVBoxLayout(self)
        lay.addWidget(table)
        lay.addWidget(note)
