"""The offline reader page written into a hearing pack as ``reader/index.html``."""

from __future__ import annotations

READER_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Disconnected Hearing Pack Reader</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; font-family: system-ui, -apple-system, sans-serif; color: #111827; background: #f3f4f6; }
  .app { display: flex; flex-direction: column; height: 100%; }
  header { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: #111827; color: #f9fafb; flex-shrink: 0; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  header .meta { font-size: 12px; color: #d1d5db; }
  header .spacer { flex: 1; }
  .badge { font-size: 11px; font-weight: 700; letter-spacing: 0.06em; padding: 3px 8px; border-radius: 3px; }
  .badge-private { background: #991b1b; color: #fee2e2; }
  .badge-shareable { background: #065f46; color: #d1fae5; }
  .hdr-link { color: #93c5fd; font-size: 12px; text-decoration: none; border: 1px solid #374151; padding: 4px 8px; border-radius: 4px; }
  .hdr-link:hover { background: #1f2937; }
  .workspace { display: flex; flex: 1; min-height: 0; }
  aside { width: 370px; max-width: 45vw; background: #fff; border-right: 1px solid #d1d5db; display: flex; flex-direction: column; min-height: 0; }
  .tabs { display: flex; border-bottom: 1px solid #e5e7eb; }
  .tabs button { flex: 1; padding: 9px 6px; border: 0; background: #f9fafb; cursor: pointer; font-size: 12px; font-weight: 600; color: #4b5563; border-bottom: 2px solid transparent; }
  .tabs button.active { background: #fff; color: #111827; border-bottom-color: #2563eb; }
  .controls { padding: 8px 10px; border-bottom: 1px solid #e5e7eb; display: flex; gap: 6px; }
  .controls input { flex: 1; padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 4px; font-size: 13px; }
  .controls button { padding: 6px 10px; border: 1px solid #2563eb; background: #2563eb; color: #fff; border-radius: 4px; font-size: 12px; cursor: pointer; }
  .list { flex: 1; overflow: auto; padding: 6px; }
  .item { padding: 8px 10px; border-radius: 4px; border: 1px solid transparent; cursor: pointer; margin-bottom: 4px; }
  .item:hover { background: #f3f4f6; }
  .item.selected { background: #eff6ff; border-color: #93c5fd; }
  .item-top { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 600; }
  .item-sub { font-size: 12px; color: #4b5563; margin-top: 2px; }
  .item-note { font-size: 11px; color: #6b7280; margin-top: 3px; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  mark { background: #fef08a; padding: 0 2px; border-radius: 2px; }
  main { flex: 1; display: flex; flex-direction: column; min-width: 0; background: #e5e7eb; }
  .viewer-bar { padding: 8px 14px; background: #fff; border-bottom: 1px solid #d1d5db; font-size: 13px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .viewer-bar .pill { background: #f3f4f6; padding: 2px 7px; border-radius: 3px; font-size: 12px; }
  .viewer-frame { flex: 1; border: 0; width: 100%; height: 100%; background: #525659; }
  .empty { padding: 24px; color: #6b7280; font-size: 13px; text-align: center; }
  .files { margin: 4px 0 0; padding: 0 0 0 16px; font-size: 12px; }
  .files a { color: #1d4ed8; }
</style>
</head>
<body>
<div class="app">
  <header>
    <div>
      <h1 id="pack-title">Loading hearing pack...</h1>
      <div class="meta" id="pack-meta"></div>
    </div>
    <span class="spacer"></span>
    <span id="pack-badge" class="badge"></span>
    <a class="hdr-link" href="/api/reverse-index" target="_blank" rel="noopener">Printable Reverse Index</a>
  </header>
  <div class="workspace">
    <aside>
      <div class="tabs" role="tablist">
        <button id="tab-binder" class="active" type="button">Binder / Reverse</button>
        <button id="tab-docs" type="button">Documents</button>
        <button id="tab-search" type="button">Full-Text Search</button>
        <button id="tab-analysis" type="button">Analysis</button>
      </div>
      <div class="controls">
        <input id="query-input" type="search" placeholder="Filter by vol, tab, leaf, label, alias...">
        <button id="query-btn" type="button" style="display:none">Search</button>
      </div>
      <div class="list" id="list-pane"></div>
    </aside>
    <main>
      <div class="viewer-bar" id="viewer-bar">
        <span>Select a leaf, document, or search hit to view its PDF page.</span>
      </div>
      <iframe id="pdf-frame" name="pdf-frame" class="viewer-frame" title="PDF Viewer"></iframe>
    </main>
  </div>
</div>
<script>
(function() {
  let packIndex = null;
  let activeTab = "binder";
  let selectedKey = null;

  const titleEl = document.getElementById("pack-title");
  const metaEl = document.getElementById("pack-meta");
  const badgeEl = document.getElementById("pack-badge");
  const listEl = document.getElementById("list-pane");
  const inputEl = document.getElementById("query-input");
  const searchBtn = document.getElementById("query-btn");
  const barEl = document.getElementById("viewer-bar");
  const frameEl = document.getElementById("pdf-frame");

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function openLeaf(leaf) {
    selectedKey = leaf.volume + ":" + leaf.leaf;
    const parts = [
      '<span class="pill mono">Vol ' + leaf.volume + ' · Tab ' + esc(leaf.tab || "-") + ' · Leaf ' + leaf.leaf + '</span>'
    ];
    if (leaf.printed_label) {
      parts.push('<span class="pill mono">Printed: ' + esc(leaf.printed_label) + '</span>');
    }
    if (leaf.label) {
      parts.push('<span class="pill mono">' + esc(leaf.label) + ' v' + leaf.version + ' · PDF p. ' + leaf.source_page + '</span>');
    }
    if (leaf.aliases && leaf.aliases.length) {
      parts.push('<span class="pill">' + esc(leaf.aliases.join(", ")) + '</span>');
    }
    if (leaf.title) {
      parts.push('<strong>' + esc(leaf.title) + '</strong>');
    }
    if (leaf.note) {
      parts.push('<span class="pill">Note: ' + esc(leaf.note) + '</span>');
    }
    if (leaf.claims && leaf.claims.length) {
      const cText = leaf.claims.map(c => ((c.id || "") + " " + (c.title || "")).trim()).join("; ");
      parts.push('<span class="pill">Claims: ' + esc(cText) + '</span>');
    }
    barEl.innerHTML = parts.join("");
    if (leaf.pdf && leaf.source_page) {
      frameEl.src = "/" + leaf.pdf + "#page=" + leaf.source_page;
    } else {
      frameEl.removeAttribute("src");
    }
  }

  function renderBinder() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const leaves = packIndex.leaves.filter(l => {
      if (!q) return true;
      const hay = [
        "vol " + l.volume, "tab " + l.tab, "leaf " + l.leaf,
        l.printed_label, l.label, l.title, (l.aliases || []).join(" "), l.note || ""
      ].join(" ").toLowerCase();
      return hay.includes(q);
    });
    if (!leaves.length) {
      listEl.innerHTML = '<div class="empty">No matching binder leaves.</div>';
      return;
    }
    listEl.innerHTML = leaves.map((l, idx) => {
      const key = l.volume + ":" + l.leaf;
      const sel = key === selectedKey ? " selected" : "";
      const src = l.label ? (esc(l.label) + " v" + l.version + " p." + l.source_page) : esc(l.kind);
      const noteLine = l.note ? '<div class="item-note">' + esc(l.note) + '</div>' : "";
      return '<div class="item' + sel + '" data-idx="' + idx + '">' +
        '<div class="item-top"><span class="mono">Vol ' + l.volume + ' · Tab ' + esc(l.tab || "-") + ' · Leaf ' + l.leaf +
        (l.printed_label ? ' (p. ' + esc(l.printed_label) + ')' : '') + '</span><span class="mono">' + src + '</span></div>' +
        '<div class="item-sub">' + esc(l.title || l.kind) + (l.aliases && l.aliases.length ? ' · ' + esc(l.aliases.join(", ")) : '') + '</div>' +
        noteLine + '</div>';
    }).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const leaf = leaves[Number(el.getAttribute("data-idx"))];
        openLeaf(leaf);
        renderBinder();
      });
    });
  }

  function renderDocs() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const docs = packIndex.documents.filter(d => {
      if (!q) return true;
      const hay = [d.label, d.title, (d.aliases || []).join(" ")].join(" ").toLowerCase();
      return hay.includes(q);
    });
    if (!docs.length) {
      listEl.innerHTML = '<div class="empty">No matching documents.</div>';
      return;
    }
    listEl.innerHTML = docs.map((d, idx) => {
      const pages = (d.pages_included || []).join(", ");
      return '<div class="item" data-idx="' + idx + '">' +
        '<div class="item-top"><span class="mono">' + esc(d.label) + ' v' + d.version + '</span>' +
        '<span class="mono">' + esc((d.aliases || []).join(", ")) + '</span></div>' +
        '<div class="item-sub">' + esc(d.title) + '</div>' +
        '<div class="item-note">Included PDF pages: ' + esc(pages) + '</div></div>';
    }).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const doc = docs[Number(el.getAttribute("data-idx"))];
        const firstLeaf = packIndex.leaves.find(l => l.label === doc.label && l.version === doc.version);
        if (firstLeaf) openLeaf(firstLeaf);
      });
    });
  }

  function renderAnalysis() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const items = (packIndex.analysis || []).filter(a => {
      if (!q) return true;
      return [a.local_id, a.title, a.kind_label].join(" ").toLowerCase().includes(q);
    });
    if (!items.length) {
      listEl.innerHTML = '<div class="empty">No analysis exports in this pack.</div>';
      return;
    }
    listEl.innerHTML = items.map(a =>
      '<div class="item"><div class="item-top"><span class="mono">' + esc(a.local_id) + '</span>' +
      '<span>' + esc(a.kind_label) + '</span></div>' +
      '<div class="item-sub">' + esc(a.title) + '</div>' +
      '<div class="item-note">' + esc(a.audience_label) + ' · frozen ' + esc(a.frozen_at || "") +
      (a.binder_edition ? ' · ' + esc(a.binder_edition) : '') + '</div>' +
      '<ul class="files">' + a.files.map(f =>
        '<li><a href="/' + esc(f.path) + '" target="pdf-frame">' + esc(f.name) + '</a></li>').join("") +
      '</ul></div>'
    ).join("");
  }

  async function runSearch() {
    const q = inputEl.value.trim();
    if (!q) {
      listEl.innerHTML = '<div class="empty">Enter search terms to query the offline SQLite FTS5 index.</div>';
      return;
    }
    const res = await fetch("/api/search?q=" + encodeURIComponent(q));
    const data = await res.json();
    const hits = data.results || [];
    if (!hits.length) {
      listEl.innerHTML = '<div class="empty">No search hits for "' + esc(q) + '".</div>';
      return;
    }
    listEl.innerHTML = hits.map((h, idx) =>
      '<div class="item" data-idx="' + idx + '">' +
      '<div class="item-top"><span class="mono">' + esc(h.label || "Note") + (h.page ? " p." + h.page : "") + '</span>' +
      '<span class="mono">Tab ' + esc(h.tab || "-") + ' · Leaf ' + esc(h.leaf) + '</span></div>' +
      '<div class="item-sub">' + esc(h.title || "") + '</div>' +
      '<div class="item-note">' + (h.snippet || "") + '</div></div>'
    ).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const h = hits[Number(el.getAttribute("data-idx"))];
        const exp = (packIndex.analysis || []).find(a => a.local_id === h.label);
        if (exp && exp.main) {
          barEl.innerHTML = '<span class="pill mono">' + esc(exp.local_id) + '</span><strong>' + esc(exp.title) + '</strong>';
          frameEl.src = "/" + exp.main;
          return;
        }
        const match = packIndex.leaves.find(l => String(l.leaf) === String(h.leaf) && l.tab === h.tab);
        if (match) openLeaf(match);
      });
    });
  }

  function switchTab(next) {
    activeTab = next;
    document.getElementById("tab-binder").classList.toggle("active", next === "binder");
    document.getElementById("tab-docs").classList.toggle("active", next === "docs");
    document.getElementById("tab-search").classList.toggle("active", next === "search");
    document.getElementById("tab-analysis").classList.toggle("active", next === "analysis");
    searchBtn.style.display = next === "search" ? "" : "none";
    inputEl.placeholder = next === "search"
      ? "Search full text (SQLite FTS5)..."
      : "Filter by vol, tab, leaf, label, alias...";
    if (next === "binder") renderBinder();
    else if (next === "docs") renderDocs();
    else if (next === "analysis") renderAnalysis();
    else runSearch();
  }

  document.getElementById("tab-binder").addEventListener("click", () => switchTab("binder"));
  document.getElementById("tab-docs").addEventListener("click", () => switchTab("docs"));
  document.getElementById("tab-search").addEventListener("click", () => switchTab("search"));
  document.getElementById("tab-analysis").addEventListener("click", () => switchTab("analysis"));
  searchBtn.addEventListener("click", runSearch);
  inputEl.addEventListener("input", () => {
    if (activeTab === "binder") renderBinder();
    else if (activeTab === "docs") renderDocs();
    else if (activeTab === "analysis") renderAnalysis();
  });
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && activeTab === "search") runSearch();
  });

  fetch("/api/index").then(r => r.json()).then(data => {
    packIndex = data;
    titleEl.textContent = data.binder.title + " — Edition " + data.edition.number;
    metaEl.textContent = data.proceeding.code + " · " + data.proceeding.title +
      (data.proceeding.court_file_number ? " · " + data.proceeding.court_file_number : "");
    const isPriv = data.audience === "private";
    badgeEl.textContent = isPriv ? "PRIVATE — DO NOT DISTRIBUTE" : "SHAREABLE COURT EDITION";
    badgeEl.className = "badge " + (isPriv ? "badge-private" : "badge-shareable");
    renderBinder();
    const firstSource = data.leaves.find(l => l.pdf && l.source_page);
    if (firstSource) openLeaf(firstSource);
  });
})();
</script>
</body>
</html>
"""
