"""Uygulama ikonu kodla çizilir: belge üzerinde büyüteç. Ayrı görsel dosyası gerekmez."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

ACCENT = "#0f8b8d"


def _draw(size: int, paused: bool, busy: bool) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    main = QColor("#8a8f98") if paused else QColor(ACCENT)
    # belge
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(main)
    p.drawRoundedRect(QRectF(8, 4, 38, 50), 6, 6)
    p.setBrush(QColor("#ffffff"))
    for y in (14, 22, 30):
        p.drawRoundedRect(QRectF(14, y, 26 if y != 30 else 16, 4), 2, 2)
    # büyüteç
    p.setBrush(QColor("#ffffff"))
    p.setPen(QPen(QColor("#163b4d") if not paused else QColor("#4b4f56"), 6))
    p.drawEllipse(QPointF(38, 38), 12, 12)
    pen = QPen(QColor("#163b4d") if not paused else QColor("#4b4f56"), 8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(47, 47), QPointF(57, 57))
    if busy and not paused:  # indeksleme sürüyor: küçük turuncu nokta
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f59e0b"))
        p.drawEllipse(QPointF(54, 10), 8, 8)
    p.end()
    return pix


def app_icon(paused: bool = False, busy: bool = False) -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 256):
        icon.addPixmap(_draw(s, paused, busy))
    return icon
