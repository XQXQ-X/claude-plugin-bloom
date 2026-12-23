# Bloom for Claude

Bloom gives Claude its own cursor on your Windows screen. This plugin opens it from Claude's Code tab, or brings it back
if it is minimised.

- **Button**: the Bloom flower just above the message box.
- **Command**: type `/bloom`.

Plugins can't add anything to Claude's sidebar, so the button can't sit next to your name. The flower beside the Windows
clock does the same job from anywhere.

It needs Windows, and Python with pillow, numpy, mss and sounddevice. It uses the `pythonw` on your PATH. To use another
one, put its full path in `app/python.txt`.
