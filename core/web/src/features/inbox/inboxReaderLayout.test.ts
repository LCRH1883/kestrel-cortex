import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { readInboxReaderLayout, saveInboxReaderLayout } from "./inboxReaderLayout.ts";

function mockStorage(t: TestContext, value: Pick<Storage, "getItem" | "setItem">) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else Reflect.deleteProperty(globalThis, "localStorage");
  });
}

test("the inbox remembers each user's reader layout in browser storage", (t) => {
  const storage = new Map<string, string>();
  mockStorage(t, {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => { storage.set(key, value); },
  });

  assert.equal(readInboxReaderLayout("reviewer"), "right");
  saveInboxReaderLayout("reviewer", "above");
  assert.equal(readInboxReaderLayout("reviewer"), "above");
  assert.equal(readInboxReaderLayout("another-reviewer"), "right");
  saveInboxReaderLayout("reviewer", "right");
  assert.equal(readInboxReaderLayout("reviewer"), "right");
});

test("the reader layout defaults to right when storage is unavailable", (t) => {
  const unavailable = () => { throw new Error("Storage disabled"); };
  mockStorage(t, { getItem: unavailable, setItem: unavailable });

  assert.equal(readInboxReaderLayout("reviewer"), "right");
  assert.doesNotThrow(() => saveInboxReaderLayout("reviewer", "above"));
});
