import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8");
const locale = (language: string): Record<string, string> =>
  JSON.parse(read(`../src/i18n/locales/${language}.json`));

/** The texts of each entry in one section of a YAML file. */
function entries(yaml: string, kind: string) {
  const found: Record<string, Record<string, string>> = {};
  let name = "";
  let section = "";
  for (const line of yaml.split("\n")) {
    section = line.match(/^([a-z_]+):/)?.[1] ?? section;
    if (section !== kind) continue;
    name = line.match(/^ {2}([a-z_]+):\s*$/)?.[1] ?? name;
    const field = line.match(
      /^ {4}(label|description|estimated_size): "(.*)"$/,
    );
    if (name && field) (found[name] ??= {})[field[1]] = field[2];
  }
  return found;
}

for (const kind of ["modules", "profiles"])
  test(`every one of the ${kind} is translated`, () => {
    const found = entries(read(`../../${kind}.yml`), kind);
    assert.ok(Object.keys(found).length >= 3);
    for (const [name, texts] of Object.entries(found))
      for (const [field, text] of Object.entries(texts)) {
        const key = `${kind}.${name}.${field}`;
        // A changed text needs its translations looked at again.
        assert.equal(locale("en")[key], text, key);
        assert.ok(locale("fr")[key], key);
        assert.ok(locale("ar")[key], key);
      }
  });

test("the setup lets people choose their language and uses known texts", () => {
  const setup = read("../src/components/setup/SetupWizard.tsx");
  assert.match(setup, /<LanguagePicker \/>/);
  const english = locale("en");
  const keys = [...setup.matchAll(/"((?:setup|modules)\.[\w.]+)"/g)];
  assert.ok(keys.length > 60);
  for (const [, key] of keys) assert.ok(key in english, key);
});
