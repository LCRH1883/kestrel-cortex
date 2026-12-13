import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createDraftSaving, type SaveState } from "./draftSaving.ts";
import { clearLocal, readLocal, writeLocal, type DraftDetail, type SaveOutcome } from "./draftsApi.ts";

function saved(number: number): SaveOutcome {
  return { kind: "saved", draft: { revision: { number, created_at: "now" } } as DraftDetail };
}

const conflict: SaveOutcome = {
  kind: "conflict",
  conflict: { saved_revision: 7, head_revision: 6, detail: "changed", replayed: false },
};

function editor(format: "docx" | "markdown", upload: () => Promise<SaveOutcome>) {
  let edit = { title: "Original", value: format === "docx" ? 0 : "Original text" };
  const exports: Blob[] = [];
  const requests: { body: Blob; title: string; base: number; key: string }[] = [];
  const states: SaveState[] = [];
  let recovery: Blob | null = null;
  let key = 0;
  const saving = createDraftSaving<Blob>({
    initial: { revision: { number: 5, created_at: "then" } } as DraftDetail,
    current: () => edit,
    capture: async ({ value }) => {
      recovery = new Blob([String(value)]);
      exports.push(recovery);
      return recovery;
    },
    submit: async (body, title, base, key) => {
      requests.push({ body, title, base, key });
      return upload();
    },
    onState: (state) => states.push(state),
    onSaved: () => {},
    clear: () => { recovery = null; },
    newKey: () => String(++key),
    retryable: () => true,
    delay: 60_000,
    retryDelay: 60_000,
  });
  return {
    saving, requests, exports, states,
    recovery: () => recovery,
    change(value: number | string, title = edit.title) {
      edit = { value, title };
      saving.changed();
    },
  };
}

describe("draft history and recovery", () => {
  for (const format of ["markdown", "docx"] as const) {
    it(`${format}: copying history cannot acknowledge a pending edit or title change`, async () => {
      const e = editor(format, async () => saved(6));
      e.change(format === "docx" ? 1 : "Edited", "New title");
      assert.equal(e.saving.canLeaveAfterCopy(), false);
      assert.equal(e.saving.busy(), true);
      await e.saving.save();
      assert.equal(e.requests[0].title, "New title");
      assert.equal(e.saving.canLeaveAfterCopy(), true);
      await e.saving.close();
    });

    it(`${format}: a conflict copy can only clear the exact submitted revision`, async () => {
      const e = editor(format, async () => conflict);
      e.change(format === "docx" ? 1 : "Edited");
      await e.saving.save();
      assert.equal(e.saving.canLeaveAfterCopy(), false);
      assert.equal(e.saving.canLeaveAfterCopy(6), false);
      assert.ok(e.recovery());
      assert.equal(e.saving.canLeaveAfterCopy(7), true);
      assert.equal(e.recovery(), null);
      await e.saving.close();
      assert.equal(e.requests.length, 1);
    });
  }

  it("a late save from a previous editor cannot clear the reopened note's recovery", () => {
    const oldStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    const data = new Map<string, string>();
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: {
        setItem: (key: string, value: string) => data.set(key, value),
        getItem: (key: string) => data.get(key) ?? null,
        removeItem: (key: string) => data.delete(key),
      },
    });
    try {
      writeLocal("C1", 1, { text: "new", title: "Note", at: 1, base: 3, owner: "current" });
      clearLocal("C1", 1, "previous");
      assert.equal(readLocal("C1", 1)?.text, "new");
      clearLocal("C1", 1, "current");
      assert.equal(readLocal("C1", 1), null);
    } finally {
      if (oldStorage) Object.defineProperty(globalThis, "localStorage", oldStorage);
      else Reflect.deleteProperty(globalThis, "localStorage");
    }
  });

  it("retains edits made after a conflicting export even when its copy succeeds", async () => {
    const e = editor("docx", async () => conflict);
    e.change(1);
    await e.saving.save();
    e.change(2);
    assert.equal(e.saving.canLeaveAfterCopy(7), false);
    await e.saving.close();
    assert.equal(e.requests.length, 1);
    assert.equal(await e.recovery()?.text(), "2");
  });
});

describe("Word autosave", () => {
  it("exports before editor teardown on navigation without waiting for a stalled upload", async () => {
    const upload = Promise.withResolvers<SaveOutcome>();
    const e = editor("docx", () => upload.promise);
    e.change(1);
    await e.saving.close();
    assert.equal(await e.recovery()?.text(), "1");
    assert.equal(e.requests.length, 1);
    upload.reject(new Error("offline"));
    await new Promise(setImmediate);
    assert.ok(e.recovery());
  });

  it("persists the newer edit during an in-flight upload, then saves against its new parent", async () => {
    const upload = Promise.withResolvers<SaveOutcome>();
    const e = editor("docx", () => upload.promise);
    e.change(1);
    const first = e.saving.save();
    e.change(2, "Second");
    await e.saving.close();
    assert.equal(await e.recovery()?.text(), "2");
    assert.equal(e.requests.length, 1);
    upload.resolve(saved(6));
    await first;
    await new Promise(setImmediate);
    assert.deepEqual(e.requests.map((r) => r.base), [5, 6]);
    assert.equal(e.requests[1].title, "Second");
    assert.equal(await e.requests[1].body.text(), "2");
    assert.equal(e.recovery(), null);
  });

  it("keeps the newest local export when the earlier request returns a conflict after navigation", async () => {
    const upload = Promise.withResolvers<SaveOutcome>();
    const e = editor("docx", () => upload.promise);
    e.change(1);
    const first = e.saving.save();
    e.change(2);
    await e.saving.close();
    upload.resolve(conflict);
    await first;
    assert.equal(e.requests.length, 1);
    assert.equal(await e.recovery()?.text(), "2");
  });

  it("does not signal saved when a newer edit is pending", async () => {
    const e = editor("docx", async () => saved(6));
    e.change(1);
    const first = e.saving.save();
    e.change(2);
    await first;
    assert.equal(e.states.at(-1)?.kind, "dirty");
    assert.ok(e.recovery());
    await e.saving.close();
  });

  it("reuses both exported bytes and idempotency key after an uncertain response", async () => {
    let failed = false;
    const e = editor("docx", async () => {
      if (failed) return saved(6);
      failed = true;
      throw new Error("response lost");
    });
    e.change(1);
    await e.saving.save();
    assert.ok(e.recovery());
    assert.equal(e.states.at(-1)?.kind, "failed");
    await e.saving.save();
    assert.equal(e.exports.length, 1);
    assert.equal(e.requests[0].body, e.requests[1].body);
    assert.equal(e.requests[0].key, e.requests[1].key);
    assert.equal(e.recovery(), null);
    await e.saving.close();
  });
});
