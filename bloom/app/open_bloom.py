"""Opens Bloom, or brings it back if it is already open. The button in Claude runs this."""
import subprocess
import sys
import time
from pathlib import Path

import link

ALONE = 0x01000000 | 0x00000008   # not tied to the program that started it, and without a console


def show():
    try:
        return link.call("show")["ok"]
    except (RuntimeError, OSError, ValueError):
        return False


def main():
    if show():
        return 0
    python = str(Path(sys.executable).with_name("pythonw.exe"))
    subprocess.Popen([python, str(Path(__file__).with_name("bloom.py"))], creationflags=ALONE, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        time.sleep(0.3)
        if show():
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())