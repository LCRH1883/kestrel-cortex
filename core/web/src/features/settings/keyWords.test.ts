import assert from "node:assert/strict";
import test from "node:test";
import { keyLabel, keyOrder, keyStatus, type AiKeyState } from "./keyWords.ts";

const none: AiKeyState = {
  source: null,
  saved: false,
  env_name: "OPENAI_API_KEY",
  can_save: true,
  why_not: "",
  problem: "",
};

test("says whether there is a key and where", () => {
  assert.equal(keyStatus(none), "No key yet.");
  const saved = { ...none, source: "saved" as const, saved: true };
  assert.equal(keyStatus({ ...saved, place: "this Mac's keychain" }), "A key is saved in this Mac's keychain.");
  assert.equal(keyStatus({ ...saved, place: "Windows Credential Manager" }), "A key is saved in Windows Credential Manager.");
  assert.equal(keyStatus(saved), "A key is saved in this computer's password store.");
  assert.match(keyStatus({ ...none, source: "environment", saved: true }), /OPENAI_API_KEY.*kept but not used/);
  assert.equal(keyStatus({ ...none, problem: "The keychain is locked." }), "The keychain is locked.");
});

test("says the order of use, or why a key cannot be saved here", () => {
  assert.match(keyOrder(none), /environment variable OPENAI_API_KEY if it is set, then the key saved here/);
  assert.doesNotMatch(keyOrder(none), /Save it again/);
  assert.match(keyOrder({ ...none, save_again_after_update: true }), /Save it again after each app update\.$/);
  const server = { ...none, can_save: false, why_not: "The server edition reads keys from environment variables only." };
  assert.match(keyOrder(server), /^Set the environment variable OPENAI_API_KEY\. The server edition/);
  assert.match(keyOrder({ ...none, env_name: "", can_save: false }), /key name/);
});

test("list label", () => {
  assert.equal(keyLabel(none), "API key missing");
  assert.equal(keyLabel({ ...none, source: "environment" }), "API key set (OPENAI_API_KEY)");
  assert.equal(keyLabel({ ...none, problem: "x" }), "API key could not be checked");
});
