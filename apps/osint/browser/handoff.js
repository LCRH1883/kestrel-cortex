// Each transfer lives in memory-only session storage, bound to the top frame of a tab we create.
const PREFIX = "capture-tab-";
const LIFETIME_MS = 3 * 60 * 1000;
const consuming = new Set();

async function discard(key) {
  await Promise.all([chrome.storage.session.remove(key), chrome.alarms.clear(key)]);
}

async function openCapture(message) {
  if (!Number.isInteger(message.port) || message.port < 1 || message.port > 65535 ||
      message.capture?.format !== "kestrel-osint-browser-capture" || message.capture.version !== 1) {
    throw new Error("Check the workspace port and capture this page again.");
  }
  const url = new URL("http://127.0.0.1:" + message.port + "/capture-import");
  url.hash = chrome.runtime.id;
  const tab = await chrome.tabs.create({active: false, url: "about:blank"});
  const key = PREFIX + tab.id;
  try {
    const expires = Date.now() + LIFETIME_MS;
    try {
      await chrome.storage.session.set({[key]: {url: url.href, expires, capture: message.capture}});
    } catch {
      throw new Error("The browser has insufficient space for a direct transfer. Choose Save capture file and import it in OSINT.");
    }
    await chrome.alarms.create(key, {when: expires});
    await chrome.storage.local.set({port: message.port});
    await chrome.tabs.update(tab.id, {url: url.href, active: true});
    return {ok: true};
  } catch (error) {
    await discard(key);
    await chrome.tabs.remove(tab.id).catch(() => {});
    throw error;
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message?.type !== "open-capture" || sender.id !== chrome.runtime.id ||
      sender.url !== chrome.runtime.getURL("popup.html")) return;
  openCapture(message).then(respond, (error) => respond({ok: false, error: error.message}));
  return true;
});

async function readCapture(sender) {
  const key = PREFIX + sender.tab.id;
  const unavailable = {ok: false, error: "No capture is pending for this tab. Open the capture helper on the source page again."};
  if (consuming.has(key)) return unavailable;
  consuming.add(key);
  try {
    const item = (await chrome.storage.session.get(key))[key];
    if (!item) return unavailable;
    if (Date.now() >= item.expires) {
      await discard(key);
      return unavailable;
    }
    const intended = new URL(item.url);
    const caller = new URL(sender.url);
    // Some Chromium versions omit the fragment from a MessageSender URL. The fragment has no authority.
    if (sender.origin !== intended.origin || caller.origin !== intended.origin ||
        caller.pathname !== intended.pathname || caller.search || caller.username || caller.password) return unavailable;
    await discard(key);
    return {ok: true, capture: item.capture};
  } finally {
    consuming.delete(key);
  }
}

chrome.runtime.onMessageExternal.addListener((message, sender, respond) => {
  if (message?.type !== "kestrel-osint.read-capture" || message.version !== 1 || sender.id ||
      !Number.isInteger(sender.tab?.id) || sender.frameId !== 0) return;
  readCapture(sender).then(respond, () => respond({ok: false, error: "This capture is unavailable."}));
  return true;
});

chrome.alarms.onAlarm.addListener(({name}) => {
  if (name.startsWith(PREFIX)) chrome.storage.session.remove(name);
});
chrome.tabs.onRemoved.addListener((id) => { discard(PREFIX + id); });
