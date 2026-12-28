const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("only the bound review tab can consume an unexpired capture once", async () => {
  const slots = new Map();
  const listen = () => ({addListener(fn) { this.handler = fn; }});
  const runtime = {onMessage: listen(), onMessageExternal: listen()};
  const session = {
    get: async (key) => ({[key]: slots.get(key)}),
    remove: async (key) => { slots.delete(key); },
  };
  const chrome = {runtime, storage: {session}, alarms: {onAlarm: listen(), clear: async () => {}}, tabs: {onRemoved: listen()}};
  vm.runInNewContext(readFileSync(join(__dirname, "handoff.js"), "utf8"), {chrome, URL});
  const base = "http://127.0.0.1:5184";
  const tab = {tab: {id: 7}, origin: base, url: base + "/capture-import", frameId: 0};
  const capture = {title: "Synthetic registry page"};
  const entry = {url: tab.url + "#public-extension-id", expires: Date.now() + 30000, capture};
  slots.set("capture-tab-7", entry);
  async function read(sender) {
    return new Promise((resolve) => {
      const asyncResponse = runtime.onMessageExternal.handler({type: "kestrel-osint.read-capture", version: 1}, sender, resolve);
      if (!asyncResponse) resolve({ok: false});
    });
  }
  for (const sender of [
    {...tab, tab: {id: 2}}, {...tab, frameId: 1}, {...tab, url: base + "/other"},
    {...tab, origin: "http://127.0.0.1:5190", url: "http://127.0.0.1:5190/capture-import"},
  ]) assert.equal((await read(sender)).ok, false);
  const simultaneous = await Promise.all([read(tab), read(tab)]);
  assert.deepEqual(simultaneous.map((result) => result.ok).sort(), [false, true]);
  assert.equal(simultaneous.find((result) => result.ok).capture, capture);
  assert.equal(slots.has("capture-tab-7"), false);

  slots.set("capture-tab-7", {...entry, expires: Date.now() - 1000});
  assert.equal((await read(tab)).ok, false);
  assert.equal(slots.has("capture-tab-7"), false);
});
