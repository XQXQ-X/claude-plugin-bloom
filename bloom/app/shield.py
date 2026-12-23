"""Windows only: keeps Esc to Bloom for as long as the push-to-talk key is held."""
import ctypes
import threading
import time
from ctypes import wintypes as w

import win


class KEYINFO(ctypes.Structure):
    _fields_ = [("vk", w.DWORD), ("scan", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


HOOK = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM)
win.u32.SetWindowsHookExW.restype = w.HANDLE
win.u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOK, w.HINSTANCE, w.DWORD]
win.u32.CallNextHookEx.restype = ctypes.c_ssize_t
win.u32.CallNextHookEx.argtypes = [w.HANDLE, ctypes.c_int, w.WPARAM, w.LPARAM]
win.u32.UnhookWindowsHookEx.argtypes = [w.HANDLE]


class Shield(threading.Thread):
    """Keeps Esc to Bloom while the push-to-talk key is held. Without it, Esc with Ctrl held opens the Start menu."""

    def __init__(self):
        super().__init__(daemon=True)
        self.on = False
        self.down = False        # Esc is being pressed; Windows itself doesn't know, because it never got it
        self.ready = threading.Event()
        self.start()
        self.ready.wait(2)

    def want(self, on):
        if on != self.on:
            self.on = on
            win.u32.PostThreadMessageW(self.native_id, 0x400, int(on), 0)

    def run(self):
        msg, hook = w.MSG(), None
        proc = HOOK(self._key)
        win.u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # gives this thread somewhere to receive messages
        self.ready.set()
        while win.u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x400:
                if msg.wParam and not hook:
                    hook = win.u32.SetWindowsHookExW(13, proc, win.k32.GetModuleHandleW(None), 0)
                elif not msg.wParam and hook:
                    win.u32.UnhookWindowsHookEx(hook)
                    hook, self.down = None, False

    def _key(self, code, kind, info):
        if code == 0 and ctypes.cast(info, ctypes.POINTER(KEYINFO)).contents.vk == 0x1B:
            if kind not in (0x100, 0x104):
                if self.down:
                    self.down = False
                    return 1
            # leave it alone if Claude pressed it, or if it was already down: Windows then has to hear it come up
            elif self.down or time.monotonic() - win.pressed_at > 0.3 and not win.is_down(0x1B):
                self.down = True
                return 1
        return win.u32.CallNextHookEx(None, code, kind, info)
