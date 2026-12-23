"""Bloom's icon beside the clock. It stays there while the bar is minimised."""
import ctypes
from ctypes import wintypes as w

import art
import win

shell = ctypes.WinDLL("shell32", use_last_error=True)


class ICONDATA(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT), ("message", w.UINT),
                ("icon", w.HICON), ("tip", w.WCHAR * 128), ("state", w.DWORD), ("mask", w.DWORD),
                ("info", w.WCHAR * 256), ("version", w.UINT), ("title", w.WCHAR * 64), ("info_flags", w.DWORD),
                ("guid", ctypes.c_ubyte * 16), ("balloon", w.HICON)]


shell.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(ICONDATA)]
win.u32.LoadImageW.restype = w.HANDLE
win.u32.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
OPEN, MENU = {0x202}, {0x205}  # a left click and a right click


class Tray:
    def __init__(self, hwnd, folder, tip):
        path = folder / "bloom.ico"
        art.save_icon(path)
        size = win.u32.GetSystemMetrics(49)
        self.icon = win.u32.LoadImageW(None, str(path), 1, size, size, 0x10)
        self.data = ICONDATA(size=ctypes.sizeof(ICONDATA), hwnd=hwnd, id=1, flags=1 | 2 | 4, message=win.TRAY,
                             icon=self.icon, tip=tip[:127])
        self.shown = False
        self.show()

    def show(self):
        """Also called when Windows has started a new taskbar."""
        self.shown = bool(shell.Shell_NotifyIconW(0, ctypes.byref(self.data)))

    def tip(self, text):
        self.data.tip = text[:127]
        shell.Shell_NotifyIconW(1, ctypes.byref(self.data))

    def close(self):
        shell.Shell_NotifyIconW(2, ctypes.byref(self.data))
