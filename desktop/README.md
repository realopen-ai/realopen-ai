# Desktop window (macOS)

RealOpen-AI in its own window, without Docker and without a terminal. It starts `scripts/start-native.sh`, shows its progress and opens the app; the data is the same as that of `make native`.

```sh
make native    # once, for the first installation: it can ask for your password
make desktop   # makes desktop/dist/RealOpen-AI.app
```

- **Closing the window** frees the page's memory. Answers and imports go on; click the Dock icon to come back.
- **Quitting** stops everything the app started. A version that was already running from a terminal is only shown, and goes on.
- **Updates:** `git pull`, then open the app again. Run `make desktop` again when something in `desktop/` changed or the project folder moved.
- **Log:** Window → Show the log, or `data/logs/native/desktop.log`.

The app only works on the Mac it was built on and needs the project folder. The Docker version uses the same ports: stop it with `make down` first. Links to websites open in your browser. The window starts with the theme and language chosen last in a browser.

| File                    | Purpose                                                |
| ----------------------- | ------------------------------------------------------ |
| `main.js`               | Window, menu, permissions, quitting                    |
| `runtime.js`            | Start, follow and stop the native version              |
| `links.js`              | What may open in the window, and what the page may use |
| `start.*`, `preload.js` | Start and error page                                   |
| `texts.js`              | English, French and Arabic                             |
| `build.js`              | Make `RealOpen-AI.app`                                 |

`npm test` runs the tests, without Electron. `node test/built-app.js`
builds the app around a small stand-in for the project, opens it and quits it. CI does
this on a Mac when this folder changes.
