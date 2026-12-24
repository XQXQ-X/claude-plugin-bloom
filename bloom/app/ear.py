"""Bloom's hearing. Records the microphone, notices when speech starts and stops, and writes it down on this PC.

It runs as its own process, so that listening never slows the cursor. It reads one JSON object per line
({"do": "start", "mic": null, "hold": false}, stop, cancel, mics) and writes one per line ({"kind": ..., "value": ...}).
Sound stays in memory and is dropped as soon as it has become text.
"""
import collections
import ctypes
import gc
import json
import os
import queue
import re
import sys
import threading
import time

import numpy as np

from setup_voice import LIB, MODEL, ready

MAC = sys.platform == "darwin"
RATE, BLOCK = 16000, 320            # 20 ms of sound at a time
SECOND = RATE // BLOCK              # blocks in a second
DEAD = -85                          # dB; a microphone that never gets louder than this is muted
IGNORE = re.compile(r"stereo mix|what u hear|virtual|cable|loopback", re.I)
# after one of these the sentence can't be over yet
DANGLING = set("a an the and or but so then to of in on at for from with into by my your his her their our this that "
               "these those is are was be because if when while as than which who whose like can could would should "
               "i i'm it's uh um please".split())
FILLER = re.compile(r"^(?:\W|\b(?:u+h+|u+m+|h?m+|mm+-?hm+|e+r+)\b)*$", re.I)


class Loudness:
    """Follows how loud the room is, and whether a voice stands out from it."""

    window = np.hanning(BLOCK)
    freqs = np.fft.rfftfreq(BLOCK, 1 / RATE)
    voice = (freqs > 200) & (freqs < 3800)

    def __init__(self):
        self.recent = collections.deque(maxlen=4 * SECOND)
        self.hits = collections.deque(maxlen=8)
        self.floor, self.high, self.top, self.level = -60.0, -40.0, -120.0, 0.0
        self.count = self.awake = 0

    def push(self, block):
        """Returns whether someone seems to be speaking."""
        self.top = max(self.top, 10 * np.log10(float(np.mean(block * block)) + 1e-12))
        power = np.abs(np.fft.rfft(block * self.window)[self.voice]) ** 2
        db = 10 * np.log10(float(power.sum()) / (BLOCK * BLOCK / 8) + 1e-12)
        self.count += 1
        if db < -100 and self.count < SECOND:
            return False  # a microphone that is still waking up sends nothing at all; that isn't how quiet the room is
        self.awake += 1
        if self.awake < 10:
            return False  # and then it pops
        db = max(db, -85.0)
        self.recent.append(db)
        if self.count % 5 == 0 or len(self.recent) < 10:
            self.floor, self.high = np.percentile(self.recent, (10, 98)).tolist()
        # the meter fits itself to the voice, so that a quiet one fills it too
        reach = (db - self.floor - 5) / max(18.0, self.high - self.floor - 5)
        self.level = max(0.0, min(1.0, reach)) ** 1.3
        self.hits.append(db > max(self.floor + 7, self.high - 24))  # small noises after a voice are not the voice
        return sum(self.hits) >= 4

    def clarity(self):
        """How well this microphone hears the voice: how far it stands out, less if it is hardly picked up at all."""
        return self.high - self.floor - 2 * max(0.0, -50 - self.high)


class Segment:
    """A stretch of speech that is written down as one piece."""

    def __init__(self, start, blocks=()):
        self.start, self.blocks = start, list(blocks)
        self.text, self.closed = "", False
        self.covered = self.asked = self.last_word = start  # counted in blocks since the microphone opened

    @property
    def end(self):
        return self.start + len(self.blocks)


class Writer(threading.Thread):
    """Turns sound into text, one job at a time."""

    def __init__(self, inbox):
        super().__init__(daemon=True)
        self.inbox, self.jobs = inbox, queue.SimpleQueue()
        self.cost = 0.4
        self.start()

    def load(self):
        sys.path.insert(0, str(LIB))
        import sherpa_onnx
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(MODEL / "encoder.int8.onnx"), decoder=str(MODEL / "decoder.int8.onnx"),
            joiner=str(MODEL / "joiner.int8.onnx"), tokens=str(MODEL / "tokens.txt"),
            num_threads=max(2, min(8, (os.cpu_count() or 4) // 2)), model_type="nemo_transducer")

    def run(self):
        engine = None
        self.jobs.put(None)  # load straight away, so that the first words don't wait
        while True:
            try:
                job = self.jobs.get(timeout=3600)
            except queue.Empty:
                engine = None  # unused for an hour: give the memory back
                gc.collect()
                job = self.jobs.get()
            try:
                engine = engine or self.load()
                if job:
                    self.inbox.put(("wrote", self.write(engine, *job)))
            except Exception as e:
                self.inbox.put(("error", f"The speech engine failed: {e}"))

    def write(self, engine, segment, blocks, end):
        t = time.monotonic()
        sound = np.concatenate(blocks)
        sound = sound - sound.mean()
        sound = sound * min(200, 0.5 / max(1e-5, float(np.percentile(np.abs(sound), 99.9))))  # quiet voices too
        stream = engine.create_stream()
        stream.accept_waveform(RATE, np.concatenate([np.clip(sound, -1, 1), np.zeros(RATE // 2, np.float32)])
                               .astype(np.float32))
        engine.decode_stream(stream)
        text = stream.result.text.strip()
        times = [t for t, w in zip(stream.result.timestamps, stream.result.tokens) if any(c.isalnum() for c in w)]
        if FILLER.match(text):
            text = ""
        start = end - len(blocks)
        last = min(end, start + round((times[-1] + 0.12) * SECOND)) if text and times else start
        self.cost = 0.5 * self.cost + 0.5 * (time.monotonic() - t)
        return segment, end, text, last


class Source:
    """One open microphone."""

    def __init__(self, index, name, inbox):
        import sounddevice as sd
        self.name, self.loud = name, Loudness()
        self.blocks = collections.deque(maxlen=5 * SECOND)
        self.stream = sd.InputStream(
            device=index, samplerate=RATE, channels=1, blocksize=BLOCK, dtype="float32",
            extra_settings=None if MAC else sd.WasapiSettings(auto_convert=True),
            callback=lambda data, n, when, flags: inbox.put(("sound", (self, data[:, 0].copy()))))
        self.stream.start()

    def close(self):
        self.stream.close()


def microphones():
    """[(index, name)], the system's default first."""
    import sounddevice as sd
    sd._terminate()  # looks again, so that a microphone plugged in later is found
    sd._initialize()
    api = next(a for a in sd.query_hostapis() if ("Core Audio" if MAC else "WASAPI") in a["name"])
    found = [(i, sd.query_devices(i)["name"]) for i in api["devices"] if sd.query_devices(i)["max_input_channels"]]
    found = [(i, n) for i, n in found if not IGNORE.search(n)]
    return sorted(found, key=lambda m: m[0] != api["default_input_device"])


def patience(text):
    """Seconds of silence that mean the person is done."""
    words = re.findall(r"[\w']+", text.lower())
    if not words or words[-1] in DANGLING:
        return 1.6
    return 1.0 if len(words) < 3 else 0.7


class Ear:
    def __init__(self, emit):
        self.emit, self.inbox = emit, queue.SimpleQueue()
        self.writer = Writer(self.inbox)
        self.busy = False     # the writer has a job
        self.sources, self.reset = [], None
        self.active = False
        self.hold = False     # a key is being held, so the person says when they are done, not the silence
        self.clear()

    def clear(self):
        self.src = None       # the microphone in use, once one has been chosen
        self.onset = None     # when the first voice was noticed
        self.segments = []
        self.clock = 0        # blocks since the microphone was chosen
        self.voice_at = 0     # when a voice last stood out
        self.paused_at = 0    # when the person last seemed to have finished
        self.speaking = False
        self.finishing = False
        self.held = self.told = False
        self.began = time.monotonic()

    # -- commands
    def start(self, mic=None, hold=False):
        self.close()
        self.clear()
        self.hold = hold
        self.writer.jobs.put(None)  # wakes the engine if it was put away, while the person starts talking
        mics = microphones()
        self.emit("mics", [n for _, n in mics])
        names = [n for _, n in mics]
        if mic in names:
            mics = [m for m in mics if m[1] == mic]
        else:  # all of them, but opening a Bluetooth headset's microphone would spoil its sound
            # (on a Mac only the default one: others can be AirPods, or an iPhone that would light up)
            mics = mics[:1] if MAC else [m for i, m in enumerate(mics) if i == 0 or "hands-free" not in m[1].lower()][:4]
        for index, name in mics:
            try:
                self.sources.append(Source(index, name, self.inbox))
            except Exception as e:  # in use by another app, or blocked in Windows' settings
                print(f"{name}: {e}", file=sys.stderr, flush=True)
        if not self.sources:
            self.emit("error", "No microphone could be opened.")
            return
        self.active = True
        self.emit("listening", self.sources[0].name if len(self.sources) == 1 else None)

    def close(self):
        for s in self.sources:
            s.close()
        self.sources = []
        self.active = False

    def stop(self):
        """The microphone goes off at once; the last words are still written down."""
        if self.hold and not self.src and any(s.blocks for s in self.sources):
            self.pick()  # a word so short that no microphone had been chosen yet
        self.close()
        self.finishing = True
        if self.up_to_date() if self.hold else self.paused():
            self.done()  # nothing was said since, so the words stay as they were shown
            return
        if self.segments:
            self.segments[-1].closed = True
        self.work()

    # -- choosing a microphone
    def choose(self):
        """Every microphone listens until a voice is heard. The one it stands out most in is used."""
        if len(self.sources) > 1:
            if not self.onset:
                if any(sum(s.loud.hits) >= 4 for s in self.sources):
                    self.onset = time.monotonic()
                return
            if time.monotonic() - self.onset < 0.4:
                return
        self.pick()

    def pick(self):
        best = max(self.sources, key=lambda s: s.loud.clarity())
        if len(self.sources) > 1:
            print(time.strftime("%H:%M:%S"), "using", best.name, {s.name: round(s.loud.clarity()) for s in self.sources},
                  file=sys.stderr, flush=True)
        self.src = best
        self.segments = [Segment(0, best.blocks)]  # including what was said before this moment
        self.clock = self.voice_at = len(best.blocks)
        best.blocks.clear()
        self.emit("listening", best.name)

    def only(self, source):
        for s in self.sources:
            if s is not source:
                s.close()
        self.sources = [source]

    # -- sound
    def sound(self, source, block):
        if source not in self.sources:
            return
        voice = source.loud.push(block)
        if source.loud.count % 2 == 0 and source is (self.src or max(self.sources, key=lambda s: s.loud.level)):
            self.emit("level", round(source.loud.level, 2))
        if source is not self.src:
            source.blocks.append(block)
            if not self.src:
                self.choose()
        else:
            self.segments[-1].blocks.append(block)
            self.clock += 1
            if voice:
                if self.clock - self.voice_at > 0.3 * SECOND and self.paused() and not self.held:
                    self.held = True
                    self.emit("hold")  # they may be adding something
                self.voice_at = self.clock
            self.work()
        if not self.told and time.monotonic() - self.began > 2.5 and all(s.loud.top <= DEAD for s in self.sources):
            self.told = True
            self.emit("silent", self.sources[0].name)
        if time.monotonic() - self.began > 12 and not self.text() and not self.hold:
            self.close()
            self.emit("nothing")

    def text(self):
        return " ".join(s.text for s in self.segments if s.text)

    def up_to_date(self):
        """Whether everything said so far has been written down."""
        late = any(s.closed and s.covered < s.end for s in self.segments)
        return bool(self.text()) and not late and self.segments[-1].covered >= self.voice_at + 0.3 * SECOND \
            and self.segments[-1].end - self.segments[-1].covered < SECOND

    def paused(self):
        return bool(self.text()) and not self.speaking

    def work(self):
        """Decides what to write down next, and whether the person has finished."""
        if not self.segments:
            if self.finishing:
                self.done()
            return
        now = self.segments[-1]
        quiet = (self.clock - self.voice_at) / SECOND
        if self.active:
            self.tidy(now)
            if not self.segments:
                return
            now = self.segments[-1]
        if not self.busy:
            late = next((s for s in self.segments if s.closed and s.covered < s.end), None)
            gap = max(0.25, 0.5 * self.writer.cost) * SECOND
            # Soft words may not stand out from the room, so keep checking for a while whatever the volume. But when
            # it goes quiet, wait a moment: that check then covers the silence that ends the sentence.
            maybe = self.voice_at > now.asked or self.speaking or \
                (self.paused() and self.clock - self.paused_at < 3 * SECOND)
            settled = quiet < 0.2 or quiet >= 0.4
            talking = maybe and settled and now.end - now.asked >= gap
            ended = quiet >= 0.4 and self.voice_at > now.start and now.asked < self.voice_at + 0.35 * SECOND
            if late or (not now.closed and (talking or ended)):
                job = late or now
                job.asked = job.end
                self.busy = True
                self.writer.jobs.put((job, list(job.blocks), job.end))
        if self.finishing:
            if not self.busy and all(s.covered >= s.end for s in self.segments):
                self.done()
        elif self.speaking:
            wait, wordless = patience(self.text()), (now.covered - now.last_word) / SECOND
            if self.voice_at <= now.start:
                wordless = quiet  # nothing at all was said since the last piece ended, so there is nothing to write down
            # done when it has been quiet and no late words turned up, or, in a noisy room, when there are no more words
            if (quiet >= wait and wordless >= min(wait - 0.3, 1.5)) or wordless >= wait:
                self.speaking = self.held = False
                self.paused_at = self.clock
                self.emit("text", {"text": self.text(), "speaking": False})

    def tidy(self, now):
        size = len(now.blocks)
        if not now.text and size > 4 * SECOND and now.covered > now.start + 2 * SECOND:
            if len(self.sources) > 1:  # only noise so far, so the choice of microphone meant nothing
                self.src.blocks.extend(now.blocks)
                self.src = self.onset = None
                self.segments = []
                return
            cut = size - 2 * SECOND
            now.blocks = now.blocks[cut:]
            now.start += cut
        elif size > 10 * SECOND:
            # long speech: cut it at its quietest moment, so that each piece stays quick to write down
            loud = [float(np.mean(b * b)) for b in now.blocks[-6 * SECOND:-SECOND]]
            smooth = np.convolve(loud, np.ones(9) / 9, "same")
            cut = size - 6 * SECOND + int(np.argmin(smooth))
            after = Segment(now.start + cut, now.blocks[cut:])
            now.blocks = now.blocks[:cut]
            now.closed, now.covered = True, now.start  # write the first piece once more, by itself
            self.segments.append(after)
        elif size > 7 * SECOND and now.text[-1:] in tuple(".?!") and now.covered >= self.voice_at + 0.4 * SECOND:
            # the end of a sentence: start a new piece
            now.closed = True
            now.covered = now.end
            keep = SECOND // 5
            self.segments.append(Segment(now.end - keep, now.blocks[-keep:]))

    def wrote(self, segment, end, text, last):
        self.busy = False
        if segment in self.segments:
            if segment.closed and end > segment.end:
                pass  # it was cut while this was being written; it will be written again
            else:
                news = text != segment.text and (last > segment.last_word + 0.15 * SECOND or not segment.text)
                better = self.speaking or self.finishing or segment.closed
                segment.covered = max(segment.covered, end)
                if text and (news or better) or (segment.closed and not text):
                    segment.text, segment.last_word = text, max(last, segment.start)
                    if text and len(self.sources) > 1:
                        self.only(self.src)
                    if news and not self.finishing:
                        self.speaking = True
                    if self.speaking and self.active:
                        self.emit("text", {"text": self.text(), "speaking": True})
        if self.active or self.finishing:
            self.work()

    def done(self):
        text = self.text()
        self.clear()
        self.emit("done", text)

    # -- the loop
    def run(self):
        while True:
            kind, value = self.inbox.get()
            try:
                if kind == "sound":
                    self.sound(*value)
                elif kind == "wrote":
                    self.wrote(*value)
                elif kind == "error":
                    self.busy = False
                    self.close()
                    self.clear()
                    self.emit("error", value)
                elif kind == "do":
                    todo = value["do"]
                    if todo == "start":
                        self.start(value.get("mic"), value.get("hold", False))
                    elif todo == "stop":
                        self.stop()
                    elif todo == "cancel":
                        self.close()
                        self.clear()
                        self.emit("done", "")
                    elif todo == "mics" and not self.active:
                        self.emit("mics", [n for _, n in microphones()])
                elif kind == "bye":
                    return
            except Exception as e:
                self.close()
                self.clear()
                self.emit("error", f"{type(e).__name__}: {e}")


def main():
    def emit(kind, value=None):
        sys.stdout.write(json.dumps({"kind": kind, "value": value}) + "\n")
        sys.stdout.flush()

    def listen_for_orders():
        for line in sys.stdin:
            ear.inbox.put(("do", json.loads(line)))
        ear.inbox.put(("bye", None))  # Bloom has closed

    if not ready():
        emit("error", "The speech engine isn't downloaded yet. Run setup_voice.py once.")
        return
    if not MAC:  # as important as other apps, so that the words come quickly
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x20)
    ear = Ear(emit)
    threading.Thread(target=listen_for_orders, daemon=True).start()
    emit("mics", [n for _, n in microphones()])
    ear.run()


if __name__ == "__main__":
    main()
