"""Picks the parts that differ between Windows and Mac. Everything else asks here, and is the same on both.

win: windows, mouse, keyboard and screens. It is called win on a Mac too; mac.py offers the same functions as win.py.
"""
import sys
from pathlib import Path

MAC = sys.platform == "darwin"
if MAC:
    import mac as win
    HIDDEN = {}
else:
    import win
    HIDDEN = {"creationflags": 0x08000000}  # without a console window

__all__ = ["HIDDEN", "MAC", "python", "win"]


def python():
    """The Python that runs Bloom's helpers."""
    if MAC:
        return sys.executable
    return str(Path(sys.executable).with_name("python.exe"))
