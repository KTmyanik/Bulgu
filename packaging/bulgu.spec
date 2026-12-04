# PyInstaller tarifi: konsolsuz Bulgu.exe ve yanındaki kitaplıklar (klasör çıktısı).
# Kullanım (depo kökünden):  .\.venv\Scripts\pyinstaller.exe packaging\bulgu.spec --noconfirm
#
# Neden tek dosya değil: tek dosyalık exe her açılışta kendini %TEMP%'e açar. Kurum
# bilgisayarlarında güvenlik yazılımları %TEMP%'ten çalıştırmayı sık engeller; ayrıca binlerce
# belge okuyan imzasız bir sürecin geçici klasörden doğması şüpheli görünür. Klasör çıktısı
# hızlı açılır ve kalıcı bir yerden çalışır.
# -*- mode: python ; coding: utf-8 -*-
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))

# Uygulama ikonu kodla çizilir; .exe için aynı çizimden .ico üretilir.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication  # noqa: E402

_qt = QGuiApplication.instance() or QGuiApplication([])
from bulgu.ui.icons import app_icon  # noqa: E402

ICON = ROOT / "build" / "bulgu.ico"
ICON.parent.mkdir(exist_ok=True)
if not app_icon().pixmap(256, 256).toImage().save(str(ICON), "ICO"):
    raise SystemExit("ikon üretilemedi")

# watchdog, işletim sistemine göre gözlemciyi çalışma anında seçer.
hiddenimports = collect_submodules("watchdog.observers")

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    hiddenimports=hiddenimports,
    excludes=["tkinter", "unittest", "pydoc", "pytest", "PIL", "numpy"],
    noarchive=False,
)

# Kullanılmayan büyük Qt parçaları: yazılımsal OpenGL, çeviriler, ağ/QML/PDF modülleri.
_DROP = (
    "opengl32sw.dll",
    "qt6network",
    "qt6qml",
    "qt6quick",
    "qt6pdf",
    "qt6opengl",
    "qt6virtualkeyboard",
    "qt6svg",
)


def _keep(entry) -> bool:
    name = entry[0].replace("\\", "/").lower()
    if "/translations/" in name:
        return False
    return not any(os.path.basename(name).startswith(d) for d in _DROP)


a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Bulgu",
    icon=str(ICON),
    console=False,
    upx=False,  # sıkıştırılmış .exe'ler güvenlik yazılımlarında daha sık yanlış alarm verir
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="Bulgu",
    upx=False,
)
