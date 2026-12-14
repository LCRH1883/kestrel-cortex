export type InboxReaderLayout = "right" | "above";

const layoutKey = (username: string) => `caseorg:correspondence:reader-layout:${username}`;

export function readInboxReaderLayout(username: string): InboxReaderLayout {
  try {
    if (localStorage.getItem(layoutKey(username)) === "above") return "above";
  } catch {
    // The inbox still works when browser storage is unavailable.
  }
  return "right";
}

export function saveInboxReaderLayout(username: string, layout: InboxReaderLayout) {
  try {
    localStorage.setItem(layoutKey(username), layout);
  } catch {
    // Keep the current layout for this visit.
  }
}
