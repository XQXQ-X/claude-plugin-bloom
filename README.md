# Bloom

Bloom is a small app for Windows and Mac that gives Claude its own cursor on your screen. You say or type what you want, and Claude looks at the screen, then clicks, types and scrolls to do it. You can watch the cursor move and read captions beside it.

This plugin opens Bloom from Claude Code, or brings it back if it is minimised.

- [Install it on Windows](#windows)
- [Install it on a Mac](#mac)

## Windows

### What you need

- Windows 10 or 11
- [Claude Code](https://claude.com/claude-code) in the terminal
- [Git for Windows](https://git-scm.com/downloads/win), which Claude Code uses to download the plugin
- Python, with `pythonw` on your PATH
- Four Python packages:

```
pip install pillow numpy mss sounddevice
```

### Download

Open PowerShell and run these two commands:

```
claude plugin marketplace add XQXQ-X/claude-plugin-bloom
claude plugin install bloom@bloom-on-this-pc
```

Then start a new Claude Code session. If you have only just installed Git, open a new PowerShell window first. Run these in PowerShell rather than in the Claude desktop app, where `/plugin` commands only open Settings.

If you only want the files, click the green **Code** button at the top of this page, then **Download ZIP**.

### Open it

- **Command**: type `/bloom`.
- **Button**: click the Bloom character just above the message box in Claude's Code tab.

### Talk to it

To talk instead of typing, download Bloom's speech engine once. It is about 683 MB. Get the files with **Download ZIP**, open a terminal in the `bloom/app` folder and run:

```
python setup_voice.py
```

## Mac

The Mac version is new and hasn't been tried on a real Mac yet. [MAC-CHECKLIST.md](MAC-CHECKLIST.md) lists what to try and what to send back if something fails.

It needs macOS 13 (Ventura) or later, on Apple silicon or Intel. To see which you have, click the Apple menu, then **About This Mac**.

### 1. Install three things

1. **Python.** Download Python 3.13 from [python.org](https://www.python.org/downloads/macos/), open the file and click through the installer.
2. **Apple's Command Line Tools**, which include Git. Open **Terminal** (press Command + Space, type `Terminal`, press Return), paste this, press Return, and say yes to the window that opens. If it says they are already installed, carry on.

   ```
   xcode-select --install
   ```

3. **Claude Code.** Paste this into Terminal:

   ```
   curl -fsSL https://claude.ai/install.sh | bash
   ```

   Then close Terminal, open it again, type `claude`, press Return, and sign in with your own Claude account. Type `/exit` when you are done.

### 2. Add Bloom

Paste these into Terminal, one at a time:

```
claude plugin marketplace add XQXQ-X/claude-plugin-bloom
```

```
claude plugin install bloom@bloom-on-this-pc
```

### 3. Open it

Type `claude` in Terminal, press Return, then type `/bloom`. In the Claude desktop app you can also click the Bloom character just above the message box in the Code tab.

The first time, a Terminal window opens and sets Bloom up. This takes a few minutes. It asks whether you want to talk to Bloom as well, which downloads its speech engine (about 700 MB). Bloom then opens at the top of your screen.

After that, `/bloom` opens it straight away. So does **Bloom** in the Applications folder inside your home folder.

### 4. Say yes to the permissions

macOS asks before an app may see the screen or use the mouse. Bloom tells you which permission is missing, and **Open Settings** takes you to the right page. Turn on **Bloom** there.

| Permission | What it is for |
|---|---|
| Screen Recording | Claude sees your screen. Reopen Bloom afterwards; it offers to do that |
| Accessibility | Claude clicks and types |
| Microphone | You talk to Bloom. Only asked if you downloaded the speech engine |
| Input Monitoring | Bloom notices Esc and your talk key. Often not needed |

### What is different on a Mac

- Hold **right Option** to talk, instead of Right Ctrl. You can choose another key in the panel behind the model button.
- The character is in the menu bar at the top, not beside a clock at the bottom.
- If you press Esc to cancel while talking, the app in front notices Esc too.
- Claude opens apps with Spotlight (Command + Space) and uses Command shortcuts.
- F-keys such as F8 need the fn key on most Mac keyboards, so they make poor talk keys.
- Automatic microphone choice uses the Mac's default microphone, not whichever hears you best. You can pick another in the menu.
- macOS may ask again now and then whether Bloom may still see the screen.

### Remove it from a Mac

Quit Bloom from its menu bar icon, run `claude plugin uninstall bloom@bloom-on-this-pc`, then delete **Bloom** from the Applications folder inside your home folder. The `Bloom` folder in your home folder holds your conversations and the files Claude made; delete it if you don't want them.

## The model panel

Press the model button, or the Down arrow in the message box. Pick a model, then its version and how much effort it puts in.
The arrow keys and Tab move, Space chooses, Enter chooses and closes, and Esc or a click anywhere else closes it. It opens above the
bar when there is no room below.

## The pixel character

It shows what Bloom is really doing, on the bar, beside Bloom's cursor and while Bloom is minimised:

| It | While Bloom |
|---|---|
| Breathes and blinks | Waits for you |
| Cups a hand to its ear and leans in | Listens |
| Has a thought bubble, and now and then hits a button | Thinks, looks at the screen or reads files |
| Types on a tiny computer | Writes code, types, clicks or scrolls |
| Writes on paper | Answers you, writes text, or writes down what you said |

If animations are turned off in Windows or macOS, it stands still. The animations are drawn on your computer and use none of your Claude plan.

## Several agents at once

Ask for the number you want, such as "I want two agents working on this". Up to six Claudes then work at the same time.
Without that, Bloom stays one Claude with its one normal character.

- Each has its own cursor, its own captions beside it, and the same pixel character in a different hat: Top Hat, Blue Cap,
  Party Hat, Hard Hat, Green Beanie and Red Beret.
- There is only one real mouse and keyboard, so the agents take turns with them, and you always come first. Each works in its
  own window in its own part of the screen. It can't click in another agent's window, and it looks again if something changed.
- A row under the bar shows what each one is doing. Its round button stops that agent, and Stop all stops everyone. You can
  also say or type "stop the blue cap" or "stop everyone", press Esc twice, or use the bar's stop button.
- Every agent is a Claude of its own, so two agents use about twice as much of your plan.
- On a Mac, Bloom can only tell apps apart, not two windows of the same app, so give each agent a different app.

## The small character

Minimise Bloom and only its pixel character stays at the top of the screen, standing on a pill that says what Bloom is doing:
Listening, Thinking, Clicking, Typing and so on.

- Click the character or the pill to open Bloom again. Drag it to move it.
- The round stop button is there whenever there is something to stop. It stops the microphone, Claude, and anything drawn on the screen.
- Only the character and the pill take clicks. Everything around them goes to the app behind.
- Bloom opens the way you left it, also after a restart.

## The usage ring

The grey ring fills up with blue as you use your Claude plan, clockwise from the top, for whichever limit is closest: the current
session or the week. It turns amber at 80% and red at 90%. Point at it for the exact figures and when they reset; click it on the
bar to check again. Bloom asks Claude Code for the figure, which uses no tokens: after each reply, every minute while Claude works,
and every five minutes otherwise. If Claude Code can't say, the ring is empty.

## Showing you the way

Ask something like "show me where to change the wallpaper" and Bloom can draw on the screen: arrows, lines, boxes and numbered steps.
Clicks go straight through them. They clear themselves after a while, when Bloom clicks or types, when you press Esc, and when you
ask for something else.

## Captions

Ask Bloom to change them, such as "make your captions bigger", "put the captions at the bottom" or "captions back beside the cursor".
You can also right-click the bar and choose **Captions**. Bloom remembers it.

## Using less of your plan

Every step sends Claude the conversation so far, so long conversations cost the most. Bloom keeps them short by itself:

- When a conversation gets heavy, the next message starts a fresh one with a written summary of what was said and done. Old
  screenshots are left out, so Claude may look at something again.
- Claude does several things in one step when it can, and gets no new picture when nothing on the screen has changed.
- To save more, press the model button and choose **Low** effort. **New conversation** in the right-click menu helps too.

## Good to know

Bloom lets Claude see your screen and use your mouse and keyboard. Close anything private first, and keep an eye on what it does. Press Esc twice to stop it.
