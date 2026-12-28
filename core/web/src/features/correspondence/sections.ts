export function correspondenceSections<T extends { type: string }>(rows: T[], type: string, hidden: string[] = []) {
  const letters = rows.filter((row) => row.type === "letter");
  const email = rows.filter((row) => row.type === "email");
  const other = rows.filter((row) => row.type !== "letter" && row.type !== "email");
  return [
    { title: "Letters", rows: letters, visible: !type || type === "letter" },
    { title: "Email", rows: email, visible: !type || type === "email" },
    { title: "Other correspondence", rows: other, visible: other.length > 0 || !!type && !["letter", "email"].includes(type) },
  ].filter((section) => section.visible && (type || !hidden.includes(section.title)));
}

/** Use the same page for messages and their attachments, respecting server filters. */
export function includeLinkedMessage<T extends { label: string }>(rows: T[], selected: T | undefined, filtered: boolean): T[] {
  if (!selected || filtered || rows.some(row => row.label === selected.label)) return rows;
  return [selected, ...rows];
}

/** Automatically opening a case must respect hidden sections. Explicit links still work. */
export function newestVisibleMessage<T extends { type: string; sent_at: string | null }>(rows: T[], hidden: string[]) {
  const visible = correspondenceSections(rows, "", hidden).flatMap(section => section.rows);
  let newest: T | undefined;
  let latest = -Infinity;
  for (const row of visible) {
    const date = row.sent_at ? Date.parse(row.sent_at) : NaN;
    const time = Number.isNaN(date) ? -Infinity : date;
    if (time >= latest) {
      newest = row;
      latest = time;
    }
  }
  return newest;
}
