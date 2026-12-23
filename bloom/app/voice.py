"""The connection to Bloom's hearing (ear.py), which runs as its own process."""
import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

NO_WINDOW = 0x08000000


class Voice:
    """emit(kind, value) gets: mics, listening, level, text, hold, silent, nothing, done, error, closed."""

    def __init__(self, folder, emit):
        self.folder, self.emit = folder, emit
        self.proc = None
        self.lock = threading.Lock()
        self.words = queue.SimpleQueue()
        threading.Thread(target=self._write, daemon=True).start()

    def open(self):
        """Gets the helper ready, so that the button reacts at once. The microphone stays off."""
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            python = str(Path(sys.executable).with_name("python.exe"))
            with open(self.folder / "ear.log", "a", encoding="utf-8") as log:
                self.proc = subprocess.Popen([python, str(Path(__file__).with_name("ear.py"))],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            self.emit(event["kind"], event["value"])
        proc.wait()
        self.emit("closed", "")

    def tell(self, todo, **more):
        self.words.put({"do": todo, **more})

    def _write(self):
        """One writer, so that quick presses reach the helper in order."""
        while True:
            order = self.words.get()
            try:
                self.open()
                self.proc.stdin.write(json.dumps(order) + "\n")
                self.proc.stdin.flush()
            except OSError as e:
                self.emit("error", str(e))

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
