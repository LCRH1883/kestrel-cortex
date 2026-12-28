// Layout audit: nothing a user needs may sit outside the window, be cut off, or be covered.
//
//   node layout-audit.mjs [base-url] [out-dir] [--quick] [--no-dialogs]
//
// For every screen, at several window sizes (including a 200% zoom equivalent), it opens the details
// panel, walks each panel tab, and checks every visible control:
//   off-window  – the control lies outside the window
//   clipped     – a parent that does not scroll cuts part of it off
//   covered     – another element sits on top of its centre (e.g. an open dropdown over a button)
//   panel-hscroll / page-hscroll – a side panel or the page scrolls sideways
// It drags the right divider to check that the details panel widens, and opens the dialogs reached from
// "…" buttons and row menus: their title and buttons must be in view, and every dropdown inside must stay in
// the window without covering the dialog's main button. It never presses OK. Uses synthetic seed data only.
//
// The rules it holds the app to (WCAG 2.2 1.4.10 Reflow and 2.4.11 Focus Not Obscured):
// - the details panel widens from its divider into the centre, up to the shell maximum;
// - side-panel contents wrap to the panel; only tables, timelines, maps and editors scroll sideways;
// - a dialog fits the window: its title and buttons stay in view and only its body scrolls;
// - an open dropdown never stays over the button that finishes the task.
//
// --only=<text> runs only the screens whose path contains <text>.
// Setup and run as acceptance.mjs (Playwright outside the repo). Login: DEMO_USERNAME / DEMO_PASSWORD,
// else admin / admin (scratch stacks). Writes layout-audit.json; exits 1 when any error is found.
import fs from "node:fs";
import { chromium } from "playwright";

const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const BASE = args[0] ?? "http://localhost:5173";
const OUT = args[1] ?? "out";
const QUICK = process.argv.includes("--quick");
const DIALOGS = !process.argv.includes("--no-dialogs");
const ONLY = process.argv.find((a) => a.startsWith("--only="))?.slice(7); // run screens whose path contains this
const CODE = process.env.CASE_CODE ?? "C1";
fs.mkdirSync(OUT, { recursive: true });

// 1440 and 1280: desktop; 1024: small laptop; 800×600: a 1600px window at 200% zoom (WCAG 1.4.4).
const SIZES = QUICK ? [[1280, 800], [800, 600]] : [[1440, 900], [1280, 800], [1024, 720], [800, 600]];
const C = `/c/${CODE}`;
const ROUTES = [
  C, `${C}/case`, `${C}/documents`, `${C}/claims`, `${C}/applications`, `${C}/evidence`, `${C}/drafts`,
  `${C}/binders`, `${C}/chronology`, `${C}/authorities`, `${C}/legislation`, `${C}/analysis/overview`,
  `${C}/analysis/matrix`, `${C}/analysis/map`, `${C}/analysis/incidents`, `${C}/analysis/timeline`,
  `${C}/analysis/proof`, `${C}/analysis/key-events`, `${C}/analysis/gaps`, `${C}/analysis/documents`,
  `${C}/analysis/suggestions`, `${C}/analysis/exports`, `${C}/analysis/storyline`, `${C}/search?q=approval`,
  `${C}/tasks`, `${C}/ai`, `${C}/letters`, `${C}/correspondence`, `${C}/chats`, `${C}/chats/timeline`,
  `${C}/chats/compare`, `${C}/people`, `${C}/inbox`, "/people", "/inbox", "/correspondence/inbox", "/health",
  "/settings",
];
// A "…" button opens a dialog. Skip ones that open the system file picker or leave the app.
const SKIP_DIALOG = /import|upload|choose file|add files|sign out|print|download|open in new/i;

/** Runs in the page: every visible control that is off-window, cut off or covered. */
function inspect() {
  const vw = innerWidth, vh = innerHeight;
  const name = (el) => (el.getAttribute("aria-label") || el.textContent || el.getAttribute("placeholder") || el.title || "")
    .trim().replace(/\s+/g, " ").slice(0, 50);
  const path = (el) => {
    const out = [];
    for (let n = el, i = 0; n && n !== document.body && i < 4; n = n.parentElement, i++) {
      const cls = [...n.classList].filter((c) => !/^css-/.test(c)).slice(0, 2).join(".");
      out.unshift(n.tagName.toLowerCase() + (cls ? "." + cls : ""));
    }
    return out.join(" > ");
  };
  const region = (el) =>
    el.closest(".ant-modal") ? "dialog" : el.closest(".ant-drawer") ? "drawer" : el.closest(".ws-right") ? "right"
      : el.closest(".ws-left") ? "left" : el.closest(".ws-centre") ? "centre" : el.closest(".page-head, .page-tabs") ? "header"
        : el.closest(".an-tools") ? "tools" : el.closest(".rail") ? "rail" : "page";
  // Wide data and drawings may scroll sideways inside their own region (WCAG 1.4.10 exception).
  const twoD = ".ant-table-content, .ant-table-body, .vis-timeline, .react-flow, canvas, .cm-editor, .ProseMirror, .superdoc, pre, .ke-table, .mp-table, .chr-scroll, .u4-scroll, .pw-scroll, .an-body, .ant-tabs-nav-wrap, .rail";
  const hidden = (el) => !!el.closest("[hidden], [inert], [aria-hidden=true], .ant-tabs-tabpane-hidden, .ant-select-dropdown-hidden, .ant-dropdown-hidden, .ant-popover-hidden, .ant-tooltip, .ant-modal-wrap[style*='display: none']");
  const issues = [];
  // While a dialog or drawer is open the page behind it is out of reach on purpose: check only the top layer.
  const layers = [...document.querySelectorAll(".ant-modal-wrap, .ant-drawer-open")].filter((w) => w.getBoundingClientRect().width > 0 && getComputedStyle(w).display !== "none");
  const scope = layers.at(-1) ?? document;
  const controls = scope.querySelectorAll(
    "button, a[href], input:not([type=hidden]):not([type=file]), textarea, select, [role=button], [role=tab], [role=menuitem], [role=option], .ant-select, .ant-segmented-item, .ant-checkbox-wrapper, .ant-radio-wrapper, .ant-switch",
  );
  for (const el of controls) {
    if (el.closest(".ant-select") && !el.matches(".ant-select")) continue;
    if (el.matches("input") && el.closest(".ant-checkbox-wrapper, .ant-radio-wrapper, .ant-switch")) continue;
    const b = el.getBoundingClientRect();
    if (b.width < 2 || b.height < 2 || hidden(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.opacity === "0") continue;
    // Visible part: the box cut by every clipping parent and by the window.
    let l = b.left, r = b.right, t = b.top, bt = b.bottom, clippedBy = null, scrolledAway = false, inTwoD = !!el.closest(twoD);
    for (let a = el.parentElement; a && a !== document.documentElement; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowX === "visible" && s.overflowY === "visible") continue;
      const ab = a.getBoundingClientRect();
      const nl = Math.max(l, ab.left), nr = Math.min(r, ab.right), nt = Math.max(t, ab.top), nb = Math.min(bt, ab.bottom);
      const scrollsX = /auto|scroll/.test(s.overflowX), scrollsY = /auto|scroll/.test(s.overflowY);
      if (nr - nl < 1 || nb - nt < 1) { scrolledAway = scrollsX || scrollsY; if (!scrolledAway) clippedBy = clippedBy ?? a; l = r = t = bt = 0; break; }
      if ((nl > l + 1 || nr < r - 1) && !clippedBy && !(scrollsX && inTwoD)) clippedBy = a;
      if ((nt > t + 1 || nb < bt - 1) && !scrollsY && !clippedBy && !/clamp|ellipsis/.test(a.className)) clippedBy = a;
      l = nl; r = nr; t = nt; bt = nb;
    }
    if (scrolledAway) continue;
    const where = { region: region(el), name: name(el), el: path(el) };
    if (b.right > vw + 1 || b.left < -1 || b.bottom > vh + 1 && !scrolledAway && r - l < 1) {
      if (!inTwoD) issues.push({ kind: "off-window", ...where, box: [b.left, b.top, b.right, b.bottom].map(Math.round) });
      continue;
    }
    if (clippedBy && !inTwoD) {
      const overflowsSide = clippedBy.matches(".ws-side, .ws-body, .ant-tabs-content, .ant-modal-body, .ant-drawer-body");
      issues.push({ kind: "clipped", ...where, by: path(clippedBy), sideways: overflowsSide });
      continue;
    }
    if (r - l < 4 || bt - t < 4) continue;
    // Covered: whatever is on top at the centre of the visible part must be the control or inside it.
    // A link that wraps onto two lines is checked at the centre of its first piece, not of its whole box.
    const piece = el.getClientRects()[0] ?? b;
    const px = Math.min(Math.max(piece.left + piece.width / 2, l + 1), r - 1);
    const py = Math.min(Math.max(piece.top + piece.height / 2, t + 1), bt - 1);
    const top = document.elementFromPoint(px, py);
    // A sticky header or scrollbar over a row that scrolls under it is fine: scrolling brings the row back.
    const sticky = (n) => { for (let i = 0; n && i < 4; n = n.parentElement, i++) if (getComputedStyle(n).position === "sticky") return true; return false; };
    if (top && !el.contains(top) && !top.contains(el) && !(el.htmlFor && top.closest(`label[for="${el.id}"]`)) && !sticky(top)) {
      const over = top.closest(".ant-select-dropdown, .ant-dropdown, .ant-popover, .ant-modal-wrap, .ant-drawer, .ant-message, .ant-notification") ?? top;
      if (!over.closest(".ant-tooltip") && !el.closest(".ant-modal-wrap") === !over.closest(".ant-modal-wrap") || over.matches(".ant-select-dropdown, .ant-dropdown, .ant-popover"))
        issues.push({ kind: "covered", ...where, by: path(over) });
    }
  }
  for (const side of document.querySelectorAll(".ws-side:not([hidden]) .ws-body, .ws-side:not([hidden]) .ant-tabs-content-active, .ant-modal-body, .ant-drawer-body")) {
    if (side.scrollWidth > side.clientWidth + 2) issues.push({ kind: "panel-hscroll", region: region(side), el: path(side), by: `${side.scrollWidth}>${side.clientWidth}` });
  }
  const se = document.scrollingElement, main = document.querySelector(".app-main");
  if (se.scrollWidth > vw + 1 || main && main.scrollWidth > main.clientWidth + 1) issues.push({ kind: "page-hscroll", region: "page", el: "app" });
  for (const m of document.querySelectorAll(".ant-modal-wrap:not([style*='display: none']) .ant-modal-container")) {
    const b = m.getBoundingClientRect();
    if (b.bottom > vh + 1 || b.top < -1 || b.right > vw + 1 || b.left < -1) issues.push({ kind: "dialog-off-window", region: "dialog", el: path(m), box: [b.left, b.top, b.right, b.bottom].map(Math.round) });
  }
  return issues;
}

const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.on("filechooser", (fc) => fc.setFiles([]).catch(() => {}));
await page.goto(BASE + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME ?? "admin");
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD ?? "admin");
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const findings = [];
const record = (route, size, view, issues) => {
  for (const i of issues) findings.push({ route, size: size.join("x"), view, ...i });
};
const settle = async (ms = 350) => {
  await page.waitForLoadState("networkidle", { timeout: 6000 }).catch(() => {});
  await page.waitForTimeout(ms);
};
// The first item of the centre list, else of the left list (a centre row opens the details panel).
async function firstRow() {
  for (const sel of [".ws-centre .ant-table-tbody tr.ant-table-row:visible", ".ws-centre .lr:visible", ".ws-left .lr:visible"]) {
    const row = page.locator(sel).first();
    if (await row.count()) return row;
  }
  return page.locator(".ws-centre .lr:visible").first();
}
// Screens whose seeded list starts empty: show a queue that holds the seeded items.
const PREPARE = {
  "/correspondence/inbox": async () => {
    await page.locator(".ws-left button.lr:visible").filter({ hasText: /^All/ }).first().click({ timeout: 2000 }).catch(() => {});
    await settle();
  },
};
const closeLayers = async () => {
  for (let i = 0; i < 3; i++) await page.keyboard.press("Escape").catch(() => {});
  await page.waitForTimeout(250);
};

async function auditTabs(route, size, side) {
  const tabs = page.locator(`.ws-${side}:not([hidden]) .ws-pills-list [role="tab"]`);
  const n = await tabs.count();
  if (!n) return record(route, size, side === "right" ? "details" : "left", await page.evaluate(inspect));
  for (let i = 0; i < n; i++) {
    const tab = tabs.nth(i);
    const label = (await tab.innerText().catch(() => "")).trim();
    if (!(await tab.isVisible())) continue;
    await tab.click({ timeout: 2000 }).catch(() => {});
    await settle();
    record(route, size, `${side}: ${label}`, await page.evaluate(inspect));
  }
}

async function auditWiden(route, size) {
  const dragger = page.locator(".ws-split > .ant-splitter-bar .ant-splitter-bar-dragger").last();
  const right = page.locator(".ws-right:not([hidden])");
  if (!(await right.count()) || !(await dragger.count())) return;
  const before = (await right.boundingBox())?.width ?? 0;
  const centreBefore = (await page.locator(".ws-centre").boundingBox())?.width ?? 0;
  const max = Number(await dragger.getAttribute("aria-valuemax")) || 0;
  const bb = await dragger.boundingBox();
  if (!bb) return;
  await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
  await page.mouse.down();
  await page.mouse.move(bb.x - 260, bb.y + bb.height / 2, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(300);
  const after = (await right.boundingBox())?.width ?? 0;
  // It must grow unless it is already at its limit or the centre is already at its minimum (480px in the shell).
  if (after < before + 40 && before < max - 40 && centreBefore > 480 + 60)
    record(route, size, "details", [{ kind: "cannot-widen", region: "right", el: "divider", by: `${Math.round(before)}→${Math.round(after)} of ${max}` }]);
  const edge = await page.evaluate(() => document.querySelector(".ws-split")?.getBoundingClientRect().right ?? 0);
  if (edge > size[0] + 1) record(route, size, "details", [{ kind: "off-window", region: "right", el: "panel after widening" }]);
  await dragger.dblclick().catch(() => {}); // back to the default width
  await page.waitForTimeout(200);
}

async function auditDialog(route, size, via) {
  const wrap = page.locator(".ant-modal-wrap:visible, .ant-drawer-open").last();
  if (!(await wrap.isVisible().catch(() => false))) return false;
  await page.waitForTimeout(400);
  console.log(`     dialog: ${via}`);
  record(route, size, `dialog: ${via}`, await page.evaluate(inspect));
  // Every dropdown in the dialog: it stays in the window and leaves the main button usable once a choice is made.
  const selects = wrap.locator(".ant-select:visible:not(.ant-select-disabled)");
  const count = Math.min(await selects.count(), 6);
  for (let i = 0; i < count; i++) {
    await selects.nth(i).click({ timeout: 1500 }).catch(() => {});
    await page.waitForTimeout(300);
    const pop = await page.evaluate(() => {
      const d = [...document.querySelectorAll(".ant-select-dropdown")].find((e) => !e.classList.contains("ant-select-dropdown-hidden") && e.getBoundingClientRect().height > 0);
      if (!d) return null;
      const b = d.getBoundingClientRect();
      return b.bottom > innerHeight + 1 || b.top < -1 || b.right > innerWidth + 1 || b.left < -1 ? [b.left, b.top, b.right, b.bottom].map(Math.round) : "ok";
    });
    if (Array.isArray(pop)) record(route, size, `dialog: ${via}`, [{ kind: "dropdown-off-window", region: "dialog", el: `dropdown ${i + 1}`, box: pop }]);
    const option = page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option:not(.ant-select-item-option-disabled)").first();
    if (await option.count()) {
      await option.click({ timeout: 1500 }).catch(() => {});
      await page.waitForTimeout(250);
      const blocked = await page.evaluate(() => {
        const btn = [...document.querySelectorAll(".ant-modal-wrap .ant-modal-footer .ant-btn-primary, .ant-modal-wrap .ant-btn-primary")].filter((b) => b.getBoundingClientRect().width > 0).pop();
        if (!btn) return null;
        const r = btn.getBoundingClientRect();
        const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return top && !btn.contains(top) ? (top.closest(".ant-select-dropdown") ? "an open dropdown" : top.className?.toString().slice(0, 60)) : null;
      });
      if (blocked) record(route, size, `dialog: ${via}`, [{ kind: "covered", region: "dialog", name: "main button", el: "after choosing an option", by: blocked }]);
    }
    await page.keyboard.press("Escape").catch(() => {});
    await page.waitForTimeout(200);
    if (!(await wrap.isVisible().catch(() => false))) break; // Escape closed the dialog itself
  }
  await closeLayers();
  return true;
}

async function auditDialogs(route, size) {
  const seen = new Set();
  // Dialogs from "…" buttons on the screen.
  const buttons = page.locator("button:visible, [role=button]:visible");
  const n = await buttons.count();
  const names = [];
  for (let i = 0; i < n; i++) {
    const t = ((await buttons.nth(i).getAttribute("aria-label")) || (await buttons.nth(i).innerText().catch(() => ""))).trim();
    if (t.endsWith("…") && !SKIP_DIALOG.test(t) && !names.includes(t)) names.push(t);
  }
  for (const t of names.slice(0, 8)) {
    const btn = page.locator("button:visible, [role=button]:visible").filter({ hasText: t }).first();
    await btn.click({ timeout: 1500 }).catch(() => {});
    await page.waitForTimeout(500);
    if (await auditDialog(route, size, t)) seen.add(t);
    await closeLayers();
  }
  // Dialogs from the first row's context menu, including its submenus (e.g. Move to → Another case…).
  const menu = ".ant-dropdown:not(.ant-dropdown-hidden)";
  const start = new URL(page.url()).pathname;
  const openMenu = async () => {
    if (new URL(page.url()).pathname !== start) { // a dialog took us elsewhere: come back
      await page.goto(BASE + route, { waitUntil: "domcontentloaded" }).catch(() => {});
      await settle(500);
      await PREPARE[route]?.();
    }
    const row = await firstRow();
    if (!(await row.count())) return false;
    await row.click({ button: "right", timeout: 1500 }).catch(() => {});
    await page.waitForTimeout(300);
    return true;
  };
  if (!(await openMenu())) return;
  const entries = [];
  for (const raw of await page.locator(`${menu} [role=menuitem]`).allInnerTexts().catch(() => [])) entries.push([raw.trim()]);
  for (const parent of await page.locator(`${menu} .ant-dropdown-menu-submenu-title`).allInnerTexts().catch(() => [])) {
    await page.locator(`${menu} .ant-dropdown-menu-submenu-title`).filter({ hasText: parent.trim() }).first().hover().catch(() => {});
    await page.waitForTimeout(400);
    for (const child of await page.locator(".ant-dropdown-menu-sub [role=menuitem]:visible").allInnerTexts().catch(() => []))
      entries.push([parent.trim(), child.trim()]);
  }
  await closeLayers();
  const wanted = entries.filter((e) => e.at(-1).endsWith("…") && !SKIP_DIALOG.test(e.at(-1)) && !seen.has(e.join(" → ")));
  for (const entry of wanted.slice(0, 10)) {
    if (!(await openMenu())) break;
    if (entry.length === 2) {
      await page.locator(`${menu} .ant-dropdown-menu-submenu-title`).filter({ hasText: entry[0] }).first().hover().catch(() => {});
      await page.waitForTimeout(400);
      await page.locator(".ant-dropdown-menu-sub [role=menuitem]:visible").filter({ hasText: entry[1] }).first().click({ timeout: 1500 }).catch(() => {});
    } else {
      await page.locator(`${menu} [role=menuitem]`).filter({ hasText: entry[0] }).first().click({ timeout: 1500 }).catch(() => {});
    }
    await page.waitForTimeout(500);
    await auditDialog(route, size, `menu: ${entry.join(" → ")}`);
    await closeLayers();
  }
}

for (const route of ROUTES.filter((r) => !ONLY || r.includes(ONLY))) {
  for (const size of SIZES) {
    await page.setViewportSize({ width: size[0], height: size[1] });
    await page.goto(BASE + route, { waitUntil: "domcontentloaded" }).catch(() => {});
    await settle(600);
    await PREPARE[route]?.();
    const row = await firstRow();
    if (await row.count()) { await row.click({ timeout: 2000 }).catch(() => {}); await settle(); }
    const reopen = page.locator('[data-reopen="right"]');
    if (await reopen.count()) { await reopen.click().catch(() => {}); await settle(); }
    record(route, size, "screen", await page.evaluate(inspect));
    await auditTabs(route, size, "right");
    if (size[0] >= 1280) await auditTabs(route, size, "left");
    if (size[0] >= 1024) await auditWiden(route, size);
    if (DIALOGS && (size[0] === 1280 || size[0] === 800)) await auditDialogs(route, size);
    await closeLayers();
    const mine = findings.filter((f) => f.route === route && f.size === size.join("x")).length;
    console.log(`${mine ? "FAIL" : "ok  "} ${route} @${size.join("x")}${mine ? ` — ${mine} issue(s)` : ""}`);
  }
}

// One line per distinct problem.
const groups = new Map();
for (const f of findings) {
  const key = [f.route.replace(C, ""), f.kind, f.view, f.region, f.el, f.by ?? ""].join(" | ");
  const g = groups.get(key) ?? { ...f, sizes: new Set(), names: new Set() };
  g.sizes.add(f.size);
  if (f.name) g.names.add(f.name);
  groups.set(key, g);
}
const summary = [...groups.values()].map((g) => ({
  route: g.route, kind: g.kind, view: g.view, region: g.region, el: g.el, by: g.by, sizes: [...g.sizes], names: [...g.names].slice(0, 5),
}));
fs.writeFileSync(`${OUT}/layout-audit.json`, JSON.stringify({ base: BASE, sizes: SIZES, summary, findings }, null, 1));
console.log(`\n${summary.length} distinct problem(s), ${findings.length} finding(s). Details: ${OUT}/layout-audit.json`);
for (const s of summary) console.log(`- ${s.route} · ${s.view} · ${s.kind} · ${s.region} · ${s.el}${s.by ? ` (by ${s.by})` : ""} @${s.sizes.join(",")}${s.names.length ? ` — ${s.names.join(" / ")}` : ""}`);
await browser.close();
process.exit(summary.length ? 1 : 0);
