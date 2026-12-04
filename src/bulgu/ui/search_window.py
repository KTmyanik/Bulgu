"""Arama penceresi: kutu, tür filtresi, sonuç listesi ve durum şeridi."""
from __future__ import annotations

import html
import os
import sqlite3

from PySide6.QtCore import QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QCompleter,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, winapi
from ..extract.base import REASON_LABELS
from ..extract.registry import TYPE_GROUPS
from ..index import repository as repo
from ..search import Hit
from .searcher import Searcher
from .icons import ACCENT, app_icon

FILTERS = [
    ("Tümü", None),
    ("PDF", "pdf"),
    ("Word", "word"),
    ("Excel", "excel"),
    ("Kod/SQL", "kod"),
    ("Metin", "metin"),
    ("Veri", "veri"),
]
_KIND_ICON = {
    "pdf": "📕", "docx": "📘", "xlsx": "📗", "xlsm": "📗", "csv": "📗", "tsv": "📗",
    "sql": "🗄", "json": "🧩", "xml": "🧩",
}
_MARK = "background:#ffe28a;color:#1b1b1b;font-weight:600"
PLACEHOLDER = 'Ara: sözcük, "tam ifade", -hariç, tür:pdf, klasör:Raporlar, ad:bütçe'
HELP = (
    "<b>Arama ipuçları</b><br>"
    "<code>kredi limit</code>: ikisini de içerenler · "
    "<code>\"risk değerlendirmesi\"</code>: tam ifade · "
    "<code>kredi -taslak</code>: taslak geçmeyenler<br>"
    "<code>tür:pdf</code>, <code>tür:excel,word</code> · <code>klasör:Raporlar</code> · "
    "<code>ad:bütçe</code>: yalnızca dosya adında<br>"
    "Büyük/küçük harf ve Türkçe karakter fark etmez: <code>isik</code> = <code>IŞIK</code>. "
    "Sözcük parçası da bulunur: <code>kredi</code> → kredinin.<br>"
    "<b>Enter</b> aç · <b>Ctrl+Enter</b> klasörde göster · <b>Ctrl+C</b> yolu kopyala · "
    "<b>Esc</b> gizle"
)


def _highlight(text: str, spans: list[tuple[int, int]]) -> str:
    out, pos = [], 0
    for s, e in spans:
        out.append(html.escape(text[pos:s]))
        out.append(f'<span style="{_MARK}">{html.escape(text[s:e])}</span>')
        pos = e
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".0 ", " ")
        n /= 1024
    return ""


class ResultWidget(QLabel):
    def __init__(self, hit: Hit) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setContentsMargins(8, 6, 8, 6)
        icon = _KIND_ICON.get(hit.ext, "📄")
        flag = ""
        if hit.reason:
            label = REASON_LABELS.get(hit.reason, hit.reason)
            mark = "☁ " if hit.reason == "cloud_only" else "⚠ "
            flag = f' <span style="color:#a15c00">{mark}{html.escape(label)}</span>'
        folder = html.escape(os.path.dirname(hit.path))
        meta = f"{hit.modified:%d.%m.%Y} · {_size(hit.size)}"
        lines = [
            f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td><span style="font-size:11pt">{icon} {_highlight(hit.name, hit.name_spans)}'
            f"</span>{flag}</td>"
            f'<td align="right" style="color:#6b7280">{meta}</td></tr></table>',
            f'<span style="color:#6b7280">{folder}</span>',
        ]
        for sn in hit.snippets:
            loc = f'<span style="color:{ACCENT}">[{sn.location}]</span> ' if sn.location else ""
            lines.append(f'<span style="color:#374151">{loc}{_highlight(sn.text, sn.spans)}</span>')
        self.setText("<br>".join(lines))


class SearchWindow(QWidget):
    settingsRequested = Signal()

    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__()
        self.conn = conn
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(820, 600)
        self._hits: list[Hit] = []
        self._seq = 0
        self._pending = False
        self._keep_row = 0
        self._after_results = None
        self._searcher = Searcher()
        self._searcher.done.connect(self._on_results)
        self._status_text = ""
        self._index_text = ""

        self.box = QLineEdit()
        self.box.setPlaceholderText(PLACEHOLDER)
        self.box.setClearButtonEnabled(True)
        self.box.setMinimumHeight(38)
        f = self.box.font()
        f.setPointSize(f.pointSize() + 3)
        self.box.setFont(f)
        self.box.textChanged.connect(self._schedule)
        # Enter / Ctrl+Enter eventFilter'da: returnPressed Ctrl'yi ayırt etmiyor.
        self.box.installEventFilter(self)
        self._history_model = QStringListModel()
        completer = QCompleter(self._history_model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.box.setCompleter(completer)

        filters = QHBoxLayout()
        filters.setSpacing(4)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        for i, (label, key) in enumerate(FILTERS):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setProperty("group", key)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self._filter_group.addButton(b, i)
            filters.addWidget(b)
        self._filter_group.idClicked.connect(lambda _i: self._run())
        filters.addStretch(1)
        help_btn = QPushButton("?")
        help_btn.setFixedWidth(28)
        help_btn.setToolTip("Arama ipuçları")
        help_btn.clicked.connect(self._toggle_help)
        settings_btn = QPushButton("Ayarlar")
        settings_btn.clicked.connect(self.settingsRequested)
        filters.addWidget(help_btn)
        filters.addWidget(settings_btn)

        self.help = QLabel(HELP)
        self.help.setWordWrap(True)
        self.help.setTextFormat(Qt.TextFormat.RichText)
        self.help.setStyleSheet("background:#f3f6f7;border-radius:6px;padding:8px;color:#374151")
        self.help.setVisible(False)

        self.list = QListWidget()
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setUniformItemSizes(False)
        self.list.setSpacing(1)
        self.list.itemDoubleClicked.connect(lambda _i: self._open_current())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.installEventFilter(self)
        self.list.setStyleSheet(
            "QListWidget{border:1px solid #d9dee3;border-radius:6px;}"
            "QListWidget::item{border-bottom:1px solid #eef0f2;}"
            f"QListWidget::item:selected{{background:#dff3f3;color:black;}}"
        )

        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color:#6b7280;padding:2px")
        self.status = QLabel()
        self.status.setStyleSheet("color:#6b7280;padding:2px")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addWidget(self.box)
        lay.addLayout(filters)
        lay.addWidget(self.help)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.message)
        lay.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._run)

        for seq, slot in (
            (QKeySequence("Escape"), self.hide),
            (QKeySequence("Ctrl+L"), self._focus_box),
            (QKeySequence("F1"), self._toggle_help),
        ):
            a = QAction(self)
            a.setShortcut(seq)
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.triggered.connect(slot)
            self.addAction(a)
        self._show_empty_hint()

    # ---- gösterim -----------------------------------------------------------------------
    def present(self) -> None:
        """Kısayolla açılış: imlecin bulunduğu ekranın ortası, kutu seçili."""
        if not self.isVisible():
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            geo = screen.availableGeometry()
            self.move(geo.center() - self.rect().center())
        self._history_model.setStringList(repo.history(self.conn))
        self.show()
        self.raise_()
        self.activateWindow()
        self._focus_box()
        if self.box.text():
            self._run()

    def _focus_box(self) -> None:
        self.box.setFocus()
        self.box.selectAll()

    def _toggle_help(self) -> None:
        self.help.setVisible(not self.help.isVisible())

    def set_index_status(self, text: str) -> None:
        self._index_text = text
        self.status.setText(text)

    def reset_connection(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.list.clear()
        self._hits = []

    def refresh_if_visible(self) -> None:
        if self.isVisible() and self.box.text().strip():
            self._run(keep_selection=True)

    # ---- arama --------------------------------------------------------------------------
    def _schedule(self) -> None:
        self._timer.start()

    def _current_exts(self) -> set[str] | None:
        b = self._filter_group.checkedButton()
        key = b.property("group") if b else None
        return set(TYPE_GROUPS[key]) if key else None

    def _show_empty_hint(self) -> None:
        self.message.setText("Yazmaya başlayın. İpuçları için ? ya da F1.")

    def _run(self, keep_selection: bool = False) -> None:
        """Aramayı arka plandaki arayıcıya gönderir; sonuç `_on_results` ile gelir."""
        self._timer.stop()
        text = self.box.text().strip()
        self._seq += 1
        self._keep_row = self.list.currentRow() if keep_selection else 0
        if not text:
            self.list.clear()
            self._hits = []
            self._pending = False
            self._show_empty_hint()
            return
        self._pending = True
        self._searcher.request(self._seq, text, self._current_exts())
        QTimer.singleShot(400, self._show_searching)

    def _show_searching(self) -> None:
        if self._pending:
            self.message.setText("Aranıyor…")

    def _on_results(self, seq: int, res) -> None:
        if seq != self._seq:
            return  # bu arada yeni bir şey yazıldı
        self._pending = False
        self.list.clear()
        self._hits = res.hits
        for h in res.hits:
            item = QListWidgetItem()
            w = ResultWidget(h)
            item.setSizeHint(QSize(0, w.sizeHint().height() + 4))
            self.list.addItem(item)
            self.list.setItemWidget(item, w)
        if res.hits:
            self.list.setCurrentRow(min(max(self._keep_row, 0), len(res.hits) - 1))
        notes = list(res.notes)
        if res.error:
            notes.insert(0, res.error)
        elif not res.hits:
            notes.insert(0, "Sonuç yok.")
        else:
            more = "+" if res.truncated else ""
            notes.insert(0, f"{len(res.hits)}{more} sonuç · {res.elapsed_ms:.0f} ms")
        self.message.setText(" · ".join(notes))
        action, self._after_results = self._after_results, None
        if action:
            action()

    def _when_ready(self, action) -> None:
        """Enter/Ctrl+Enter: yazılanın sonucu gelmediyse gelince uygula."""
        if self._timer.isActive():
            self._run()
        if self._pending:
            self._after_results = action
        else:
            action()

    def close_searcher(self) -> None:
        self._searcher.close()

    # ---- eylemler -----------------------------------------------------------------------
    def _current_hit(self) -> Hit | None:
        i = self.list.currentRow()
        return self._hits[i] if 0 <= i < len(self._hits) else None

    def _remember(self) -> None:
        repo.add_history(self.conn, self.box.text())

    def _open_current(self) -> None:
        h = self._current_hit()
        if h is None:
            return
        self._remember()
        try:
            os.startfile(h.path)  # noqa: S606 (kullanıcının kendi dosyası)
        except OSError as exc:
            self.message.setText(f"Açılamadı: {exc}")

    def _show_in_folder(self) -> None:
        h = self._current_hit()
        if h is None:
            return
        self._remember()
        winapi.show_in_explorer(h.path)

    def _copy_path(self) -> None:
        h = self._current_hit()
        if h is not None:
            QGuiApplication.clipboard().setText(h.path)
            self.message.setText(f"Yol kopyalandı: {h.path}")

    def _context_menu(self, pos) -> None:
        if self._current_hit() is None:
            return
        menu = QMenu(self)
        menu.addAction("Aç", self._open_current)
        menu.addAction("Klasörde göster", self._show_in_folder)
        menu.addAction("Yolu kopyala", self._copy_path)
        menu.exec(self.list.mapToGlobal(pos))

    def eventFilter(self, obj, event):  # noqa: N802
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.KeyPress:
            key, mods = event.key(), event.modifiers()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and obj in (self.box, self.list):
                popup = self.box.completer().popup() if self.box.completer() else None
                if obj is self.box and popup is not None and popup.isVisible():
                    return False  # geçmiş önerisi seçiliyor
                ctrl = mods & Qt.KeyboardModifier.ControlModifier
                self._when_ready(self._show_in_folder if ctrl else self._open_current)
                return True
            if obj is self.box and key in (Qt.Key.Key_Down, Qt.Key.Key_Up,
                                           Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                popup = self.box.completer().popup() if self.box.completer() else None
                if popup is None or not popup.isVisible():
                    step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1,
                            Qt.Key.Key_PageDown: 5, Qt.Key.Key_PageUp: -5}[key]
                    n = self.list.count()
                    if n:
                        self.list.setCurrentRow(max(0, min(n - 1, self.list.currentRow() + step)))
                    return True
            if key == Qt.Key.Key_C and mods & Qt.KeyboardModifier.ControlModifier:
                if obj is self.list or (obj is self.box and not self.box.hasSelectedText()):
                    self._copy_path()
                    return True
            if obj is self.list and event.text() and event.text().isprintable() and not (
                mods & Qt.KeyboardModifier.ControlModifier
            ):
                self.box.setFocus()
                self.box.setText(self.box.text() + event.text())
                return True
        return super().eventFilter(obj, event)
