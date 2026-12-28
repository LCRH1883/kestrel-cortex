// Run: node --test core/web/src/features/settings/desktopBridge.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "@caseorg/api-client/api";
import { editPoller } from "./editedFile.ts";
import {
  createSupportBundle,
  getDesktopInfo,
  showUpdates,
  isDesktopApp,
  openInDefaultApp,
  restoreBackup,
  type DesktopHost,
} from "./desktopBridge.ts";

describe("desktopBridge", () => {
  it("detects web vs Tauri desktop host cleanly", () => {
    assert.equal(isDesktopApp({}), false);
    assert.equal(isDesktopApp({ __TAURI_INTERNALS__: undefined }), false);

    const desktopHost: DesktopHost = {
      __TAURI_INTERNALS__: {
        invoke: async () => undefined as never,
      },
    };
    assert.equal(isDesktopApp(desktopHost), true);
    assert.equal(isDesktopApp({ ...desktopHost, __CORTEX_NO_COMMANDS__: true }), false);
  });

  it("throws a clear error when called outside the desktop app", async () => {
    await assert.rejects(() => getDesktopInfo({}), /desktop application/i);
    await assert.rejects(() => showUpdates({}), /desktop application/i);
    await assert.rejects(() => createSupportBundle({}), /desktop application/i);
  });

  it("hands a confirmed restore to the desktop app with its key", async () => {
    const said = await restoreBackup({ plan: "p", word: "RESTORE", key: "k" }, { __TAURI_INTERNALS__: { invoke: async (cmd, args) => {
      assert.equal(cmd, "restore_backup");
      assert.deepEqual(args, { request: { plan: "p", word: "RESTORE", key: "k" } });
      return { state: "done", message: null, server_url: "http://127.0.0.1:1" } as never;
    } } });
    assert.equal(said.state, "done");
  });

  it("requests only the native file picker from Settings", async () => {
    await showUpdates({ __TAURI_INTERNALS__: { invoke: async (cmd, args) => {
      assert.equal(cmd, "show_updates");
      assert.deepEqual(args, { chooseFile: true });
      return undefined as never;
    } } }, true);
  });

  it("opens the native update panel without passing an install command, URL or credentials", async () => {
    const calls: string[] = [];
    const host: DesktopHost = {
      __TAURI_INTERNALS__: {
        invoke: async <T,>(cmd: string, args?: Record<string, unknown>): Promise<T> => {
          if (cmd === "show_updates") assert.equal(args, undefined);
          calls.push(cmd);
          if (cmd === "desktop_info") {
            return {
              is_desktop: true,
              version: "0.9.0",
              mode: "desktop",
              data_dir: "/tmp/synthetic-home/Library/Application Support/Cortex Case",
              server_url: "http://127.0.0.1:41234",
              updater_configured: true,
            } as T;
          }
          if (cmd === "create_support_bundle") {
            return {
              path: "/tmp/synthetic-home/Library/Application Support/Cortex Case/logs/support-bundle-20261209T000000Z.zip",
              files: ["system.json", "logs/desktop.log"],
            } as T;
          }
          return undefined as T;
        },
      },
    };

    const info = await getDesktopInfo(host);
    assert.equal(info.is_desktop, true);
    assert.equal(info.version, "0.9.0");
    assert.equal(info.updater_configured, true);

    await showUpdates(host);

    const bundle = await createSupportBundle(host);
    assert.match(bundle.path, /support-bundle-.*\.zip$/);
    assert.deepEqual(calls, [
      "desktop_info",
      "show_updates",
      "create_support_bundle",
    ]);
  });

  it("falls back to window.open for openInDefaultApp outside desktop host", async () => {
    const opened: string[] = [];
    const origWindow = (globalThis as Record<string, unknown>).window;
    (globalThis as Record<string, unknown>).window = {
      open: (url: string) => {
        opened.push(url);
        return null;
      },
    };
    try {
      const res = await openInDefaultApp(
        { url: "/api/proceedings/C1/evidence/EV-0001/file", filename: "doc.pdf", editable: false },
        {},
      );
      assert.equal(res.editable, false);
      assert.deepEqual(opened, ["/api/proceedings/C1/evidence/EV-0001/file"]);
    } finally {
      (globalThis as Record<string, unknown>).window = origWindow;
    }
  });
});

describe("external edits", () => {
  it("retries the pending bytes and key before processing a later edit", async () => {
    const reads: number[] = [];
    const sent: [string, string][] = [];
    let saved = 0;
    const watcher = editPoller({
      initial: { mtime: 1, bytes: "initial" },
      read: async (since) => {
        reads.push(since);
        return { changed: true, mtime_ms: since + 1, content_base64: since === 1 ? "first" : "second" };
      },
      save: async (bytes, key) => {
        sent.push([bytes, key]);
        if (sent.length === 1) throw new ApiError(503, "offline");
      },
      saved: () => saved++,
      failed: (_, stopped) => assert.equal(stopped, false),
    });
    await watcher.poll(0);
    await watcher.poll(1000);
    assert.equal(sent.length, 1);
    await watcher.poll(2000);
    assert.deepEqual(sent[0], sent[1]);
    await watcher.poll(4000);
    assert.deepEqual(reads, [1, 2]);
    assert.equal(sent[2][0], "second");
    assert.notEqual(sent[2][1], sent[1][1]);
    assert.equal(saved, 2);
  });

  it("stops on a conflict even if the user keeps saving the stale copy", async () => {
    let attempts = 0;
    let stopped = false;
    const watcher = editPoller({
      initial: { mtime: 1, bytes: "initial" },
      read: async (since) => ({ changed: true, mtime_ms: since + 1, content_base64: String(since) }),
      save: async () => { attempts++; throw new ApiError(409, "conflict"); },
      saved: () => assert.fail("unexpected save"),
      failed: (_, stop) => { stopped = stop; },
    });
    await watcher.poll(0);
    await watcher.poll(60000);
    assert.equal(attempts, 1);
    assert.equal(stopped, true);
  });
});
