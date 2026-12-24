"""The Mac side of Bloom: the same functions as win.py, made with Apple's own frameworks through PyObjC.

Units: macOS counts in points, and a Retina screen has two pixels to a point. Everywhere outside this file Bloom counts in
points * S, where S is the sharpest screen's scale, so that pictures stay crisp. Only this file converts, in to_points
and from_points. Positions start at the top left of the main screen, as on Windows.

Windows and menus may only be touched from the main thread. Other threads go through on_main.
"""
import ctypes
import fcntl
import itertools
import math
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import AppKit
import numpy as np
import objc
import Quartz
from PIL import Image, ImageFont

APP = Path.home() / "Bloom" / "app"
BUNDLE = Path.home() / "Applications" / "Bloom.app"

nsapp = AppKit.NSApplication.sharedApplication()
nsapp.setActivationPolicy_(1)  # a menu bar app: no Dock icon, and it never takes over the menu bar


def log(text):
    try:
        with open(APP / "bloom.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


def on_main(fn):
    """Runs fn on the main thread and returns its result."""
    if threading.current_thread() is threading.main_thread():
        return fn()
    out, done = [], threading.Event()

    def run():
        try:
            out.append((fn(), None))
        except Exception as e:
            out.append((None, e))
        done.set()
    AppKit.NSOperationQueue.mainQueue().addOperationWithBlock_(run)
    if not done.wait(5):
        raise RuntimeError("Bloom's window didn't answer.")
    value, problem = out[0]
    if problem:
        raise problem
    return value


# ---------------------------------------------------------------- units and screens

S = max([s.backingScaleFactor() for s in AppKit.NSScreen.screens()] or [2.0])


def scale():
    return S


def scale_of(screen):
    """Everything outside this file counts in points * S, so a mark has the same size on every screen."""
    return S


def to_points(x, y):
    return x / S, y / S


def from_points(x, y):
    return round(x * S), round(y * S)


def _main_height():
    """AppKit measures upwards from the bottom of the main screen."""
    return AppKit.NSScreen.screens()[0].frame().size.height


def main_width():
    return round(AppKit.NSScreen.screens()[0].frame().size.width * S)


def top():
    """The menu bar, which is taller on a screen with a notch."""
    s = AppKit.NSScreen.screens()[0]
    whole, free = s.frame(), s.visibleFrame()
    return round((whole.origin.y + whole.size.height - free.origin.y - free.size.height) * S)


def free(screen):
    """The part of a screen (left, top, right, bottom) that the Dock and the menu bar leave free."""
    base = AppKit.NSScreen.screens()[0].frame().size.height
    for s in AppKit.NSScreen.screens():
        a, b = s.frame(), s.visibleFrame()
        if abs(a.origin.x * S - screen[0]) < 2 and abs((base - a.origin.y - a.size.height) * S - screen[1]) < 2:
            return (round(b.origin.x * S), round((base - b.origin.y - b.size.height) * S),
                    round((b.origin.x + b.size.width) * S), round((base - b.origin.y) * S))
    return screen


def screens():
    err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    if err:
        raise RuntimeError("macOS didn't list the screens.")
    out = []
    for n in list(ids)[:count]:
        if Quartz.CGDisplayMirrorsDisplay(n):
            continue  # shows the same as another one
        r, mode = Quartz.CGDisplayBounds(n), Quartz.CGDisplayCopyDisplayMode(n)
        wide = r.size.width
        out.append({"left": round(r.origin.x * S), "top": round(r.origin.y * S), "width": round(wide * S),
                    "height": round(r.size.height * S), "id": n, "points": (wide, r.size.height),
                    "sharp": (Quartz.CGDisplayModeGetPixelWidth(mode) / wide) if mode and wide else 1.0})
    return out


# ---------------------------------------------------------------- screenshots, always without Bloom's own windows

_filters = {}  # screen -> what to capture there


def _version():
    v = AppKit.NSProcessInfo.processInfo().operatingSystemVersion()
    return v.majorVersion, v.minorVersion


def _wait_for(begin, what):
    """Starts something that answers on another thread, and waits for the answer."""
    got, done = [], threading.Event()

    def answer(value, error):
        got.append((value, error))
        done.set()
    begin(answer)
    if not done.wait(8):
        raise RuntimeError(f"macOS didn't answer when asked for {what}.")
    value, error = got[0]
    if value is None:
        raise RuntimeError(f"macOS refused {what}: {error.localizedDescription() if error else 'no reason given'}")
    return value


def _capture_new(screen, size):
    """macOS 14 and later."""
    import ScreenCaptureKit as sck
    keep = _filters.get(screen["id"])
    if not keep:
        found = _wait_for(lambda done: sck.SCShareableContent.
                          getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                              False, False, done), "the list of windows")
        display = next((d for d in found.displays() if d.displayID() == screen["id"]), None)
        if display is None:
            raise RuntimeError("That screen isn't connected any more.")
        mine = [a for a in found.applications() if a.processID() == os.getpid()]
        keep = sck.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(display, mine, [])
        if mine:
            _filters[screen["id"]] = keep
    how = sck.SCStreamConfiguration.alloc().init()
    how.setWidth_(size[0])
    how.setHeight_(size[1])
    how.setShowsCursor_(False)
    try:
        return _wait_for(lambda done: sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
            keep, how, done), "a screenshot")
    except RuntimeError:
        _filters.clear()  # the screens may have changed; the next try looks again
        raise


def _capture_old(screen):
    """macOS 13."""
    info = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []
    ids = [w["kCGWindowNumber"] for w in info if w["kCGWindowOwnerPID"] != os.getpid()]
    shot = Quartz.CGWindowListCreateImageFromArray(Quartz.CGDisplayBounds(screen["id"]), ids,
                                                   Quartz.kCGWindowImageDefault)
    if shot is None:
        raise RuntimeError("macOS refused a screenshot.")
    return shot


def _grab(screen, size):
    with objc.autorelease_pool():
        shot = _capture_new(screen, size) if _version()[0] >= 14 else _capture_old(screen)
        wd, h = size
        # draw it into memory of a known layout; what macOS hands over varies with the screen
        data = bytearray(wd * h * 4)
        space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        room = Quartz.CGBitmapContextCreate(data, wd, h, 8, wd * 4, space, Quartz.kCGImageAlphaNoneSkipLast)
        Quartz.CGContextDrawImage(room, Quartz.CGRectMake(0, 0, wd, h), shot)
        Quartz.CGContextFlush(room)
        del room
    return data


def picture_of(screen):
    size = tuple(round(n * screen["sharp"]) for n in screen["points"])
    return Image.frombytes("RGBX", size, bytes(_grab(screen, size))).convert("RGB")


def glance_at(screen):
    """A sprinkling of the screen's pixels."""
    return np.frombuffer(_grab(screen, tuple(map(round, screen["points"]))), np.uint8)[::101].astype(np.int16)


def hide_from_capture(hwnds, on):
    """Nothing to do: the screenshots above never include Bloom."""


# ---------------------------------------------------------------- windows

events = []                              # (window, message, wparam, x, y), with the same numbers as on Windows
TRAY, NEW_TASKBAR = 0x8001, 0x8002       # the second never happens here
OPEN, MENU = {0x202}, {0x205}            # a left click and a right click on the menu bar icon
_windows = {}                            # hwnd -> Layer or text box. Below zero, so that they can't be mistaken for an app
NONACTIVATING = 1 << 7                   # clicking it doesn't bring Bloom in front of the app being used
EVERYWHERE = 1 | 1 << 4 | 1 << 6 | 1 << 8  # on every Space, stays put, not in the window switcher, over full-screen apps


_numbers = itertools.count(-1, -1)


def register(window):
    hwnd = next(_numbers)
    _windows[hwnd] = window
    return hwnd


def set_up_panel(panel, level):
    panel.setLevel_(level)
    panel.setCollectionBehavior_(EVERYWHERE)
    panel.setHidesOnDeactivate_(False)
    panel.setReleasedWhenClosed_(False)
    panel.setAnimationBehavior_(2)  # none
    panel.setHasShadow_(False)


def place_panel(panel, x, y):
    """Puts the panel's top left corner at x, y in Bloom's units."""
    px, py = to_points(x, y)
    panel.setFrameTopLeftPoint_(AppKit.NSMakePoint(px, _main_height() - py))


class BloomPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False

    def constrainFrameRect_toScreen_(self, rect, screen):
        return rect  # the cursor may hang over the edge


class BloomView(AppKit.NSView):
    owner = None

    def acceptsFirstMouse_(self, event):
        return True

    @objc.python_method
    def tell(self, message, event):
        p = event.locationInWindow()
        x, y = from_points(p.x, self.bounds().size.height - p.y)
        events.append((self.owner, message, 0, x, y))

    def mouseDown_(self, event):
        # Control and a click is the Mac's other right click
        self.tell(0x205 if event.modifierFlags() & 1 << 18 else 0x201, event)

    def mouseDragged_(self, event):
        self.tell(0x200, event)

    def mouseUp_(self, event):
        self.tell(0x202, event)

    def rightMouseUp_(self, event):
        self.tell(0x205, event)


def picture_from(data, wd, h):
    """A CGImage of premultiplied RGBA bytes."""
    give = Quartz.CGDataProviderCreateWithCFData(AppKit.NSData.dataWithBytes_length_(data, len(data)))
    return Quartz.CGImageCreate(wd, h, 8, 32, wd * 4, Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB),
                                Quartz.kCGImageAlphaPremultipliedLast, give, None, False, 0)


class Layer:
    """A topmost see-through window of a fixed size. Moving and fading it doesn't redraw the picture."""

    def __init__(self, size, click_through=True):
        self.size = wd, h = size
        self.through = click_through
        self.pixels = np.zeros((h, wd, 4), np.uint8)
        self.visible, self.at, self.alpha, self.spot = False, None, None, None
        pw, ph = math.ceil(wd / S), math.ceil(h / S)
        self.panel = BloomPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, pw, ph), NONACTIVATING, 2, False)
        set_up_panel(self.panel, 102)  # above menus, so that Claude's cursor is never behind one
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        self.panel.setIgnoresMouseEvents_(click_through)
        self.view = BloomView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, pw, ph))
        self.view.owner = self
        base, self.sheet = Quartz.CALayer.layer(), Quartz.CALayer.layer()
        self.sheet.setFrame_(Quartz.CGRectMake(0, ph - h / S, wd / S, h / S))
        base.addSublayer_(self.sheet)
        self.view.setLayer_(base)
        self.view.setWantsLayer_(True)
        self.panel.setContentView_(self.view)
        self.hwnd = register(self)
        self.fade(0)

    def picture(self, img, ox=0, oy=0):
        """Shows a PIL RGBA picture at an offset inside the window."""
        if self.spot != (ox, oy, *img.size):
            self.pixels[:] = 0
            self.spot = (ox, oy, *img.size)
        self._put(img, ox, oy)
        self._show()
        if not self.visible:
            self.panel.orderFrontRegardless()
            self.visible = True

    def patch(self, img, x, y):
        self._put(img, x, y)
        self._show()

    def _put(self, img, x, y):
        self.pixels[y:y + img.height, x:x + img.width] = np.frombuffer(
            img.convert("RGBa").tobytes(), np.uint8).reshape(img.height, img.width, 4)

    def _show(self):
        wd, h = self.size
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)  # or every change would fade in
        self.sheet.setContents_(picture_from(self.pixels.tobytes(), wd, h))
        Quartz.CATransaction.commit()

    def move(self, x, y):
        at = (round(x), round(y))
        if at != self.at:
            self.at = at
            place_panel(self.panel, *at)

    def fade(self, alpha):
        a = max(0, min(255, round(alpha * 255)))
        if a != self.alpha:
            self.alpha = a
            self.panel.setAlphaValue_(a / 255)

    def let_clicks_through(self, on):
        if on != self.through:
            self.through = on
            on_main(lambda: self.panel.setIgnoresMouseEvents_(on))

    pass_clicks = let_clicks_through

    def hide(self):
        if self.visible:
            self.fade(0)
            self.panel.orderOut_(None)
            self.visible = False

    def close(self):
        """The layer can't be used again."""
        self.visible = False
        _windows.pop(self.hwnd, None)
        self.panel.orderOut_(None)
        self.panel.close()
        self.panel = self.view = self.sheet = None


def set_owner(hwnd, owner):
    """Keeps one window just above another. Both go below menus, so that Bloom's own menu can cover them."""
    _windows[owner].panel.setLevel_(25)
    _windows[hwnd].panel.setLevel_(26)


def back_on_top(hwnds):
    """Nothing to do: their level already keeps them above other apps."""


def pass_clicks(hwnd, on):
    _windows[hwnd].pass_clicks(on)


def is_taskbar(hwnd):
    return False


def animations():
    return not AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()


_frame_at = 0.0


def next_frame():
    """Shows what was drawn, then waits for the next sixtieth of a second, so that motion is even."""
    global _frame_at
    Quartz.CATransaction.flush()
    now = time.monotonic()
    _frame_at = max(_frame_at + 1 / 60, now) if now - _frame_at < 0.1 else now
    time.sleep(max(0.0, _frame_at - now))


typing_in = None  # Bloom's text box while it has the keyboard; kept up to date by mac_tk


def front():
    """What has the keyboard now: Bloom's text box (below zero) or an app (its process id)."""
    if typing_in is not None:
        return typing_in
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.processIdentifier() if app else 0


def bring_front(hwnd):
    """Gives an app the keyboard. Bloom's box takes it without coming in front, so usually it only has to let go."""
    if not hwnd or hwnd < 0:
        return

    def go():
        if typing_in is not None:
            _windows[typing_in].let_go()
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(hwnd)
        if app and not app.isActive():
            app.activateWithOptions_(2)
    on_main(go)


def windows():
    """None: only apps are told apart here, not their windows."""
    return None


def alive(hwnd):
    return bool(hwnd and hwnd > 0 and AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(hwnd))


def root_of(hwnd):
    return hwnd


def window_at(x, y):
    return None


def is_shell(hwnd):
    return False


def put_window(hwnd, box):
    return False


def open_window(url):
    return False


def follow_drag(hwnd, on):
    """macOS always does this by itself."""


def font(size, bold):
    """The system's own font, at the size of Segoe UI on Windows."""
    try:
        f = ImageFont.truetype("/System/Library/Fonts/SFNS.ttf", size)
        f.set_variation_by_name("Semibold" if bold else "Regular")
        return f
    except (OSError, ValueError, NotImplementedError):
        pass
    for path, index in (("/System/Library/Fonts/HelveticaNeue.ttc", 1 if bold else 0),
                        ("/System/Library/Fonts/Helvetica.ttc", 1 if bold else 0)):
        try:
            return ImageFont.truetype(path, size, index=index)
        except OSError:
            continue
    return ImageFont.load_default(size)


def open_path(path):
    subprocess.Popen(["/usr/bin/open", str(path)])


_lock = None


def only_one():
    """False if Bloom is already running."""
    global _lock
    APP.mkdir(parents=True, exist_ok=True)
    _lock = open(APP / "bloom.lock", "w")
    try:
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


class BloomClick(AppKit.NSObject):
    """Receives clicks from the menu bar icon."""

    def clicked_(self, sender):
        event = nsapp.currentEvent()
        right = event and (event.type() == 4 or event.modifierFlags() & 1 << 18)
        events.append((None, TRAY, 0, 0x205 if right else 0x202, 0))


class Tray:
    """Bloom's icon in the menu bar. It stays there while the bar is minimised."""

    def __init__(self, hwnd, folder, tip):
        import art
        size = 18  # points
        img = art.pixel.still(size * 2)
        cg = picture_from(img.convert("RGBa").tobytes(), *img.size)
        self.target = BloomClick.alloc().init()
        self.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(-2)  # square
        button = self.item.button()
        button.setImage_(AppKit.NSImage.alloc().initWithCGImage_size_(cg, AppKit.NSMakeSize(size, size)))
        button.setTarget_(self.target)
        button.setAction_("clicked:")
        button.sendActionOn_(1 << 2 | 1 << 4)  # when either button comes up
        self.shown = True
        self.tip(tip)

    def show(self):
        pass

    def tip(self, text):
        self.item.button().setToolTip_(text)

    def close(self):
        AppKit.NSStatusBar.systemStatusBar().removeStatusItem_(self.item)


class Shield:
    """Windows needs one so that Esc doesn't open the Start menu while the talk key is held. A Mac has no such shortcut."""
    down = False

    def want(self, on):
        pass


# ---------------------------------------------------------------- permissions

_hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_hi.AXIsProcessTrusted.restype = ctypes.c_bool
_hi.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
_hi.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
_asked = set()

SETTINGS = {
    "Screen Recording": ("Privacy_ScreenCapture", "Bloom can't see your screen yet. Turn on Bloom under Screen Recording."),
    "Accessibility": ("Privacy_Accessibility", "Bloom can't click or type yet. Turn on Bloom under Accessibility."),
    "Microphone": ("Privacy_Microphone", "Bloom can't hear you yet. Allow Bloom to use the microphone."),
    "Input Monitoring": ("Privacy_ListenEvent",
                         "Bloom can't notice Esc or your talk key yet. Turn on Bloom under Input Monitoring."),
}


def _allowed(name):
    if name == "Screen Recording":
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    if name == "Accessibility":
        return bool(_hi.AXIsProcessTrusted())
    if name == "Input Monitoring":
        return bool(Quartz.CGPreflightListenEventAccess())
    if not (APP / "speech" / "lib" / "sherpa_onnx").is_dir():
        return True  # nothing to listen with yet, so don't ask
    import AVFoundation
    return AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_("soun") == 3


def missing():
    """[{"name", "text", "buttons"}] for each permission that Bloom still needs."""
    out = []
    for name, (_, text) in SETTINGS.items():
        if _allowed(name):
            continue
        if name == "Input Monitoring" and any(n["name"] == "Accessibility" for n in out):
            continue  # Accessibility normally covers it
        again = name in _asked and name in ("Screen Recording", "Input Monitoring")
        if again:  # macOS only tells a program about these two when it starts
            text = f"Once Bloom is on under {name}, reopen Bloom so that it counts."
        out.append({"name": name, "text": text, "buttons": ("Not now", "Reopen Bloom" if again else "Open Settings")})
    return out


def ask_for(need):
    """Has macOS put Bloom on its list, then opens the page where it can be turned on."""
    name = need["name"]
    first = name not in _asked
    _asked.add(name)
    if name == "Screen Recording":
        Quartz.CGRequestScreenCaptureAccess()
    elif name == "Accessibility":
        ask = AppKit.NSDictionary.dictionaryWithDictionary_({"AXTrustedCheckOptionPrompt": True})
        _hi.AXIsProcessTrustedWithOptions(objc.pyobjc_id(ask))
    elif name == "Input Monitoring":
        Quartz.CGRequestListenEventAccess()
    elif first:
        import AVFoundation
        device = AVFoundation.AVCaptureDevice
        if device.authorizationStatusForMediaType_("soun") == 0:  # macOS asks by itself, but only once
            device.requestAccessForMediaType_completionHandler_("soun", lambda yes: None)
            return
    open_path(f"x-apple.systempreferences:com.apple.preference.security?{SETTINGS[name][0]}")


def reopen():
    """Starts Bloom again once this one has gone."""
    subprocess.Popen(["/bin/sh", "-c", 'sleep 2; exec /usr/bin/open "$0"', str(BUNDLE)], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


SEES = {"screenshot", "click", "type", "press", "scroll", "drag", "open_url"}
ACTS = {"click", "type", "press", "scroll", "drag"}


def blocked(cmd):
    """Why Claude can't do this yet, or "". Without these permissions macOS shows an empty desktop and ignores clicks."""
    for name, cmds in (("Screen Recording", SEES), ("Accessibility", ACTS)):
        if cmd in cmds and not _allowed(name):
            return (f"macOS hasn't given Bloom the {name} permission, so this was NOT done. Tell the user to turn on Bloom "
                    f"in System Settings, Privacy & Security, {name}, and to reopen Bloom. Don't try other ways.")
    return ""


# ---------------------------------------------------------------- keyboard

pressed_at = 0.0  # when Claude last pressed a key

# The rest of Bloom knows keys by their Windows numbers. KEYS gives those, and CODES turns them into the Mac's.
KEYS = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "option": 0x12, "opt": 0x12,
        "cmd": 0x5D, "command": 0x5D, "win": 0x5D, "super": 0x5D, "meta": 0x5D, "enter": 0x0D,
        "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08,
        "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "capslock": 0x14,
        **{f"f{i}": 0x6F + i for i in range(1, 13)}}
OTHER_NAMES = ("option", "opt", "command", "super", "meta")
CODES = {0x11: (59, 62), 0x10: (56, 60), 0x12: (58, 61), 0x5D: (55, 54),
         0xA0: (56,), 0xA1: (60,), 0xA2: (59,), 0xA3: (62,), 0xA4: (58,), 0xA5: (61,), 0x5B: (55,), 0x5C: (54,),
         0x0D: (36, 76), 0x09: (48,), 0x1B: (53,), 0x20: (49,), 0x08: (51,), 0x2E: (117,), 0x24: (115,), 0x23: (119,),
         0x21: (116,), 0x22: (121,), 0x25: (123,), 0x26: (126,), 0x27: (124,), 0x28: (125,), 0x14: (57,),
         **{0x70 + i: (c,) for i, c in enumerate((122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111, 105, 107, 113,
                                                  106, 64, 79, 80, 90))}}
US = dict(zip("asdfhgzxcv", range(10))) | dict(zip("bqweryt123465=97-80]ou[ip", range(11, 36))) | {
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50}
# Quartz's flag for each modifier, and Carbon's for shortcuts
FLAGS = {0x10: 1 << 17, 0x11: 1 << 18, 0x12: 1 << 19, 0x5D: 1 << 20}
CARBON = {1: 0x800, 2: 0x1000, 4: 0x200, 8: 0x100}

_carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
_layout = {c: (n, False, False) for c, n in US.items()}  # character -> key, whether Shift, whether Option


def _read_layout():
    """Which key gives which character on this person's keyboard. Main thread only."""
    c = _carbon
    c.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
    c.TISGetInputSourceProperty.restype = ctypes.c_void_p
    c.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _cf.CFDataGetBytePtr.restype = ctypes.c_void_p
    _cf.CFDataGetBytePtr.argtypes = _cf.CFRelease.argtypes = [ctypes.c_void_p]
    _cf.CFRelease.restype = None
    c.LMGetKbdType.restype = ctypes.c_uint8
    c.UCKeyTranslate.restype = ctypes.c_int32
    c.UCKeyTranslate.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32,
                                 ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
                                 ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_uint16)]
    source = c.TISCopyCurrentKeyboardLayoutInputSource()
    if not source:
        return
    try:
        data = c.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(c, "kTISPropertyUnicodeKeyLayoutData"))
        if not data:
            return
        table, kind, found = _cf.CFDataGetBytePtr(data), c.LMGetKbdType(), {}
        for shift, option in ((0, 0), (1, 0), (0, 1), (1, 1)):
            for code in range(51):
                if code in (36, 48, 49):
                    continue
                dead, size, text = ctypes.c_uint32(0), ctypes.c_ulong(0), (ctypes.c_uint16 * 4)()
                c.UCKeyTranslate(table, code, 0, shift * 2 | option * 8, kind, 1, ctypes.byref(dead), 4,
                                 ctypes.byref(size), text)
                if size.value == 1 and text[0] > 32:
                    found.setdefault(chr(text[0]), (code, bool(shift), bool(option)))
        if len(found) > 40:
            for ch, code in US.items():
                found.setdefault(ch, (code, False, False))  # a Russian or Greek keyboard still has a Cmd + C
            _layout.clear()
            _layout.update(found)
    finally:
        _cf.CFRelease(source)


def _codes(vk):
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        ch = chr(vk).lower()
        return (_layout.get(ch) or (US[ch],))[:1]
    return CODES.get(vk, ())


def is_down(vk):
    if vk == 1:
        return bool(Quartz.CGEventSourceButtonState(1, 0))
    if vk == 0x14:
        return False  # macOS reports whether capitals are on, not whether the key is down
    return any(Quartz.CGEventSourceKeyState(1, c) for c in _codes(vk))


_source = Quartz.CGEventSourceCreate(1)
if _source:
    Quartz.CGEventSourceSetLocalEventsSuppressionInterval(_source, 0.0)  # the person's own mouse and keys keep working


def _key(code, down, flags, text=None):
    e = Quartz.CGEventCreateKeyboardEvent(_source, code, down)
    # keep only the marks macOS itself puts on arrows and F-keys, not what the person happens to be holding
    own = Quartz.CGEventGetFlags(e) & (1 << 21 | 1 << 23) if text is None else 0
    Quartz.CGEventSetFlags(e, flags | own)
    if text is not None:
        Quartz.CGEventKeyboardSetUnicodeString(e, len(text.encode("utf-16-le")) // 2, text)
    Quartz.CGEventPost(0, e)


def press(combo):
    """'cmd+s', 'enter', 'cmd+tab'"""
    global pressed_at
    on_main(_read_layout)
    mods, main = [], []
    for p in [p.strip().lower() for p in combo.replace("++", "+plus").split("+")]:
        p = "+" if p == "plus" else p
        if KEYS.get(p) in FLAGS:
            mods.append(KEYS[p])
        elif p in KEYS:
            main.append(CODES[KEYS[p]][0])
        elif p in _layout:
            code, shift, option = _layout[p]
            mods += [m for m, on in ((0x10, shift), (0x12, option)) if on]
            main.append(code)
        else:
            raise ValueError(f"I don't know the key '{p}'")
    mods = list(dict.fromkeys(mods))
    with objc.autorelease_pool():
        flags = 0
        try:
            for m in mods:
                flags |= FLAGS[m]
                pressed_at = time.monotonic()
                _key(CODES[m][0], True, flags)
                time.sleep(0.01)
            for down in (True, False):
                for code in main if down else main[::-1]:
                    pressed_at = time.monotonic()
                    _key(code, down, flags)
                    time.sleep(0.02)
        finally:
            for m in reversed(mods):
                flags &= ~FLAGS[m]
                _key(CODES[m][0], False, flags)


def type_char(ch):
    if ch in "\n\t":
        press("enter" if ch == "\n" else "tab")
        return
    with objc.autorelease_pool():
        _key(0, True, 0, ch)
        _key(0, False, 0, ch)


# shortcuts that work in any app, and that the app in front doesn't get

class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventType(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("number", ctypes.c_uint32)]


def _four(text):
    return int.from_bytes(text.encode("ascii"), "big")


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_hotkeys = {}


@_HANDLER
def _on_hotkey(_, event, __):
    got = _HotKeyID()
    if _carbon.GetEventParameter(event, _four("----"), _four("hkid"), None, ctypes.sizeof(got), None,
                                 ctypes.byref(got)) == 0:
        events.append((None, 0x312, got.id, 0, 0))
    return 0


def _set_up_hotkeys():
    c, p = _carbon, ctypes.c_void_p
    c.GetApplicationEventTarget.restype = p
    c.GetEventParameter.argtypes = [p, ctypes.c_uint32, ctypes.c_uint32, p, ctypes.c_ulong, p, p]
    c.GetEventParameter.restype = ctypes.c_int32
    c.InstallEventHandler.argtypes = [p, _HANDLER, ctypes.c_ulong, ctypes.POINTER(_EventType), p, p]
    c.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, p, ctypes.c_uint32, p]
    c.RegisterEventHotKey.restype = ctypes.c_int32
    c.UnregisterEventHotKey.argtypes = [p]
    c.InstallEventHandler(c.GetApplicationEventTarget(), _on_hotkey, 1,
                          ctypes.byref(_EventType(_four("keyb"), 5)), None, None)


_set_up_hotkeys()
_read_layout()


def add_hotkey(hwnd, number, flags, vk):
    """flags: 1 Option, 2 Control, 4 Shift, 8 Command. False if macOS won't give it."""
    codes = _codes(vk)
    if not codes:
        return False
    drop_hotkey(hwnd, number)
    ref = ctypes.c_void_p()
    mods = sum(c for f, c in CARBON.items() if flags & f)
    if _carbon.RegisterEventHotKey(codes[0], mods, _HotKeyID(_four("Blom"), number),
                                   _carbon.GetApplicationEventTarget(), 0, ctypes.byref(ref)):
        return False
    _hotkeys[number] = ref
    return True


def drop_hotkey(hwnd, number):
    if ref := _hotkeys.pop(number, None):
        _carbon.UnregisterEventHotKey(ref)


# ---------------------------------------------------------------- mouse

BUTTONS = {"left": (0, 1, 2), "right": (1, 3, 4), "middle": (2, 25, 26)}  # number, and the events for down and up
_held = False  # Claude is dragging


def _where():
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return p.x, p.y


def cursor_pos():
    with objc.autorelease_pool():
        return from_points(*_where())


def _mouse(kind, at, button=0, clicks=0):
    e = Quartz.CGEventCreateMouseEvent(_source, kind, at, button)
    Quartz.CGEventSetFlags(e, 0)
    if clicks:
        Quartz.CGEventSetIntegerValueField(e, Quartz.kCGMouseEventClickState, clicks)
    Quartz.CGEventPost(0, e)


def place(x, y):
    """Moves the pointer. Returns where it is now."""
    with objc.autorelease_pool():
        at = to_points(x, y)
        Quartz.CGWarpMouseCursorPosition(at)
        Quartz.CGAssociateMouseAndMouseCursorPosition(True)  # or the person's mouse would be dead for a moment
        _mouse(6 if _held else 5, at)  # apps only notice the pointer when it is told to them
        end = time.monotonic() + 0.1
        while time.monotonic() < end:  # the move takes a moment, and mustn't look like the person's
            now = _where()
            if abs(now[0] - at[0]) + abs(now[1] - at[1]) < 1.5:
                break
            time.sleep(0.002)
        return from_points(*_where())


def click(button="left", count=1):
    number, down, up = BUTTONS[button]
    with objc.autorelease_pool():
        at = _where()
        for i in range(count):
            if i:
                time.sleep(0.07)
            _mouse(down, at, number, i + 1)
            time.sleep(0.03)
            _mouse(up, at, number, i + 1)


def hold_button(down):
    global _held
    with objc.autorelease_pool():
        _held = down
        _mouse(1 if down else 2, _where(), 0, 1)


def wheel(down):
    """One notch, which is three lines."""
    with objc.autorelease_pool():
        Quartz.CGEventPost(0, Quartz.CGEventCreateScrollWheelEvent2(_source, 1, 1, -3 if down else 3, 0, 0))


def parse_geometry(text):
    return tuple(map(int, re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", text).groups()))
