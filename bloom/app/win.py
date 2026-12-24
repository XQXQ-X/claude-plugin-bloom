"""Thin Win32 layer: see-through windows, mouse and keyboard input."""
import ctypes
import winreg
import subprocess
import os
import time
from ctypes import wintypes as w

import mss
import numpy as np
from PIL import Image

u32 = ctypes.WinDLL("user32", use_last_error=True)
g32 = ctypes.WinDLL("gdi32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi")

# Real pixels everywhere. Must run before any window exists.
u32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
ctypes.WinDLL("winmm").timeBeginPeriod(1)  # precise timers, for even motion

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("a", ctypes.c_int), ("b", ctypes.c_int),
                ("inst", w.HINSTANCE), ("icon", w.HICON), ("cursor", w.HANDLE), ("bg", w.HBRUSH),
                ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class BLUR(ctypes.Structure):
    _fields_ = [("flags", w.DWORD), ("on", w.BOOL), ("region", w.HANDLE), ("maximised", w.BOOL)]


class BMI(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("w", w.LONG), ("h", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
                ("comp", w.DWORD), ("img", w.DWORD), ("xp", w.LONG), ("yp", w.LONG),
                ("used", w.DWORD), ("imp", w.DWORD), ("pal", w.DWORD * 3)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class _INP(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INP)]


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, list(args)


_sig(u32.DefWindowProcW, LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_sig(u32.RegisterClassW, w.ATOM, ctypes.POINTER(WNDCLASS))
_sig(u32.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
_sig(u32.SetLayeredWindowAttributes, w.BOOL, w.HWND, w.DWORD, ctypes.c_ubyte, w.DWORD)
_sig(u32.GetDC, w.HDC, w.HWND)
_sig(u32.GetWindowLongPtrW, LRESULT, w.HWND, ctypes.c_int)
_sig(dwm.DwmEnableBlurBehindWindow, ctypes.c_long, w.HWND, ctypes.POINTER(BLUR))
_sig(g32.CreateRectRgn, w.HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(g32.BitBlt, w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD)
_sig(u32.ShowWindow, w.BOOL, w.HWND, ctypes.c_int)
_sig(u32.SetWindowPos, w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT)
_sig(u32.SetWindowDisplayAffinity, w.BOOL, w.HWND, w.DWORD)
_sig(u32.LoadCursorW, w.HANDLE, w.HINSTANCE, ctypes.c_void_p)
_sig(u32.SendInput, w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_sig(u32.GetForegroundWindow, w.HWND)
_sig(u32.SetForegroundWindow, w.BOOL, w.HWND)
_sig(u32.GetAncestor, w.HWND, w.HWND, w.UINT)
_sig(u32.SetWindowLongPtrW, LRESULT, w.HWND, ctypes.c_int, LRESULT)
_sig(u32.RegisterHotKey, w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_sig(u32.UnregisterHotKey, w.BOOL, w.HWND, ctypes.c_int)
_sig(u32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
_sig(u32.VkKeyScanW, ctypes.c_short, w.WCHAR)
_sig(u32.MonitorFromPoint, w.HANDLE, w.POINT, w.DWORD)
_sig(u32.ReleaseDC, ctypes.c_int, w.HWND, w.HDC)
_sig(u32.DestroyWindow, w.BOOL, w.HWND)
_sig(g32.DeleteDC, w.BOOL, w.HDC)
_sig(g32.DeleteObject, w.BOOL, w.HGDIOBJ)
shcore = ctypes.WinDLL("shcore")
_sig(shcore.GetDpiForMonitor, ctypes.c_long, w.HANDLE, ctypes.c_int, ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT))
_sig(k32.GetModuleHandleW, w.HMODULE, w.LPCWSTR)
_sig(g32.CreateCompatibleDC, w.HDC, w.HDC)
_sig(g32.CreateDIBSection, w.HBITMAP, w.HDC, ctypes.POINTER(BMI), w.UINT,
     ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD)
_sig(g32.SelectObject, w.HGDIOBJ, w.HDC, w.HGDIOBJ)


# ---------------------------------------------------------------- windows

_windows = {}
events = []  # (window, message, wparam, x, y); drained by the UI loop
TRAY = 0x8001                                                 # sent by the icon beside the clock
NEW_TASKBAR = u32.RegisterWindowMessageW("TaskbarCreated")    # Windows drew a fresh taskbar, without our icon
WATCHED = {0x200, 0x201, 0x202, 0x205, 0x312, TRAY, NEW_TASKBAR}


def is_taskbar(hwnd):
    name = ctypes.create_unicode_buffer(40)
    u32.GetClassNameW(w.HWND(hwnd), name, 40)
    return name.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow")


@WNDPROC
def _proc(hwnd, msg, wp, lp):
    if msg == 0x21:  # WM_MOUSEACTIVATE: never steal focus
        return 3
    if msg in WATCHED and hwnd in _windows:
        x, y = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value
        events.append((_windows[hwnd], msg, wp, x, y))
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


_cls = WNDCLASS(proc=_proc, inst=k32.GetModuleHandleW(None),
                cursor=u32.LoadCursorW(None, ctypes.c_void_p(32512)), name="BloomLayer")
u32.RegisterClassW(ctypes.byref(_cls))


class Layer:
    """A topmost see-through window of a fixed size. Moving and fading it doesn't redraw the picture."""

    def __init__(self, size, click_through=True):
        self.size = wd, h = size
        self.through = click_through
        self.hwnd = u32.CreateWindowExW(self._style(), "BloomLayer", "Bloom", 0x80000000, 0, 0, wd, h,
                                        None, None, _cls.inst, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        _windows[self.hwnd] = self
        # an empty blur region makes Windows respect the alpha of every pixel
        dwm.DwmEnableBlurBehindWindow(self.hwnd, BLUR(3, 1, g32.CreateRectRgn(0, 0, -1, -1), 0))
        self.dc, self.win_dc = g32.CreateCompatibleDC(None), u32.GetDC(self.hwnd)
        bits = ctypes.c_void_p()
        bmi = BMI(size=40, w=wd, h=-h, planes=1, bits=32)
        self.bitmap = g32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        g32.SelectObject(self.dc, self.bitmap)
        self.pixels = np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)), (h, wd, 4))
        self.visible, self.at, self.alpha, self.spot = False, None, None, None
        self.fade(0)

    def _style(self):
        # layered, topmost, tool window, never takes focus; optionally lets clicks through
        return 0x80000 | 0x8 | 0x80 | 0x08000000 | (0x20 if self.through else 0)

    def picture(self, img, ox=0, oy=0):
        """Shows a PIL RGBA picture at an offset inside the window."""
        h, wd = img.height, img.width
        if self.spot != (ox, oy, wd, h):
            self.pixels[:] = 0
            self.spot = (ox, oy, wd, h)
        self._put(img, ox, oy)
        if not self.visible:
            u32.ShowWindow(self.hwnd, 8)
            self.visible = True
        g32.BitBlt(self.win_dc, 0, 0, *self.size, self.dc, 0, 0, 0xCC0020)

    def patch(self, img, x, y):
        """Replaces a small part of the picture, which is much less work than all of it."""
        self._put(img, x, y)
        g32.BitBlt(self.win_dc, x, y, *img.size, self.dc, x, y, 0xCC0020)

    def _put(self, img, x, y):
        self.pixels[y:y + img.height, x:x + img.width] = np.frombuffer(
            img.convert("RGBa").tobytes("raw", "BGRa"), np.uint8).reshape(img.height, img.width, 4)

    def move(self, x, y):
        at = (round(x), round(y))
        if at != self.at:
            self.at = at
            u32.SetWindowPos(self.hwnd, None, *at, 0, 0, 0x1 | 0x4 | 0x10 | 0x200)

    def fade(self, alpha):
        a = max(0, min(255, round(alpha * 255)))
        if a != self.alpha:
            self.alpha = a
            u32.SetLayeredWindowAttributes(self.hwnd, 0, a, 2)

    def let_clicks_through(self, on):
        if on != self.through:
            self.through = on
            u32.SetWindowLongPtrW(self.hwnd, -20, self._style())

    def hide(self):
        if self.visible:
            self.fade(0)
            u32.ShowWindow(self.hwnd, 0)
            self.visible = False

    def close(self):
        """Gives everything back to Windows. The layer can't be used again."""
        self.pixels, self.visible = None, False
        _windows.pop(self.hwnd, None)
        u32.ReleaseDC(self.hwnd, self.win_dc)
        u32.DestroyWindow(self.hwnd)
        g32.DeleteDC(self.dc)
        g32.DeleteObject(self.bitmap)


def set_owner(hwnd, owner):
    """An owned window always stays above its owner."""
    u32.SetWindowLongPtrW(hwnd, -8, owner)


def back_on_top(hwnds):
    """Puts windows above others that are always on top too, in this order, without taking the keyboard.
    A window that belongs to another one takes that one along, just under itself."""
    for hwnd in hwnds:
        u32.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)


def pass_clicks(hwnd, on):
    style = u32.GetWindowLongPtrW(hwnd, -20)
    u32.SetWindowLongPtrW(hwnd, -20, style | 0x20 if on else style & ~0x20)


def hide_from_capture(hwnds, on):
    """Leaves Bloom out of a screenshot. Nothing changes on the user's screen."""
    for hwnd in hwnds:
        u32.SetWindowDisplayAffinity(hwnd, 0x11 if on else 0)
    if on:
        dwm.DwmFlush()
        dwm.DwmFlush()


def animations():
    """Whether Windows is set to show animations."""
    on = w.BOOL(1)
    u32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


def next_frame():
    """Waits until the screen has shown the last picture, so that motion is even."""
    dwm.DwmFlush()


def scale():
    return u32.GetDpiForSystem() / 96


def scale_of(screen):
    """The display scale of one of screens(). They can differ."""
    middle = w.POINT(screen["left"] + screen["width"] // 2, screen["top"] + screen["height"] // 2)
    x, y = w.UINT(), w.UINT()
    if shcore.GetDpiForMonitor(u32.MonitorFromPoint(middle, 2), 0, ctypes.byref(x), ctypes.byref(y)):
        return scale()
    return x.value / 96


def main_width():
    return u32.GetSystemMetrics(0)


def top():
    """How much of the top of the screen belongs to the system."""
    return 0


def front():
    """What has the keyboard now."""
    return u32.GetForegroundWindow()


def bring_front(hwnd):
    """Gives a window the keyboard. Windows can refuse that to an app that wasn't used last, unless it shares the input of the
    window that has the keyboard now."""
    u32.SetForegroundWindow(hwnd)
    now = u32.GetForegroundWindow()
    if now and now != hwnd:
        me, them = k32.GetCurrentThreadId(), u32.GetWindowThreadProcessId(w.HWND(now), None)
        if them and me != them and u32.AttachThreadInput(me, them, True):
            u32.SetForegroundWindow(hwnd)
            u32.AttachThreadInput(me, them, False)


def windows():
    """Every window that is showing. None would mean that windows can't be told apart here."""
    found = set()

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def one(hwnd, _):
        if u32.IsWindowVisible(w.HWND(hwnd)):
            found.add(hwnd)
        return True
    u32.EnumWindows(one, 0)
    return found


def alive(hwnd):
    return bool(hwnd and u32.IsWindow(w.HWND(hwnd)) and u32.IsWindowVisible(w.HWND(hwnd)))


def root_of(hwnd):
    """The window that a dialog belongs to, or the window itself."""
    return u32.GetAncestor(hwnd, 3) or hwnd


def window_at(x, y):
    """The app window that a click there would reach."""
    u32.WindowFromPoint.restype, u32.WindowFromPoint.argtypes = w.HWND, [w.POINT]
    hwnd = u32.WindowFromPoint(w.POINT(int(x), int(y)))
    return root_of(hwnd) if hwnd else None


def is_shell(hwnd):
    """The desktop, the taskbar, Start and search: they belong to nobody."""
    name = ctypes.create_unicode_buffer(60)
    u32.GetClassNameW(w.HWND(hwnd), name, 60)
    return is_taskbar(hwnd) or name.value in ("Progman", "WorkerW", "Windows.UI.Core.CoreWindow", "MultitaskingViewFrame",
                                              "XamlExplorerHostIslandWindow", "ForegroundStaging", "#32768")


def put_window(hwnd, box):
    """Moves a window to (left, top, right, bottom), if it can be resized. Its invisible edges stay outside."""
    if not u32.GetWindowLongPtrW(hwnd, -16) & 0x40000:
        return False
    u32.ShowWindow(hwnd, 9)
    whole, seen = w.RECT(), w.RECT()
    u32.GetWindowRect(w.HWND(hwnd), ctypes.byref(whole))
    if dwm.DwmGetWindowAttribute(w.HWND(hwnd), 9, ctypes.byref(seen), ctypes.sizeof(seen)):
        seen = whole
    l, t = box[0] - (seen.left - whole.left), box[1] - (seen.top - whole.top)
    r, b = box[2] + (whole.right - seen.right), box[3] + (whole.bottom - seen.bottom)
    return bool(u32.SetWindowPos(hwnd, None, l, t, r - l, b - t, 0x4 | 0x10 | 0x4000))


def open_window(url):
    """Opens a web page in a browser window of its own. False if the user's browser isn't one that is known to do that."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as key:
            kind = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, kind + r"\shell\open\command") as key:
            command = winreg.QueryValueEx(key, "")[0]
        program = command.split('"')[1] if command.startswith('"') else command.split()[0]
        flag = {"chrome.exe": "--new-window", "msedge.exe": "--new-window", "brave.exe": "--new-window", "vivaldi.exe": "--new-window",
                "opera.exe": "--new-window", "firefox.exe": "-new-window"}.get(program.rpartition("\\")[2].lower())
        if not flag:
            return False
        subprocess.Popen([program, flag, url], close_fds=True)
        return True
    except (OSError, IndexError):
        return False


def follow_drag(hwnd, on):
    """Keeps sending the mouse to this window while something is dragged, also outside it."""
    u32.SetCapture(hwnd) if on else u32.ReleaseCapture()


def add_hotkey(hwnd, number, flags, vk):
    """flags: 1 Alt, 2 Ctrl, 4 Shift, 8 Windows. False if another app has it."""
    return bool(u32.RegisterHotKey(hwnd, number, flags | 0x4000, vk))


def drop_hotkey(hwnd, number):
    u32.UnregisterHotKey(hwnd, number)


def open_path(path):
    os.startfile(path)


def only_one():
    """False if Bloom is already running; that one may then come to the front."""
    k32.CreateMutexW(None, False, "BloomForClaude")
    if ctypes.get_last_error() == 183:
        u32.AllowSetForegroundWindow(-1)
        return False
    return True


def missing():
    """Permissions that Bloom still needs. Windows has none to ask for."""
    return []


def blocked(_):
    return ""


# ---------------------------------------------------------------- screens

class MONITOR(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("all", w.RECT), ("free", w.RECT), ("flags", w.DWORD)]


def free(screen):
    """The part of a screen (left, top, right, bottom) that the taskbar leaves free."""
    u32.MonitorFromPoint.restype, info = w.HANDLE, MONITOR(size=ctypes.sizeof(MONITOR))
    at = w.POINT((screen[0] + screen[2]) // 2, (screen[1] + screen[3]) // 2)
    if not u32.GetMonitorInfoW(w.HANDLE(u32.MonitorFromPoint(at, 2)), ctypes.byref(info)):
        return screen
    return info.free.left, info.free.top, info.free.right, info.free.bottom


def screens():
    with mss.MSS() as m:
        return m.monitors[1:]


def picture_of(screen):
    with mss.MSS() as m:
        shot = m.grab(screen)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def glance_at(screen):
    """A sprinkling of the screen's pixels."""
    with mss.MSS() as m:
        return np.frombuffer(m.grab(screen).bgra, np.uint8)[::101].astype(np.int16)


# ---------------------------------------------------------------- input

pressed_at = 0.0  # when Claude last pressed a key


def is_down(vk):
    return u32.GetAsyncKeyState(vk) < 0


def cursor_pos():
    p = w.POINT()
    u32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def place(x, y):
    """Moves the pointer. Returns where it is now."""
    u32.SetCursorPos(int(x), int(y))
    return cursor_pos()


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    if u32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise RuntimeError("Windows blocked the input (the window in front may be running as administrator).")


def mouse(flags, data=0):
    _send(INPUT(0, _INP(mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0))))


def hold_button(down):
    mouse(0x2 if down else 0x4)


def wheel(down):
    """One notch."""
    mouse(0x800, -120 if down else 120)


BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}

KEYS = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D,
        "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08,
        "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "capslock": 0x14,
        **{f"f{i}": 0x6F + i for i in range(1, 13)}}
OTHER_NAMES = ()  # more names in KEYS for a key that has one already
EXTENDED = {0x5B, 0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x2C}


def _key(vk, up=False):
    return INPUT(1, _INP(ki=KEYBDINPUT(vk, 0, (2 if up else 0) | (1 if vk in EXTENDED else 0), 0, 0)))


def press(combo):
    """'ctrl+s', 'enter', 'alt+f4'"""
    parts = [p.strip().lower() for p in combo.replace("++", "+plus").split("+")]
    codes = []
    for p in parts:
        p = "+" if p == "plus" else p
        if p in KEYS:
            codes.append(KEYS[p])
        elif len(p) == 1 and (vk := u32.VkKeyScanW(p)) != -1:
            if vk & 0x100:
                codes.append(0x10)
            codes.append(vk & 0xFF)
        else:
            raise ValueError(f"I don't know the key '{p}'")
    global pressed_at
    pressed_at = time.monotonic()
    _send(*[_key(c) for c in codes], *[_key(c, True) for c in reversed(codes)])


def type_char(ch):
    if ch in "\n\t":
        press("enter" if ch == "\n" else "tab")
        return
    raw = ch.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        code = int.from_bytes(raw[i:i + 2], "little")
        _send(INPUT(1, _INP(ki=KEYBDINPUT(0, code, 4, 0, 0))), INPUT(1, _INP(ki=KEYBDINPUT(0, code, 6, 0, 0))))


def click(button="left", count=1):
    down, up = BUTTONS[button]
    for i in range(count):
        if i:
            time.sleep(0.07)
        mouse(down)
        time.sleep(0.03)
        mouse(up)
