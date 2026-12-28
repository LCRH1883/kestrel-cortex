import assert from "node:assert/strict";
import test from "node:test";
import { asksForShortcuts, shortcutGroups } from "./shortcuts.ts";

test("? opens the shortcuts, except while typing or with a modifier", () => {
  assert.equal(asksForShortcuts({ key: "?" }, false), true);
  assert.equal(asksForShortcuts({ key: "?" }, true), false);
  assert.equal(asksForShortcuts({ key: "?", metaKey: true }, false), false);
  assert.equal(asksForShortcuts({ key: "/" }, false), false);
});

test("the list uses the platform's modifier", () => {
  const keys = (mac: boolean) => shortcutGroups(mac).flatMap((g) => g.items.map((i) => i.keys));
  assert.ok(keys(true).includes("⌘K") && keys(false).includes("Ctrl+K"));
});
