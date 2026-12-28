import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { connectionState, reportUp } from "@caseorg/api-client/connection.ts";
import { reason, savesFile } from "./saveFile.ts";
import { inAppWindow } from "../settings/desktopBridge.ts";
import { NEW_PLACE, OPEN_NEW } from "../settings/newWindow.ts";

const HERE = "http://127.0.0.1:8000";
const click = { defaultPrevented: false, button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false };
const link = (href: string, download = true, origin = HERE) => ({ href, origin, hasAttribute: (name: string) => download && name === "download" });

afterEach(reportUp);

test("a plain click on a download link of this server is taken over, and nothing else", () => {
  const file = link(`${HERE}/api/proceedings/A/people.csv`);
  assert.equal(savesFile(click, file, HERE), true);
  assert.equal(savesFile(click, link(file.href, false), HERE), false, "a link that opens something");
  assert.equal(savesFile(click, link("https://example.org/a.pdf", true, "https://example.org"), HERE), false, "another site");
  assert.equal(savesFile(click, link(`blob:${HERE}/1b2c`), HERE), false, "a file the page already has");
  for (const other of [{ defaultPrevented: true }, { button: 1 }, { metaKey: true }, { ctrlKey: true }, { shiftKey: true }, { altKey: true }]) {
    assert.equal(savesFile({ ...click, ...other }, file, HERE), false, JSON.stringify(other));
  }
});

test("a refusal is told in plain words, never in the server's raw text", async () => {
  const answer = (status: number, body: string) => reason(new Response(body, { status }));
  assert.equal(await answer(409, '{"detail":"This draft uses a restricted source."}'), "Not downloaded. This draft uses a restricted source.");
  assert.equal(await answer(403, ""), "Not downloaded. You don't have access to this.");
  assert.equal(await answer(404, "<html>nginx</html>"), "Not downloaded. Not found.");
  assert.equal(await answer(404, '{"detail":"No BackupRecord matches the given query."}'), "Not downloaded. Not found.");
  assert.doesNotMatch(await answer(500, "Traceback"), /Traceback/);
  assert.equal(connectionState(), "up");
  await answer(503, '{"code":"database_unavailable"}');
  assert.equal(connectionState(), "down");
});

test("links open in a tab in a browser and in a window in the desktop app", () => {
  assert.equal(NEW_PLACE, "tab");
  assert.equal(OPEN_NEW, "Open in new tab");
  assert.equal(inAppWindow({}), false);
  assert.equal(inAppWindow({ __CORTEX_SHARED__: true }), true);
  assert.equal(inAppWindow({ __CORTEX_NO_COMMANDS__: true }), true);
  assert.equal(inAppWindow({ __TAURI_INTERNALS__: { invoke: async () => undefined as never } }), true);
});
