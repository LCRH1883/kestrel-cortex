import assert from "node:assert/strict";
import test from "node:test";
import { preferenceStore, readSetting } from "./preferences.ts";

test("the last edit and reset win even when another write is in flight", async () => {
  const writes: Record<string, string | null>[] = [];
  const first = Promise.withResolvers<void>();
  const done = Promise.withResolvers<void>();
  const store = preferenceStore({}, async changes => {
    writes.push(changes);
    if (writes.length === 1) await first.promise;
    else done.resolve();
  }, () => assert.fail("save failed"));
  store.set("a", "old");
  store.set("a", "new");
  store.set("b", "second");
  store.set("a", null);
  assert.equal(store.get("a"), undefined);
  assert.equal(store.get("b"), "second");
  first.resolve();
  await done.promise;
  assert.deepEqual(writes, [{ a: "old" }, { a: null, b: "second" }]);
});

test("failed saves remain available and retry with newer edits", async () => {
  let offline = true;
  const pending = Promise.withResolvers<void>();
  const store = preferenceStore({ a: "initial" }, async changes => {
    if (offline) throw new Error("offline");
    assert.deepEqual(changes, { a: "changed" });
  }, () => pending.resolve());
  store.set("a", "changed");
  await pending.promise;
  assert.equal(store.get("a"), "changed");
  offline = false;
  await store.flush();
});

test("invalid or incompatible saved filters fall back to defaults", () => {
  const defaults = { search: "", checks: [] as string[] };
  assert.equal(readSetting("oops", defaults), defaults);
  assert.equal(readSetting('{"search":"X","checks":false}', defaults), defaults);
  assert.deepEqual(readSetting('{"search":"X","checks":[]}', defaults), { search: "X", checks: [] });
});
