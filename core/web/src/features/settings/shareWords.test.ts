import assert from "node:assert/strict";
import { test } from "node:test";
import { invokeDesktop, isDesktopApp, isSharedWindow, type DesktopHost, type TauriInternals } from "./desktopBridge.ts";
import { connectAdd, shareSet, shareStatus, type SharedComputer } from "./shareBridge.ts";
import {
  addressProblem, inviteProblem, lastConnected, liveInvite, offersSection, orderComputers, problemText, sectionHere, withPort,
} from "./shareWords.ts";

const BODY = "ABCDE-".repeat(13); // 65 characters

test("an invite code is only refused for what is certain", () => {
  assert.equal(inviteProblem(`CORTEX-${BODY}`), null);
  assert.equal(inviteProblem(` cortex ${BODY.toLowerCase().replaceAll("-", "\n")}`), null);
  assert.equal(inviteProblem(`C0RTEX-${BODY}`), null);
  assert.match(inviteProblem("  ") ?? "", /Paste/);
  assert.match(inviteProblem("8K2M-91QX") ?? "", /starts with CORTEX/);
  assert.match(inviteProblem("CORTEX-ABCDE-ABCDE") ?? "", /missing/);
});

test("an address is an IPv4 address or a computer name, with an optional port", () => {
  for (const good of ["192.168.1.20", "192.168.1.20:52100", "studio.local", " studio-mac:80 "]) assert.equal(addressProblem(good), null, good);
  for (const bad of ["", "192.168.1", "192.168.1.300", "http://192.168.1.20", "a b", "studio:0", "studio:70000", "studio:", "fe80::1"]) {
    assert.ok(addressProblem(bad), bad);
  }
});

test("an invite ends at its time", () => {
  const invite = { code: "x", expires_at: "2026-12-26T14:35:00Z" };
  assert.equal(liveInvite(invite, Date.parse("2026-12-26T14:34:59Z")), invite);
  assert.equal(liveInvite(invite, Date.parse("2026-12-26T14:35:00Z")), null);
  assert.equal(liveInvite(null, 0), null);
});

const pc = (name: string, last_seen: string | null, connected = false): SharedComputer =>
  ({ id: name, name, added_at: "2026-12-01T00:00:00Z", last_seen, connected });

test("connected computers come first, then the last seen", () => {
  const list = [pc("Never", null), pc("Old", "2026-12-02T00:00:00Z"), pc("New", "2026-12-20T00:00:00Z"), pc("Now", "2026-12-03T00:00:00Z", true)];
  assert.deepEqual(orderComputers(list).map((c) => c.name), ["Now", "New", "Old", "Never"]);
  assert.equal(lastConnected(list[0], String), "Not connected yet");
  assert.equal(lastConnected(list[1], () => "2 Dec 2026"), "Last connected 2 Dec 2026");
});

test("a refusal from the desktop app is shown as the sentence it is", () => {
  assert.equal(problemText("Studio cannot be reached."), "Studio cannot be reached.");
  assert.equal(problemText(new Error("No.")), "No.");
  assert.equal(problemText(undefined), "That didn't work. Try again.");
  assert.equal(withPort("10.0.0.2", 52100), "10.0.0.2:52100");
  assert.equal(withPort("10.0.0.2", null), "10.0.0.2");
});

test("sections: sharing only in the desktop app, and few in a shared window", () => {
  const desktop = { desktop: true, shared: false };
  const browser = { desktop: false, shared: false };
  const shared = { desktop: false, shared: true };
  assert.equal(offersSection("share", desktop), true);
  assert.equal(offersSection("share", browser), false);
  assert.equal(offersSection("backups", browser), true);
  assert.equal(offersSection("backups", shared), false);
  assert.equal(offersSection("account", shared), true);
  assert.equal(sectionHere("share", desktop), "share");
  assert.equal(sectionHere("share", browser), "demo-data");
  assert.equal(sectionHere(null, shared), "account");
  assert.equal(sectionHere("share", shared), "account");
  assert.equal(sectionHere("ai", shared), "ai-providers");
});

test("a shared window is not the desktop app and sends no commands", async () => {
  const calls: unknown[][] = [];
  const invoke = (async (...a: unknown[]) => { calls.push(a); return null; }) as TauriInternals["invoke"];
  const main: DesktopHost = { __TAURI_INTERNALS__: { invoke } };
  const other: DesktopHost = { ...main, __CORTEX_SHARED__: true };
  assert.equal(isDesktopApp(main), true);
  assert.equal(isSharedWindow(main), false);
  assert.equal(isDesktopApp(other), false);
  assert.equal(isSharedWindow(other), true);
  await assert.rejects(invokeDesktop("share_status", undefined, other));
  await shareStatus(main);
  await shareSet(true, main);
  await connectAdd("CORTEX-1", "", main);
  assert.deepEqual(calls, [
    ["share_status", undefined],
    ["share_set", { on: true }],
    ["connect_add", { code: "CORTEX-1", name: "" }],
  ]);
});
