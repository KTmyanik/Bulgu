"""Windows API yardımcıları (ctypes). Windows dışında zararsız varsayılanlar döner."""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
CLOUD_ONLY_MASK = (
    FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

DRIVE_REMOTE = 4
ERROR_ALREADY_EXISTS = 183
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000

if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    RegisterHotKey = _user32.RegisterHotKey
    RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    RegisterHotKey.restype = wintypes.BOOL
    UnregisterHotKey = _user32.UnregisterHotKey
    UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    UnregisterHotKey.restype = wintypes.BOOL

    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetDriveTypeW.restype = wintypes.UINT
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.SetPriorityClass.restype = wintypes.BOOL
    _kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _kernel32.GetProcessTimes.restype = wintypes.BOOL

    class _SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", wintypes.DWORD),
            ("BatteryFullLifeTime", wintypes.DWORD),
        ]

    _kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_SYSTEM_POWER_STATUS)]
    _kernel32.GetSystemPowerStatus.restype = wintypes.BOOL
    _shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    _shell32.SHQueryUserNotificationState.restype = ctypes.c_long

_mutexes: list = []  # süreç yaşadıkça açık kalmalı


def acquire_single_instance(name: str) -> bool:
    """Adlandırılmış mutex alır. Başka bir kopya çalışıyorsa False."""
    if not IS_WINDOWS:
        return True
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return False
    _mutexes.append(handle)
    return True


def is_network_path(path: str) -> bool:
    """UNC yolu ya da ağ sürücüsüne eşlenmiş harf."""
    if path.startswith("\\\\") and not path.startswith("\\\\?\\"):
        return True
    if not IS_WINDOWS:
        return False
    drive = os.path.splitdrive(path)[0]
    if not drive:
        return False
    return _kernel32.GetDriveTypeW(drive + "\\") == DRIVE_REMOTE


def on_battery() -> bool:
    if not IS_WINDOWS:
        return False
    status = _SYSTEM_POWER_STATUS()
    if not _kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return False
    return status.ACLineStatus == 0  # 0: pil, 1: prizde, 255: bilinmiyor


def battery_low(threshold: int = 30) -> bool:
    """Pille çalışırken pil `threshold` yüzdesinin altında ya da pil tasarrufu açık.

    Yalnızca pille çalışmak duraklatma nedeni değildir: dizüstü bilgisayar çoğu zaman pille
    kullanılır ve ilk indeksleme hiç başlamaz.
    """
    if not IS_WINDOWS:
        return False
    status = _SYSTEM_POWER_STATUS()
    if not _kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return False
    if status.ACLineStatus != 0:
        return False
    if status.SystemStatusFlag == 1:  # pil tasarrufu açık
        return True
    pct = status.BatteryLifePercent
    return pct != 255 and pct < threshold


def user_busy() -> bool:
    """Tam ekran uygulama, sunum modu ya da "rahatsız etmeyin" açık."""
    if not IS_WINDOWS:
        return False
    state = ctypes.c_int(0)
    if _shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return False
    # 2: QUNS_BUSY (tam ekran), 3: D3D tam ekran (oyun/video), 4: sunum modu
    return state.value in (2, 3, 4)


def process_cpu_seconds(handle: int) -> float | None:
    """Sürecin harcadığı işlemci süresi (kullanıcı + çekirdek); okunamazsa None."""
    if not IS_WINDOWS:
        return None
    t = [wintypes.FILETIME() for _ in range(4)]
    if not _kernel32.GetProcessTimes(handle, *(ctypes.byref(x) for x in t)):
        return None

    def ticks(ft: wintypes.FILETIME) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    return (ticks(t[2]) + ticks(t[3])) / 1e7  # 100 ns birimleri


def enter_background_mode() -> None:
    """Bu sürecin CPU, disk G/Ç ve bellek önceliğini düşürür (işçi süreçler için)."""
    if IS_WINDOWS:
        _kernel32.SetPriorityClass(_kernel32.GetCurrentProcess(), PROCESS_MODE_BACKGROUND_BEGIN)


def long_path(path: str) -> str:
    """260 karakter sınırını aşan yerel yollar için \\\\?\\ öneki."""
    if not IS_WINDOWS or len(path) < 240 or path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def strip_long_prefix(path: str) -> str:
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def show_in_explorer(path: str) -> None:
    import subprocess

    subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
