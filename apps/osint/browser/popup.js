// Chrome runs this function in the isolated world of the active tab's top-level document.
function readPage() {
  const url = new URL(location.href);
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.href.length > 2048) {
    return {error: "Open an HTTP or HTTPS page with a shareable address up to 2,048 characters."};
  }
  if (!document.body) return {error: "The page has no document body to capture."};

  const archived = document.implementation.createHTMLDocument("");
  const tags = new Set(("article section main header footer nav aside div span p h1 h2 h3 h4 h5 h6 " +
    "ol ul li dl dt dd table caption thead tbody tfoot tr th td strong em b i u small sup sub " +
    "blockquote pre code br hr figure figcaption details summary address abbr mark time a").split(" "));
  const omit = new Set(("script style noscript template head iframe frame object embed svg canvas " +
    "input textarea select option button datalist video audio source img link meta base").split(" "));
  let nodes = 0;
  let characters = 0;
  let missingImages = 0;
  let frames = 0;
  const sizeError = "This page is too large for a browser capture. Save the original file from the site instead.";
  function copy(node, parent, depth) {
    if (++nodes > 150000 || depth > 180) throw new Error(sizeError);
    if (node.nodeType === Node.TEXT_NODE) {
      characters += node.length;
      if (characters > 8 * 1024 * 1024) throw new Error(sizeError);
      parent.appendChild(archived.createTextNode(node.data));
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.localName;
    if (tag === "iframe" || tag === "frame") frames++;
    if (tag === "img" && (!node.complete || !node.naturalWidth)) missingImages++;
    if (omit.has(tag) || node.hidden || node.isContentEditable || node.namespaceURI !== "http://www.w3.org/1999/xhtml") return;
    const style = getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden" || style.contentVisibility === "hidden") return;
    const el = archived.createElement(tags.has(tag) ? tag : "div");
    if (tag === "td" || tag === "th") {
      if (node.colSpan > 1) el.setAttribute("colspan", String(node.colSpan));
      if (node.rowSpan > 1) el.setAttribute("rowspan", String(node.rowSpan));
    }
    parent.appendChild(el);
    for (const child of node.childNodes) copy(child, el, depth + 1);
  }

  try {
    copy(document.body, archived.body, 0);
  } catch (error) {
    return {error: error.message === sizeError ? sizeError : "This page could not be captured."};
  }
  const title = Array.from(document.title).slice(0, 2048).join("");
  archived.title = title;
  const html = "<!doctype html>\n" + archived.documentElement.outerHTML;
  if (new Blob([html]).size > 8 * 1024 * 1024) return {error: sizeError};
  const limitations = [
    "Simplified top-level DOM captured after rendering. Scripts, forms, styles, embedded documents and external resources were omitted.",
  ];
  if (document.title.length > title.length) limitations.push("The page title was shortened to 2,048 characters.");
  if (missingImages) limitations.push(`${missingImages} image(s) had not loaded when the page was captured.`);
  if (frames) limitations.push(`${frames} embedded frame(s) were excluded from the HTML snapshot.`);
  return {url: url.href, title, html, captured_at: new Date().toISOString(), limitations};
}

const element = (id) => document.getElementById(id);
let sourceTab;
let packet;
let objectUrl;
const fail = (message) => { element("status").textContent = message; };

async function prepare() {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab || !/^https?:\/\//i.test(tab.url || "")) {
    fail("Open an HTTP or HTTPS page, then click the capture helper in that tab.");
    return;
  }
  sourceTab = tab;
  element("page").textContent = tab.title || new URL(tab.url).hostname;
  element("capture").disabled = false;
  const {port} = await chrome.storage.local.get("port");
  if (port) element("port").value = String(port);
}

function viewportBytes(dataUrl) {
  const prefix = "data:image/png;base64,";
  if (!dataUrl.startsWith(prefix)) return null;
  const encoded = dataUrl.slice(prefix.length);
  const padding = encoded.endsWith("==") ? 2 : encoded.endsWith("=") ? 1 : 0;
  if (encoded.length * 3 / 4 - padding > 8 * 1024 * 1024 || encoded.length < 32) return null;
  const header = Uint8Array.from(atob(encoded.slice(0, 32)), c => c.charCodeAt(0));
  const size = new DataView(header.buffer);
  if (size.getUint32(16) * size.getUint32(20) > 32000000) return null;
  return encoded;
}

async function capturePage() {
  const button = element("capture");
  button.disabled = true;
  element("status").textContent = "Reading the active page…";
  let changed = false;
  const activation = (info) => { if (info.windowId === sourceTab.windowId && info.tabId !== sourceTab.id) changed = true; };
  const update = (id, info) => { if (id === sourceTab.id && (info.status === "loading" || info.url)) changed = true; };
  chrome.tabs.onActivated.addListener(activation);
  chrome.tabs.onUpdated.addListener(update);
  try {
    const [snapshot] = await chrome.scripting.executeScript({target: {tabId: sourceTab.id}, func: readPage});
    if (!snapshot?.result || snapshot.result.error) throw new Error(snapshot?.result?.error || "The page could not be read.");
    const capture = {format: "kestrel-osint-browser-capture", version: 1, ...snapshot.result, screenshot: null};
    if (element("screenshot").checked) {
      try {
        const png = await chrome.tabs.captureVisibleTab(sourceTab.windowId, {format: "png"});
        capture.screenshot = viewportBytes(png);
        if (!capture.screenshot) {
          capture.limitations.push("Viewport screenshot exceeded the capture limit or was unavailable.");
        } else {
          capture.limitations.push("Screenshot records the visible viewport only.");
        }
      } catch {
        capture.limitations.push("The browser could not take a viewport screenshot.");
      }
    } else {
      capture.limitations.push("The analyst chose to capture the page without a screenshot.");
    }
    // captureVisibleTab addresses a window, not a tab. Discard the result if the page or active tab changed.
    const [active] = await chrome.tabs.query({active: true, windowId: sourceTab.windowId});
    if (changed || active?.id !== sourceTab.id || active.url !== capture.url) {
      throw new Error("The active page changed during capture. Reopen the helper on the intended page.");
    }
    const [verified] = await chrome.scripting.executeScript({
      target: {tabId: sourceTab.id, documentIds: [snapshot.documentId]}, func: () => location.href,
    });
    if (changed || verified?.result !== capture.url) throw new Error("The source page changed. Capture it again.");

    const file = new Blob([JSON.stringify(capture)], {type: "application/json"});
    if (file.size > 32 * 1024 * 1024) throw new Error("This capture exceeds the 32 MiB import limit.");
    packet = capture;
    objectUrl = URL.createObjectURL(file);
    const link = element("file");
    link.href = objectUrl;
    link.download = "page-" + capture.captured_at.replace(/[:.]/g, "-") + ".osintcapture";
    element("options").hidden = true;
    element("delivery").hidden = false;
    element("status").textContent = capture.screenshot ? "Page and viewport captured." : capture.limitations.at(-1);
  } catch (error) {
    fail(error.message || "The browser could not capture this page.");
    button.disabled = false;
  } finally {
    chrome.tabs.onActivated.removeListener(activation);
    chrome.tabs.onUpdated.removeListener(update);
  }
}

async function openInWorkspace() {
  const port = element("port");
  if (!port.reportValidity()) return;
  const button = element("open");
  button.disabled = true;
  try {
    const result = await chrome.runtime.sendMessage({type: "open-capture", port: port.valueAsNumber, capture: packet});
    if (!result?.ok) throw new Error(result?.error || "Could not open the workspace. Save the capture file to import it.");
  } catch (error) {
    fail(error.message);
    button.disabled = false;
  }
}

element("capture").addEventListener("click", capturePage);
element("open").addEventListener("click", openInWorkspace);
window.addEventListener("pagehide", () => { if (objectUrl) URL.revokeObjectURL(objectUrl); });
prepare().catch(() => fail("The active tab is unavailable. Reopen the helper on a webpage."));
