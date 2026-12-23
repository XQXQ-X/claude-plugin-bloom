# Bloom

Bloom is a small Windows app that gives Claude its own cursor on your screen. You say or type what you want, and Claude looks at the screen, then clicks, types and scrolls to do it. You can watch the cursor move and read captions beside it.

This plugin opens Bloom from Claude Code, or brings it back if it is minimised.

## What you need

- Windows
- Claude Code
- Python, with `pythonw` on your PATH
- Four Python packages:

```
pip install pillow numpy mss sounddevice
```

## Download

In Claude Code, run these two commands:

```
/plugin marketplace add XQXQ-X/claude-plugin-bloom
/plugin install bloom@bloom-on-this-pc
```

If you only want the files, click the green **Code** button at the top of this page, then **Download ZIP**.

## Open it

- **Command**: type `/bloom`.
- **Button**: click the Bloom flower just above the message box in Claude's Code tab.

## Talk to it

To talk instead of typing, download Bloom's speech engine once. It is about 683 MB. Get the files with **Download ZIP**, open a terminal in the `bloom/app` folder and run:

```
python setup_voice.py
```

## Good to know

Bloom lets Claude see your screen and use your mouse and keyboard. Close anything private first, and keep an eye on what it does.
