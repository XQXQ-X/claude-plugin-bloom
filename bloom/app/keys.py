"""The push-to-talk key: which keys it can be, what they are called, and whether it is being held.

Bloom asks Windows "is this key down?" and nothing more, so it can't slow down typing or games and never sees what is
typed in other apps. The one exception is Shield, which is only there while the key is held, and only looks for Esc.
"""
import ctypes
import threading
import time
from ctypes import wintypes as w

import win

SIDES = {"left shift": 0xA0, "right shift": 0xA1, "left ctrl": 0xA2, "right ctrl": 0xA3,
         "left alt": 0xA4, "right alt": 0xA5}
MODS = {"ctrl": (0x11, 2), "alt": (0x12, 1), "shift": (0x10, 4)}  # key code, and Windows' flag for shortcuts
EXTRA = {"pause": 0x13, "scrolllock": 0x91, **{f"f{i}": 0x6F + i for i in range(13, 25)}}
MAIN = {**{n: v for n, v in win.KEYS.items() if n not in (*MODS, "control", "win", "return", "escape")}, **EXTRA,
        **{chr(c).lower(): c for c in (*range(0x30, 0x3A), *range(0x41, 0x5B))}}
NAMES = {**{v: n for n, v in MAIN.items()}, **{v: n for n, v in SIDES.items()}}
ALONE = {"insert", "home", "end", "pageup", "pagedown", *EXTRA, *(f"f{i}" for i in range(1, 25))}
LABELS = {"pageup": "Page Up", "pagedown": "Page Down", "scrolllock": "Scroll Lock", "printscreen": "Print Screen"}
MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, *SIDES.values()}
OTHERS = [v for v in range(0x08, 0xFF) if v not in MODIFIERS]

GRACE = 0.12      # a modifier has to be held by itself this long, so that an ordinary shortcut doesn't start it
SLIP = 0.25       # let go and pressed again this quickly: the finger slipped, and it was held all along
SHORTCUT = 0.7    # another key pressed this soon after a modifier means it was a shortcut after all


def label(combo):
    """'right ctrl' -> 'Right Ctrl', 'ctrl+alt+space' -> 'Ctrl + Alt + Space'"""
    return " + ".join(LABELS.get(p, p.title()) for p in combo.split("+")) if combo else ""


def name(codes):
    """What to call the keys that were pressed together, given their codes. None if one of them can't be used."""
    if not codes or any(c not in NAMES for c in codes):
        return None
    sides = [NAMES[c] for c in codes if c in SIDES.values()]
    main = [NAMES[c] for c in codes if c not in SIDES.values()]
    if len(main) > 1:
        return None
    if len(sides) == 1 and not main:
        return sides[0]
    held = {s.split()[1] for s in sides}
    return "+".join([m for m in MODS if m in held] + main)


def pressed(among=(*SIDES.values(), *OTHERS)):
    return {v for v in among if win.is_down(v)}


class Hold:
    """Follows one key or combination, whichever app is in front. step() says when it goes down and comes up."""

    ID = 2  # Bloom's second shortcut; the first hides and shows the bar

    def __init__(self, hwnd):
        self.hwnd, self.combo = hwnd, ""
        self.mods, self.main = [], None
        self.state = "up"        # up, waiting (a modifier's first moment), held, or spoiled (ignored until it is let go)
        self.since, self.around = 0.0, set()
        self.until = 0.0         # when it was last let go after being held

    def use(self, combo, taken=""):
        """Switches to another key. Returns why it can't, or "" if it did. An empty name turns push to talk off."""
        why = self._why_not(combo, taken)
        if why:
            return why
        before = self.combo
        self.let_go_of_key()
        mods, main = self._split(combo)
        if main:
            # Windows then keeps the key from the app in front, so that F5 doesn't also reload a page
            flags = sum(MODS[m][1] for m in combo.split("+")[:-1])
            if not win.u32.RegisterHotKey(self.hwnd, self.ID, flags | 0x4000, main):
                self.use(before)
                return f"Another app already uses {label(combo)}. Try a different one."
        self.combo, self.mods, self.main = combo, mods, main
        self.state = "spoiled"   # it is probably still down from being chosen
        return ""

    def let_go_of_key(self):
        """Gives the key back to Windows, for when Bloom closes or another one is being chosen."""
        win.u32.UnregisterHotKey(self.hwnd, self.ID)
        self.combo, self.mods, self.main, self.state = "", [], None, "up"

    @staticmethod
    def _split(combo):
        mods, main = [], None
        for part in combo.split("+") if combo else ():
            if part in SIDES:
                mods.append(SIDES[part])
            elif part in MODS:
                mods.append(MODS[part][0])
            else:
                main = MAIN[part]
        return mods, main

    @staticmethod
    def _why_not(combo, taken):
        if not combo:
            return ""
        parts = combo.split("+")
        if any(p not in MODS for p in parts[:-1]) or \
                not any(parts[-1] in known for known in (MODS, SIDES, MAIN)):
            return "I can't use that key. Try Right Ctrl, F8 or Ctrl + Alt + B."
        if combo == taken:
            return f"{label(combo)} already hides and shows the bar. Try a different one."
        if parts[-1] in MAIN:
            if parts[-1] in ("esc", "capslock"):
                return f"{label(parts[-1])} already has a job. Try Right Ctrl, F8 or Ctrl + Alt + B."
            if set(parts[:-1]) <= {"shift"} and parts[-1] not in ALONE:
                return f"You need {label(combo)} for typing. Add Ctrl or Alt to it."
        return ""

    def _more(self):
        """Whether more is held than was chosen: Alt+F4 isn't F4. Shift doesn't count for a key that is used by itself."""
        if not self.main:
            return False
        return any(win.is_down(vk) for vk, _ in MODS.values()
                   if vk not in self.mods and not (vk == 0x10 and not self.mods))

    def step(self, now, quiet_since):
        """Returns "press", "release", "cancel" (it turned out to be a shortcut) or None.
        quiet_since: when Claude last pressed a key itself; those presses don't count."""
        if not self.combo:
            return None
        down = win.is_down(self.main) if self.main else all(map(win.is_down, self.mods))
        if self.state == "up":
            if down and now - quiet_since > 0.3 and all(map(win.is_down, self.mods)) and not self._more():
                self.since = now
                if self.main or now - self.until < SLIP:
                    self.around = pressed(OTHERS)
                    self.state = "held"
                    return "press"
                self.state, self.around = "waiting", pressed(OTHERS)
        elif not down:
            was, self.state = self.state, "up"
            if was == "held":
                self.until = now
                return "release"
        elif self.state in ("waiting", "held") and not self.main and now - self.since < SHORTCUT:
            if now - quiet_since > 0.3 and pressed(OTHERS) - self.around:
                was, self.state = self.state, "spoiled"
                return "cancel" if was == "held" else None
            if self.state == "waiting" and now - self.since >= GRACE:
                self.state = "held"
                return "press"
        return None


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
