"use strict";
// Looks for a new version on GitHub, and installs it only after a yes.
// The backup is made by the new version, before it changes anything: see
// save_before_update() in scripts/native/cli.py.

const fs = require("node:fs");

const RELEASES =
  "https://api.github.com/repos/realopen-ai/realopen-ai/releases/latest";
const DAY = 24 * 60 * 60 * 1000;

const numbers = (version) =>
  /^v?(\d+)\.(\d+)\.(\d+)$/
    .exec(version ?? "")
    ?.slice(1)
    .map(Number);

/** Whether *version* is newer; anything that is not 1.2.3 never is. */
function newer(version, current) {
  const [a, b] = [numbers(version), numbers(current)];
  if (!a || !b) return false;
  const at = a.findIndex((number, index) => number !== b[index]);
  return at !== -1 && a[at] > b[at];
}

class Updates {
  /**
   * `ask(version)` resolves to true for a yes; `install(release)` does it.
   * *file* remembers the choices of this person.
   */
  constructor({ file, current, ask, install, fetch: get = fetch }) {
    Object.assign(this, { file, current, ask, install, get });
    this.busy = false;
  }

  settings() {
    try {
      return JSON.parse(fs.readFileSync(this.file, "utf8"));
    } catch {
      return {};
    }
  }

  save(change) {
    fs.writeFileSync(
      this.file,
      JSON.stringify({ ...this.settings(), ...change }),
    );
  }

  /** Off until a person says yes: the app is made to work offline. */
  get automatic() {
    return this.settings().automatic === true;
  }

  set automatic(automatic) {
    this.save({ automatic });
  }

  /** The newest public version, when it is newer than this one. */
  async find() {
    const answer = await this.get(RELEASES, {
      headers: { Accept: "application/vnd.github+json" },
      signal: AbortSignal.timeout(15_000),
    });
    if (answer.status === 404) return null; // nothing was published yet
    if (!answer.ok) throw new Error(`GitHub answered ${answer.status}`);
    const { tag_name: tag } = await answer.json();
    return newer(tag, this.current) ? tag.replace(/^v/, "") : null;
  }

  /**
   * "off", "busy", "none", "later" or "installing". Without *asked*, it does
   * what a person has not asked for: at most once a day, and after a "Later"
   * not for the same version in the next week.
   */
  async check({ asked = false, now = Date.now() } = {}) {
    if (this.busy) return "busy";
    const { looked = 0, later = {} } = this.settings();
    if (!asked && (!this.automatic || now - looked < DAY)) return "off";
    this.busy = true;
    try {
      const version = await this.find();
      this.save({ looked: now });
      if (!version) return "none";
      const waiting = later.version === version && now - later.at < 7 * DAY;
      if (!asked && waiting) return "later";
      if (!(await this.ask(version))) {
        this.save({ later: { version, at: now } });
        return "later";
      }
      await this.install(version);
      return "installing";
    } finally {
      this.busy = false;
    }
  }
}

module.exports = { Updates, newer };
