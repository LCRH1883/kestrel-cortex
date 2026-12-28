/** A separate view of currently displayed rows. Never move React-owned nodes or
 * reorder the source of a thread, a virtual grid, a numbered list or a form. */
export interface DisplayRow {
  element: HTMLElement;
  text: string;
  cells: string[];
  date?: string;
  position: number;
}
export interface DisplayList {
  preferenceId: string;
  name: string;
  columns: string[];
  rows: DisplayRow[];
}

const excluded = '[hidden],[inert],[aria-hidden="true"],[contenteditable="true"],[role="menu"],[role="listbox"],.rail,.ant-pagination,.ant-dropdown,.ant-table-placeholder,.ant-table-measure-row';
const rowSelector = 'tbody > tr, [role="treeitem"], [role="listitem"], [role="row"], li, .lr, article, [class$="-hit"]:not(.lr-hit), [class$="-entry"], [class$="-record"], [class$="-result"], [class$="-row"], [class*="-row "], [class$="-item"], [class*="-item "], [data-record-row]';
const groupSelector = '[role="list"],[role="tree"],[class$="-rows"],[class$="-list"],[class$="-results"],[data-record-list]';
const compact = (text: string) => text.replace(/\s+/g, " ").trim();

function nameOf(parent: HTMLElement, rows: DisplayRow[], columns: string[]) {
  const section = parent.closest(".ps");
  const panel = parent.closest(".ws-side,.ws-centre,[role=dialog],main");
  const title = parent.getAttribute("aria-label") || parent.closest("table")?.getAttribute("aria-label")
    || section?.querySelector<HTMLElement>(":scope > .ps-head .ps-title")?.innerText
    || panel?.querySelector<HTMLElement>(".ws-head-title, .tb strong, [role=tab][aria-selected=true], h1, h2")?.innerText
    || document.querySelector<HTMLElement>(".page-title h1")?.innerText;
  const sample = columns.filter(Boolean).slice(0, 3).join(" · ") || rows[0].text.slice(0, 48);
  return [title && compact(title), sample].filter(Boolean).join(" — ");
}

export function displayedLists(root: ParentNode): DisplayList[] {
  const groups = new Map<HTMLElement, Set<HTMLElement>>();
  function add(row: HTMLElement) {
    const parent = row.parentElement;
    if (!parent || row.matches(".ant-space-item,.ant-form-item,.ant-row,.ant-select-item,.ant-menu-item") || row.closest(excluded) || !row.getClientRects().length) return;
    if (!groups.has(parent)) groups.set(parent, new Set());
    groups.get(parent)!.add(row);
  }
  for (const row of root.querySelectorAll<HTMLElement>(rowSelector)) {
    if (row.matches(".lr") && row.parentElement?.matches('[role="listitem"], li')) continue;
    add(row);
  }
  for (const group of root.querySelectorAll<HTMLElement>(groupSelector)) {
    if (groups.has(group)) continue;
    for (const child of group.children) {
      if (child instanceof HTMLElement && !child.matches("header,footer,form,script,style")) add(child);
    }
  }
  const lists: DisplayList[] = [];
  const occurrences = new Map<string, number>();
  for (const [parent, nodes] of groups) {
    const rows: DisplayRow[] = [];
    for (const element of nodes) {
      const cells = Array.from(element.querySelectorAll<HTMLElement>(":scope > td, :scope > [role=gridcell]"), c => compact(c.innerText));
      const text = cells.length ? cells.filter(Boolean).join(" · ") : compact(element.innerText);
      if (!text) continue;
      rows.push({ element, text, cells, date: text.match(/\b\d{4}-\d{2}-\d{2}\b/)?.[0], position: rows.length + 1 });
    }
    if (!rows.length || (rows.length === 1 && !parent.matches(groupSelector + ",tbody,ul,ol,.ps-body") &&
      !rows[0].element.matches(".lr,[data-record-row],[role=listitem]"))) continue;
    const table = parent.closest(".ant-table") ?? parent.closest("table");
    const columns = table ? Array.from(table.querySelectorAll<HTMLElement>("thead > tr:first-child > th"), th => compact(th.innerText)) : [];
    // Use layout and column identities, never a sample record or the visible row count.
    const panel = parent.closest(".ws-side,.ws-centre,[role=dialog]");
    const region = panel?.matches(".ws-left") ? "left" : panel?.matches(".ws-right") ? "right" : "main";
    const group = parent.getAttribute("aria-label") || parent.closest(".ps")?.querySelector(".ps-title")?.textContent || "";
    const signature = JSON.stringify([region, parent.classList[0], group, columns]);
    const occurrence = occurrences.get(signature) ?? 0;
    occurrences.set(signature, occurrence + 1);
    lists.push({ preferenceId: signature.slice(0, 160) + occurrence, name: nameOf(parent, rows, columns), columns, rows });
  }
  return lists;
}
