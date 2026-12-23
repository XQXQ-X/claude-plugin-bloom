"""Downloads Bloom's speech engine once (about 683 MB) into Bloom's own folder. Run it by hand on a new computer:

    python setup_voice.py
"""
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

HOME = Path.home() / "Bloom" / "app" / "speech"
LIB, MODEL = HOME / "lib", HOME / "parakeet-v2"
REPO = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
ENGINE = "sherpa-onnx==2.0.4"


def ready():
    return (LIB / "sherpa_onnx").is_dir() and all((MODEL / f).exists() for f in FILES)


def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "python"}), timeout=60)


def main():
    LIB.mkdir(parents=True, exist_ok=True)
    MODEL.mkdir(parents=True, exist_ok=True)
    if not (LIB / "sherpa_onnx").is_dir():
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "--only-binary", ":all:", "--target", str(LIB), ENGINE], check=True)
        print("engine installed", flush=True)
    listing = {f["path"]: f for f in json.load(fetch(f"https://huggingface.co/api/models/{REPO}/tree/main"))}
    for name in FILES:
        target, want = MODEL / name, listing[name]
        if target.exists():
            continue
        part, seen, digest = target.with_suffix(".part"), 0, hashlib.sha256()
        with fetch(f"https://huggingface.co/{REPO}/resolve/main/{name}") as src, open(part, "wb") as out:
            while block := src.read(1 << 20):
                out.write(block)
                digest.update(block)
                seen += len(block)
        # big files carry a checksum in the listing
        good = want.get("lfs", {}).get("oid")
        if seen != want["size"] or (good and digest.hexdigest() != good):
            part.unlink()
            raise SystemExit(f"{name} didn't download correctly. Run this again.")
        part.replace(target)
        print(f"{name}: {seen / 1e6:.1f} MB, {'checksum matches' if good else 'size matches'}", flush=True)
    print("ready", flush=True)


if __name__ == "__main__":
    main()
