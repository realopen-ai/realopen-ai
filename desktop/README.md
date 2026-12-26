# Desktop app

There are two kinds: the **installed app**, with everything inside, and a **window around this project folder** for people who work on it.

## Installed app (macOS, Linux, Windows)

It needs neither Docker nor a terminal. [Ollama](https://ollama.com/download) runs the AI models and is installed separately; the first setup says so. Speech and web search are downloaded when they are wanted.

| System               | File                | Data                                        |
| -------------------- | ------------------- | ------------------------------------------- |
| macOS, Apple Silicon | `…-mac-arm64.dmg`   | `~/Library/Application Support/RealOpen-AI` |
| Any current Linux    | `….AppImage`        | `~/.local/share/realopen-ai`                |
| Ubuntu, Debian       | `….deb`             | `~/.local/share/realopen-ai`                |
| Windows 10 and 11    | `…-windows-x64.exe` | `%LOCALAPPDATA%\RealOpen-AI`                |

- **Not signed yet:** macOS refuses the first start. Open System Settings → Privacy & Security and choose “Open Anyway”. Windows shows a warning: More info → Run anyway.
- **Existing data:** the first start offers to bring it over from a project folder or a backup. The menu has the same later, and “Save a Backup…”.
- **Updates:** off by default. Whoever says yes in the setup, the settings or the menu lets the app look on GitHub once a day; it asks before it installs anything. The menu can also look once. On macOS and with the Debian package it opens the download page or asks for your password. The new version saves a backup in `backups` before it changes the data.
- **Not included:** Degoog, and running Python code in chats on Windows.

**Building:** the “Installers” workflow builds all of them, then installs, opens, uses, updates and quits them on clean computers. A tag such as `v0.2.0` also puts them into a draft release. By hand, with micromamba, Node.js, and Poetry with its export plugin:

```sh
python3 desktop/bundle.py 0.2.0   # collects the programs in desktop/bundle
cd desktop && npm ci && npm run installer
```

## Window around the project (macOS)

RealOpen-AI in its own window, without Docker and without a terminal. It starts `scripts/start-native.sh`, shows its progress and opens the app; the data is the same as that of `make native`.

```sh
make native    # once, for the first installation: it can ask for your password
make desktop   # makes desktop/dist/RealOpen-AI.app
```

- **Closing the window** frees the page's memory. Answers and imports go on; click the Dock icon to come back.
- **Quitting** stops everything the app started. A version that was already running from a terminal is only shown, and goes on.
- **Updates:** `git pull`, then open the app again. Run `make desktop` again when something in `desktop/` changed or the project folder moved.
- **Log:** Window → Show the log, or `data/logs/native/desktop.log`.

This app only works on the Mac it was built on and needs the project folder. The Docker version uses the same ports: stop it with `make down` first. Links to websites open in your browser. The window starts with the theme and language chosen last in a browser.

| File                    | Purpose                                                |
| ----------------------- | ------------------------------------------------------ |
| `main.js`               | Window, menu, permissions, quitting                    |
| `runtime.js`            | Start, follow and stop the native version              |
| `links.js`              | What may open in the window, and what the page may use |
| `start.*`, `preload.js` | Start and error page                                   |
| `texts.js`              | English, French and Arabic                             |
| `updates.js`            | Look for a new version and install it                  |
| `build.js`, `bundle.py` | Make the app; collect what the installed one contains  |

`npm test` runs the tests, without Electron. `node test/built-app.js`
builds the app around a small stand-in for the project, opens it and quits it. CI does
this on a Mac when this folder changes.
