"""Mac only: stands in for the few parts of tkinter that Bloom uses, made with the Mac's own text box, menus and timers.

tkinter and Mac windows both want to run the main loop. With this there is only one loop, the Mac's own, and the text box
can take the keyboard without bringing Bloom in front of the app being used.
"""
import os

import AppKit
import objc

import mac


class TclError(Exception):
    pass


# what tkinter calls the keys that the model panel listens to, by their number on a Mac
NAMES = {126: "Up", 125: "Down", 123: "Left", 124: "Right", 115: "Home", 119: "End", 48: "Tab", 36: "Return", 76: "KP_Enter",
         49: "space", 53: "Escape"}


class Event:
    def __init__(self, char="", code=None, shift=False):
        self.keysym, self.state = NAMES.get(code, char), int(shift)
        self.char = "" if char and "\uf700" <= char <= "\uf8ff" else char  # arrows and the like come as private characters


def colour(text):
    r, g, b = (int(text[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


class BloomTimer(AppKit.NSObject):
    fn = None

    def fire_(self, timer):
        with objc.autorelease_pool():  # or pictures would pile up until the next click or key
            self.fn()


class BloomBox(AppKit.NSPanel):
    """The window around the text box."""
    tk = None

    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return False

    def constrainFrameRect_toScreen_(self, rect, screen):
        return rect

    def becomeKeyWindow(self):
        objc.super(BloomBox, self).becomeKeyWindow()
        mac.typing_in = self.tk.hwnd
        self.tk.entry.fire("<FocusIn>")

    def resignKeyWindow(self):
        objc.super(BloomBox, self).resignKeyWindow()
        mac.typing_in = None
        self.tk.entry.fire("<FocusOut>")

    def sendEvent_(self, event):
        if event.type() == 10:  # a key went down
            if self.tk.swallow(Event(event.characters() or "", event.keyCode(), event.modifierFlags() & 1 << 17)):
                return
            if not event.modifierFlags() & (1 << 20 | 1 << 18) and event.keyCode() not in (36, 76):
                self.tk.entry.fire("<Key>", Event(event.characters() or ""))
        elif event.type() == 1:
            self.tk.entry.fire("<Button-1>")
        objc.super(BloomBox, self).sendEvent_(event)

    def performKeyEquivalent_(self, event):
        """Copy, paste and so on. They normally come from an app's menu, and Bloom has none."""
        if self.tk.swallow():
            return True
        flags = event.modifierFlags()
        if flags & 1 << 20 and not flags & (1 << 18 | 1 << 19):
            key = (event.charactersIgnoringModifiers() or "").lower()
            do = {"c": "copy:", "v": "paste:", "x": "cut:", "a": "selectAll:",
                  "z": "redo:" if flags & 1 << 17 else "undo:"}.get(key)
            if do:
                return bool(mac.nsapp.sendAction_to_from_(do, None, self))
        return objc.super(BloomBox, self).performKeyEquivalent_(event)


class BloomFieldHelper(AppKit.NSObject):
    entry = None

    def control_textView_doCommandBySelector_(self, control, view, command):
        if command in ("insertNewline:", b"insertNewline:"):
            self.entry.fire("<Return>")
            return True
        return False


class Tk:
    def __init__(self):
        self.alpha, self.passing, self.shown, self.gone = 1.0, False, False, False
        self.entry, self.timers, self.classes = None, set(), {}
        self.panel = BloomBox.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, 100, 30), mac.NONACTIVATING, 2, False)
        self.panel.tk = self
        mac.set_up_panel(self.panel, 26)
        self.hwnd = mac.register(self)

    # -- the window
    def title(self, text):
        self.panel.setTitle_(text)

    def overrideredirect(self, on):
        pass

    def protocol(self, name, fn):
        pass

    def configure(self, bg):
        self.panel.setBackgroundColor_(colour(bg))

    def attributes(self, *pairs):
        for name, value in zip(pairs[::2], pairs[1::2]):
            if name == "-alpha":
                self.alpha = value
                self.panel.setAlphaValue_(value)
                self._clicks()

    def pass_clicks(self, on):
        """Also called from other threads."""
        self.passing = on
        mac.on_main(self._clicks)

    def _clicks(self):
        self.panel.setIgnoresMouseEvents_(self.passing or self.alpha < 0.05)

    def update(self):
        self.deiconify()

    def wm_frame(self):
        return format(self.hwnd, "x")

    def geometry(self, text):
        wd, h, x, y = mac.parse_geometry(text)
        pw, ph = mac.to_points(wd, h)
        self.panel.setContentSize_(AppKit.NSMakeSize(pw, ph))
        mac.place_panel(self.panel, x, y)
        self.entry.fit(pw, ph)

    def deiconify(self):
        self.shown = True
        self.panel.orderFrontRegardless()

    def withdraw(self):
        self.shown = False
        self.panel.orderOut_(None)

    def let_go(self):
        """Gives the keyboard back to the app in front. A window only lets go when it is taken away for a moment."""
        self.panel.orderOut_(None)
        if self.shown:
            self.panel.orderFrontRegardless()

    def focus_force(self):
        if self.shown:
            self.panel.makeKeyAndOrderFront_(None)

    def focus_set(self):
        self.panel.makeFirstResponder_(None)

    # -- keys that do nothing for a moment
    def bind_class(self, name, event, fn):
        self.classes[name] = fn

    def swallow(self, event=None):
        return any(self.classes[n](event or Event()) == "break" for n in self.entry.tags if n in self.classes)

    # -- time
    def after(self, ms, fn):
        if self.gone:
            return
        target = BloomTimer.alloc().init()

        def run():
            self.timers.discard(target)
            if not self.gone:
                fn()
        target.fn = run
        self.timers.add(target)
        timer = AppKit.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
            ms / 1000, target, "fire:", None, False)
        # "common" includes the time that a menu is open, so Claude's cursor keeps moving then
        AppKit.NSRunLoop.mainRunLoop().addTimer_forMode_(timer, AppKit.NSRunLoopCommonModes)

    def _watch_starter(self):
        """Bloom.app started this program and has its permissions. When macOS quits Bloom.app, this goes too."""
        if os.getppid() == 1:
            self.destroy()
        self.after(500, self._watch_starter)

    def mainloop(self):
        if os.environ.get("BLOOM_APP"):
            self._watch_starter()
        mac.nsapp.run()

    def destroy(self):
        if self.gone:
            return
        self.gone = True
        self.panel.orderOut_(None)
        mac.nsapp.stop_(None)
        # the loop only notices when something else happens
        mac.nsapp.postEvent_atStart_(
            AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                15, AppKit.NSMakePoint(0, 0), 0, 0, 0, None, 0, 0, 0), True)


class Entry:
    def __init__(self, root, font=None, bg=None, fg=None, insertbackground=None, **_):
        self.root, root.entry = root, self
        self.bound, self.tags = {}, ("Entry",)
        self.caret = colour(insertbackground)
        self.field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 100, 24))
        f = self.field
        f.setBordered_(False)
        f.setBezeled_(False)
        f.setDrawsBackground_(False)
        f.setFocusRingType_(1)  # none
        f.setFont_(AppKit.NSFont.systemFontOfSize_(-font[1] / mac.S))
        cell = f.cell()
        cell.setUsesSingleLineMode_(True)
        cell.setWraps_(False)
        cell.setScrollable_(True)
        self.helper = BloomFieldHelper.alloc().init()
        self.helper.entry = self
        f.setDelegate_(self.helper)
        self.configure(fg=fg)
        root.panel.contentView().addSubview_(f)

    def pack(self, **_):
        pass

    def fit(self, wide, tall):
        """A Mac text box writes at its top, so it is centred by hand."""
        h = self.field.cell().cellSize().height
        self.field.setFrame_(AppKit.NSMakeRect(0, (tall - h) / 2, wide, h))

    # -- what happens to it
    def bind(self, event, fn):
        self.bound[event] = fn

    def bindtags(self, tags=None):
        if tags is not None:
            self.tags = tags
        return self.tags

    def fire(self, name, event=None):
        if name in self.bound:
            self.bound[name](event or Event())

    # -- the text
    def _editor(self):
        """The part that does the typing; it only exists while the box has the keyboard."""
        return self.field.currentEditor()

    def get(self):
        editor = self._editor()
        return str(editor.string() if editor else self.field.stringValue())

    def _set(self, text):
        editor = self._editor()
        if editor:
            editor.setString_(text)
        self.field.setStringValue_(text)

    def delete(self, first, last):
        self._set("")  # Bloom only ever clears all of it

    def insert(self, at, text):
        self._set(text)

    def configure(self, fg):
        self.fg = colour(fg)
        self.field.setTextColor_(self.fg)
        if editor := self._editor():
            editor.setTextColor_(self.fg)

    def xview_moveto(self, part):
        if editor := self._editor():
            at = AppKit.NSMakeRange(len(self.get().encode("utf-16-le")) // 2 if part else 0, 0)
            editor.setSelectedRange_(at)
            editor.scrollRangeToVisible_(at)

    def select_range(self, first, last):
        self.field.selectText_(None)

    def focus_set(self):
        if not self._editor():
            self.root.panel.makeFirstResponder_(self.field)
        if editor := self._editor():
            editor.setInsertionPointColor_(self.caret)
            editor.setTextColor_(self.fg)
        self.xview_moveto(1)


class StringVar:
    def __init__(self):
        self.value = ""

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class BloomMenuTarget(AppKit.NSObject):
    fn = None

    def chosen_(self, sender):
        self.fn()


class Menu:
    def __init__(self, parent=None, tearoff=0):
        self.root = parent.root if isinstance(parent, Menu) else parent
        self.menu = AppKit.NSMenu.alloc().initWithTitle_("Bloom")
        self.menu.setAutoenablesItems_(False)
        self.targets, self.radios = [], []

    def _add(self, label, fn=None):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(label, "chosen:" if fn else None, "")
        if fn:
            target = BloomMenuTarget.alloc().init()
            # once the menu has closed, so that nothing waits for it
            target.fn = lambda: self.root.after(1, fn)
            item.setTarget_(target)
            self.targets.append(target)
        self.menu.addItem_(item)
        return item

    def add_command(self, label, command):
        self._add(label, command)

    def add_cascade(self, label, menu):
        self._add(label).setSubmenu_(menu.menu)

    def add_separator(self):
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())

    def add_radiobutton(self, label, value, variable, command):
        def choose():
            variable.set(value)
            command()
        self._add(label, choose).setState_(1 if variable.get() == value else 0)

    def delete(self, first, last):
        self.menu.removeAllItems()
        self.targets.clear()

    def entryconfigure(self, number, label):
        self.menu.itemAtIndex_(number).setTitle_(label)

    def tk_popup(self, x, y):
        px, py = mac.to_points(x, y)
        at = AppKit.NSMakePoint(px, mac._main_height() - py)
        # a menu keeps its caller waiting until it closes; from a timer of its own, the rest of Bloom carries on
        self.root.after(1, lambda: self.menu.popUpMenuPositioningItem_atLocation_inView_(None, at, None))
