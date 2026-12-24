"""Opens Bloom, or brings it back if it is already open. The button in Claude runs this."""
import shlex
import subprocess
import sys
import time
from pathlib import Path

import link

ALONE = 0x01000000 | 0x00000008   # not tied to the program that started it, and without a console


def ask(what):
    try:
        return link.call(what)["ok"]
    except (RuntimeError, OSError, ValueError):
        return False


def start_on_windows(bloom):
    python = str(Path(sys.executable).with_name("pythonw.exe"))
    subprocess.Popen([python, bloom], creationflags=ALONE, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start_on_mac(bloom):
    """Through Bloom.app, so that macOS gives the permissions to Bloom and not to Claude or Terminal."""
    app = Path.home() / "Bloom" / "app"
    paths = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    # start.sh is what Bloom.app runs. It is written again each time, because an update puts Bloom in another folder.
    (app / "mac" / "start.sh").write_text(
        f"#!/bin/sh\nexport BLOOM_APP=1 PATH=\"$HOME/.local/bin:{paths}\"\n"
        f"exec {shlex.quote(sys.executable)} {shlex.quote(bloom)} >> {shlex.quote(str(app / 'bloom.log'))} 2>&1\n", "utf-8")
    subprocess.run(["/usr/bin/open", str(Path.home() / "Applications" / "Bloom.app")], check=False)


def main():
    if ask("show"):
        return 0
    bloom = str(Path(__file__).resolve().with_name("bloom.py"))
    start_on_mac(bloom) if sys.platform == "darwin" else start_on_windows(bloom)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        time.sleep(0.3)
        if ask("hello"):  # it opens as it was left: the bar, or minimised
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())