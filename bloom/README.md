# Bloom for Claude

Bloom gives Claude its own cursor on your screen, on Windows and Mac. This plugin opens it from Claude's Code tab, or
brings it back if it is minimised.

- **Button**: the Bloom character just above the message box.
- **Command**: type `/bloom`.

Plugins can't add anything to Claude's sidebar, so the button can't sit next to your name. The character beside the Windows
clock, or in the Mac's menu bar, does the same job from anywhere.

**Windows**: it needs Python with pillow, numpy, mss and sounddevice. It uses the `pythonw` on your PATH. To use another
one, put its full path in `app/python.txt`.

**Mac**: it needs macOS 13 or later, Python 3.12 or later, and Apple's Command Line Tools. The first `/bloom` opens a
Terminal window that sets up the rest.
