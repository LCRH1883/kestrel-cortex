import assert from "node:assert/strict";
import test from "node:test";
import { inboxFolderFromParams, inboxFolderParams, rememberedInboxFolder, rememberInboxFolder } from "./inboxFolderPreference.ts";

const folder = { account: "3", key: "shared:archive+2025/2026" };

test("folder navigation keeps search and sort, and clears the open email", () => {
  const original = new URLSearchParams("sort=-sent&table_search=notice&message=12&pane=message");
  const selected = inboxFolderParams(original, folder);
  assert.deepEqual(inboxFolderFromParams(selected), folder);
  assert.equal(selected.get("sort"), "-sent");
  assert.equal(selected.get("table_search"), "notice");
  assert.equal(selected.has("message"), false);
  assert.equal(selected.has("pane"), false);

  const all = inboxFolderParams(selected);
  assert.equal(all.get("mail_folder"), "all");
  assert.equal(all.has("mail_account"), false);
  assert.equal(inboxFolderFromParams(all), undefined);
});

test("folder preferences are per user and choosing all clears the preference", (t) => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const storage = new Map<string, string>();
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => storage.set(key, value),
      removeItem: (key: string) => storage.delete(key),
    },
  });
  t.after(() => {
    if (descriptor) Object.defineProperty(globalThis, "localStorage", descriptor);
    else Reflect.deleteProperty(globalThis, "localStorage");
  });

  rememberInboxFolder("reviewer", folder);
  assert.deepEqual(rememberedInboxFolder("reviewer"), folder);
  assert.equal(rememberedInboxFolder("another-reviewer"), undefined);
  rememberInboxFolder("reviewer");
  assert.equal(rememberedInboxFolder("reviewer"), undefined);
});
