import assert from "node:assert/strict";
import test from "node:test";
import { desktopUpdateLead, newerVersionLine, showOnHome } from "./updateWords.ts";

test("only a Mac is called a Mac, and each system names its own update file", () => {
  assert.match(desktopUpdateLead("mac", false), /\.cortexmac.*This Mac/);
  for (const [from, file] of [["windows", ".cortexwin"], ["appimage", ".cortexlinux"], ["deb", ".cortexlinux"]] as const) {
    const words = desktopUpdateLead(from, false);
    assert.ok(words.includes(file) && !words.includes("Mac"), words);
  }
  assert.match(desktopUpdateLead("deb", false), /You then install it/);
  assert.doesNotMatch(desktopUpdateLead(null, false), /Mac/);
  assert.match(desktopUpdateLead(undefined, true), /this Mac and the server/);
});

test("a newer version names the computer that runs it; a desktop names its server's version, or repeats what sync said", () => {
  assert.equal(
    newerVersionLine({ version: "0.16.0", computer: "Front desk", detail: "", source: "desktop" }),
    "Version 0.16.0 is available. Front desk already runs it. Upload its server package here to update.",
  );
  const detail = "Update the desktop app to receive the next group of records, then sync again.";
  assert.equal(newerVersionLine({ version: "", computer: "Office", detail, source: "server" }), detail);
  assert.equal(
    newerVersionLine({ version: "0.16.0", computer: "Office", detail: "", source: "server" }),
    "Your server runs version 0.16.0. Install the same version on this computer.",
  );
});

test("the line on Home stays away for that version and comes back for a newer one", () => {
  assert.equal(showOnHome(undefined, undefined), false);
  assert.equal(showOnHome("", undefined), false);
  assert.equal(showOnHome("0.16.0", undefined), true);
  assert.equal(showOnHome("0.16.0", "0.16.0"), false);
  assert.equal(showOnHome("0.9.18", "0.16.0"), false);
  assert.equal(showOnHome("0.16.10", "0.16.9"), true);
  assert.equal(showOnHome("1.0.0", "0.16.9"), true);
  assert.equal(showOnHome("0.16.0", "not a version"), true);
});
