"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const { Updates, newer } = require("../updates.js");

const DAY = 24 * 60 * 60 * 1000;

function make(tag, options = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "realopen-updates-"));
  const seen = { asked: [], installed: [], requests: 0 };
  const updates = new Updates({
    file: path.join(folder, "updates.json"),
    current: "1.2.3",
    ask: async (version) => (seen.asked.push(version), options.yes ?? false),
    install: async (version) => seen.installed.push(version),
    fetch: async () => {
      seen.requests += 1;
      return new Response(JSON.stringify({ tag_name: tag }), {
        status: options.status ?? 200,
      });
    },
  });
  return { updates, seen };
}

test("versions are compared as numbers", () => {
  assert.ok(newer("v1.10.0", "1.9.9"));
  assert.ok(newer("2.0.0", "1.9.9"));
  for (const other of ["1.2.3", "v1.2.2", "1.1.9", "v1.3.0-beta", "", null])
    assert.ok(!newer(other, "1.2.3"), String(other));
});

test("a new version is only installed after a yes", async () => {
  const { updates, seen } = make("v1.3.0", { yes: true });
  updates.automatic = true;
  assert.equal(await updates.check(), "installing");
  assert.deepEqual(seen.installed, ["1.3.0"]);

  const no = make("v1.3.0");
  no.updates.automatic = true;
  assert.equal(await no.updates.check({ now: DAY * 10 }), "later");
  assert.deepEqual(no.seen.installed, []);
  // Not again tomorrow, but in a week, and always when asked for.
  assert.equal(await no.updates.check({ now: DAY * 11.1 }), "later");
  assert.equal(no.seen.asked.length, 1);
  await no.updates.check({ now: DAY * 11.2, asked: true });
  assert.equal(no.seen.asked.length, 2);
  await no.updates.check({ now: DAY * 19 });
  assert.equal(no.seen.asked.length, 3);
});

test("it looks once a day, and only after a yes", async () => {
  const { updates, seen } = make("v1.2.3");
  assert.equal(updates.automatic, false);
  assert.equal(await updates.check({ now: DAY * 9 }), "off");
  assert.equal(seen.requests, 0);
  updates.automatic = true;
  assert.equal(await updates.check({ now: DAY * 10 }), "none");
  assert.equal(await updates.check({ now: DAY * 10.5 }), "off");
  updates.automatic = false;
  assert.equal(await updates.check({ now: DAY * 20 }), "off");
  assert.equal(seen.requests, 1);
  assert.equal(await updates.check({ asked: true }), "none");
  assert.equal(updates.automatic, false);
});

test("no release yet is no update, and a failure is reported", async () => {
  const none = make("", { status: 404 }).updates;
  assert.equal(await none.check({ asked: true }), "none");
  const { updates } = make("", { status: 500 });
  await assert.rejects(updates.check({ asked: true }), /GitHub answered 500/);
  assert.equal(updates.busy, false);
});
