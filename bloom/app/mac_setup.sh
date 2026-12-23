#!/bin/bash
# Sets Bloom up on a Mac, and opens it. Everything goes into ~/Bloom, except the app itself: ~/Applications/Bloom.app
#
#   mac_setup.sh          sets everything up, step by step, in this window
#   mac_setup.sh open     what the button in Claude runs: opens Bloom, or a Terminal window that sets it up first (exit 3)
#   mac_setup.sh voice    downloads the speech engine
#
# Bloom.app is a tiny program that starts Bloom's Python. macOS gives its permissions to Bloom.app, so they aren't given to
# Terminal or Claude. Changing Bloom.app would make macOS forget them, so it is only built once.

here="$(cd "$(dirname "$0")" && pwd)"
home="$HOME/Bloom/app/mac"
python="$home/venv/bin/python"
bundle="$HOME/Applications/Bloom.app"
program="$bundle/Contents/MacOS/Bloom"

ready() { [ -f "$home/ready-1" ] && [ -x "$python" ] && [ -x "$program" ]; }

if [ "$1" = "open" ]; then
    if ready; then exec "$python" "$here/open_bloom.py"; fi
    mkdir -p "$home"
    # a double-clickable copy: Terminal only opens files that are marked as programs
    printf '#!/bin/bash\nexec /bin/bash %q\n' "$here/mac_setup.sh" > "$home/setup.command"
    chmod +x "$home/setup.command"
    /usr/bin/open -a Terminal "$home/setup.command" || exit 1
    exit 3
fi

stop() { printf '\n%s\n' "$*"; exit 1; }

if [ "$1" = "voice" ]; then
    [ -x "$python" ] || stop "Set Bloom up first: type /bloom in Claude."
    exec "$python" "$here/setup_voice.py"
fi

echo "Setting up Bloom. This takes a few minutes, once."

# 1. macOS
major="$(sw_vers -productVersion | cut -d. -f1)"
[ "$major" -ge 13 ] || stop "Bloom needs macOS 13 or later. This Mac has $(sw_vers -productVersion)."

# 2. Python
found=""
for v in 3.13 3.14 3.12 3.15; do
    for p in "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v"; do
        if [ -z "$found" ] && "$p" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then found="$p"; fi
    done
done
[ -n "$found" ] || stop "Bloom needs Python. Install Python 3.13 from https://www.python.org/downloads/macos/ then type /bloom in Claude again."
echo "1 of 3: Python found ($("$found" -V 2>&1), $(uname -m))"

# 3. the parts Bloom is made with
mkdir -p "$home" "$HOME/Applications"
rm -f "$home"/ready-*
if ! "$python" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
    rm -rf "$home/venv"
    "$found" -m venv "$home/venv" || stop "Python couldn't make a place for Bloom's parts."
fi
"$python" -m pip install --quiet --disable-pip-version-check --only-binary :all: -r "$here/mac_requirements.txt" \
    || stop "Bloom's parts didn't download. Check the internet connection, then type /bloom in Claude again."
"$python" -c 'import AppKit, AVFoundation, Quartz, ScreenCaptureKit, PIL, numpy, sounddevice' \
    || stop "Bloom's parts were installed but don't work. The lines above say why."
echo "2 of 3: parts installed"

# 4. Bloom.app
if [ ! -x "$program" ]; then
    xcode-select -p >/dev/null 2>&1 || { xcode-select --install 2>/dev/null
        stop "macOS is asking to install its Command Line Tools. Say yes, wait for it to finish, then type /bloom in Claude again."; }
    build="$(mktemp -d)"
    mkdir -p "$build/Bloom.app/Contents/MacOS" "$build/Bloom.app/Contents/Resources"
    cp "$here/mac_info.plist" "$build/Bloom.app/Contents/Info.plist"
    cc -O2 -o "$build/Bloom.app/Contents/MacOS/Bloom" "$here/mac_launcher.c" || stop "Bloom.app couldn't be built. The lines above say why."
    if "$python" -c 'import sys; from PIL import Image; i = Image.open(sys.argv[1]).convert("RGBA"); i = i.crop(i.getbbox()); i.resize((512, 512)).save(sys.argv[2])' \
        "$here/assets/bloom.webp" "$build/Bloom.png" 2>/dev/null; then
        sips -s format icns "$build/Bloom.png" --out "$build/Bloom.app/Contents/Resources/Bloom.icns" >/dev/null 2>&1
    fi
    codesign --force --sign - "$build/Bloom.app" || stop "Bloom.app couldn't be signed. The lines above say why."
    rm -rf "$bundle"
    mv "$build/Bloom.app" "$bundle" || stop "Bloom.app couldn't be put in $HOME/Applications."
    rm -rf "$build"
fi
touch "$home/ready-1"
echo "3 of 3: Bloom.app is in your Applications folder (the one in your home folder)"

# 5. talking
if [ ! -f "$HOME/Bloom/app/speech/parakeet-v2/tokens.txt" ]; then
    echo
    read -r -p "Do you want to talk to Bloom too? That downloads its speech engine, about 700 MB. [y/n] " answer
    case "$answer" in
        [yY]*) "$python" "$here/setup_voice.py" || echo "The speech engine didn't finish. Typing works; run this again later for talking." ;;
        *) echo "Fine. For talking later, run: bash \"$here/mac_setup.sh\" voice" ;;
    esac
fi

echo
"$python" "$here/open_bloom.py" || stop "Bloom was set up but didn't open. Send the file Bloom/app/bloom.log in your home folder."
echo "Bloom is open: look at the top of your screen. You can close this window."
