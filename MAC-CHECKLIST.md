# Trying Bloom on a Mac

You are the first person to run Bloom on a real Mac, so some things may not work. Go from top to bottom and note the number of anything that fails. It takes about 25 minutes, plus downloads.

Close anything private first: Claude sees the screen while Bloom works. Pressing **Esc twice** stops it at any time.

## Before you start

- [ ] **1.** Apple menu, **About This Mac**. Write down the macOS version and the chip. It has to be macOS 13 or later.

## Install

- [ ] **2.** Follow the [Mac steps in the README](README.md#mac): Python, the Command Line Tools, Claude Code, then the two `claude plugin` commands.
- [ ] **3.** Type `claude` in Terminal, press Return, then type `/bloom`. A second Terminal window opens and shows "1 of 3", "2 of 3" and "3 of 3".
- [ ] **4.** Say `y` when it asks about talking, if you want that.
- [ ] **5.** Bloom's bar appears at the top of the screen, and its pixel character is in the menu bar.

## Permissions

- [ ] **6.** Bloom asks for Screen Recording. Click **Open Settings**, turn on **Bloom**, then click **Reopen Bloom**.
- [ ] **7.** Bloom asks for Accessibility. Click **Open Settings** and turn on **Bloom**. The message goes away by itself.
- [ ] **8.** If you chose talking, it asks for the microphone too. If it asks for Input Monitoring, turn that on and reopen Bloom.
- [ ] **9.** The list in System Settings says **Bloom**, not Python or Terminal. If it says something else, note the name.

## Look and typing

- [ ] **10.** The text on the bar is sharp, and nothing is cut off. Within half a minute the grey ring beside the microphone fills with some blue. Point at it: it says how much is used.
- [ ] **11.** Click in the box, type `What do you see on my screen?` and press Return. The character thinks, then a caption answers correctly.
- [ ] **12.** Drag the character on the bar. The bar moves, and so does its text box.
- [ ] **13.** Copy some text, click in the box and press Command + V. The text appears.

## Claude's hands

- [ ] **14.** Type `Open Calculator and work out 12 times 9 by clicking the buttons`. The cursor glides to each button and hits it.
- [ ] **15.** Type `Open TextEdit, start a new document and type Hello from Bloom`. The words land in TextEdit.
- [ ] **16.** Type `Open wikipedia.org and scroll down`. The page scrolls down, not up.
- [ ] **17.** Type `Drag the TextEdit window a little to the right`.
- [ ] **18.** If you have a second screen, move Calculator there and repeat step 14.
- [ ] **19.** Open an app in full screen and ask Claude to click something in it. The cursor shows above the app.

## Staying in charge

- [ ] **20.** While Claude moves its cursor, move the mouse yourself. Bloom says you have the mouse, and waits.
- [ ] **21.** While it works, press Esc twice. It stops.
- [ ] **22.** Type `Ask me to confirm before you do anything, then open Calculator`. Bloom shows **Allow** and **Don't allow**. Try both.

## Talking

- [ ] **23.** Hold **right Option**, say "open Calculator", and let go. The words appear and get sent.
- [ ] **24.** Hold it again, start talking, and press Esc. Nothing gets sent.
- [ ] **25.** Click the microphone on the bar and talk. It notices when you stop.

## Coming and going

- [ ] **26.** Press Control + Shift + Space. The bar shrinks to a small character at the top of the screen. Press it again and it grows back.
- [ ] **27.** With Bloom minimised, click the character in the menu bar. The bar comes back. Right-click the character for the menu.
- [ ] **28.** With Bloom minimised, type `/bloom` in Claude. It comes back.
- [ ] **29.** If you use the Claude desktop app, click the Bloom character above the message box in the Code tab.
- [ ] **30.** Choose **Quit Bloom** from the menu, then open **Bloom** from the Applications folder inside your home folder.

## The small character and drawings

- [ ] **31.** Click the two small arrows at the end of the bar. It shrinks smoothly to the character with a small ring under it. One click on the character opens it again.
- [ ] **32.** Minimise it and click things right beside the character. The app behind gets those clicks.
- [ ] **33.** Minimise it, hold **right Option** and talk. The pill says "Listening". Click its round stop button: nothing gets sent.
- [ ] **34.** Minimise it, hold **right Option**, say "open TextEdit and type a short story", and let go. The pill changes between things like "Thinking", "Clicking" and "Typing", and while it types, the character types on a tiny computer. Click the stop button: it stops at once.
- [ ] **35.** Minimise it, quit Bloom from the menu bar icon, and open it again. It opens as the small character.
- [ ] **36.** Ask "Show me with arrows and numbers how to change the wallpaper". The marks point at the right places, you can click through them, and they go away.
- [ ] **37.** If you have a second screen, ask the same with System Settings on that screen. The marks still line up and look sharp.
- [ ] **38.** Switch to another app, then click Bloom's bar and type. The words show in the bar, and Return sends them.
- [ ] **39.** Ask "Make your captions bigger and put them at the bottom", then "Put them back beside the cursor".
- [ ] **40.** Press the model button. A panel opens under the bar. Try the arrow keys, Tab, Return and Esc, then open it again and click somewhere else: it closes.
- [ ] **41.** Drag the bar to the bottom of the screen and press the model button. The panel opens above the bar, clear of the Dock.
- [ ] **42.** Watch the character while you talk, while Claude thinks, types and answers. It cups a hand to its ear, gets a thought bubble, types on a computer and writes on paper, on the bar and while Bloom is minimised.

## Several agents

- [ ] **43.** Say "I want two agents: one writes a line in Notes, the other writes a line in TextEdit". Two characters with different hats appear, each with its own cursor and captions, and the text lands in the right apps.
- [ ] **44.** Do it again and press the round button of one agent in the row under the bar. That one stops and the other goes on. **Stop all** stops both.

## If something fails

Send back:

1. The number of the step, and one sentence on what happened instead.
2. The macOS version and chip from step 1.
3. A screenshot if it is something you can see (Command + Shift + 3).
4. For a problem while installing: everything in the Terminal window. Click in it, press Command + A, then Command + C.
5. These files, if they are there: `bloom.log`, `ear.log` and `claude.log`. To find them, open Finder, press Command + Shift + G, paste `~/Bloom/app` and press Return.

Please don't send the rest of that folder. `link.json` is private to your Mac, and `~/Bloom/conversations` holds your chats.
