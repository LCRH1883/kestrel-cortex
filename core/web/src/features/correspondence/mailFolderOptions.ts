export interface MailFolderRow {
  id: string;
  path: string;
  shared: boolean;
  allowed: boolean;
  total_count: number | null;
  /** Marked as sent mail on this account. */
  sent?: boolean;
  /** Probably the sent mail folder (named Sent / Sent Items, or flagged so by the server). */
  looks_sent?: boolean;
}

export function mailFolderOptions(
  folders: MailFolderRow[], saved: string[], graph: boolean, editing: boolean,
) {
  const options = folders.map((folder) => {
    const idRef = `id:${folder.id}`;
    const value = graph
      ? saved.find((ref) => ref === idRef || ref === folder.id || ref === folder.path) ?? idRef
      : folder.path;
    const allowed = editing || folder.allowed;
    return {
      value,
      disabled: !allowed,
      label: `${folder.path}${folder.shared ? " (shared)" : ""}${folder.total_count == null ? "" : ` · ${folder.total_count}`}${allowed ? "" : " (not allowed)"}`,
    };
  });

  if (!graph && folders.length) return options;

  // Keep saved references usable and removable while discovery is pending or a folder is no longer visible.
  const listed = new Set(options.map(({ value }) => value));
  return options.concat(saved.flatMap((ref, index) => listed.has(ref) ? [] : [{
    value: ref,
    label: graph && ref.startsWith("id:") ? `Saved Outlook folder ${index + 1}` : ref,
    disabled: false,
  }]));
}

const SENT_NAMES = new Set(["sent", "sent items", "sent mail", "sent messages", "sentitems"]);

/** Whether a folder name is a usual name for sent mail ("Sent", "Sent Items", "INBOX.Sent", …). */
export function looksSentName(path: string) {
  const last = path.replace(/\\/g, "/").replace(/\/+$/, "").split("/").pop()!.split(".").pop()!;
  return SENT_NAMES.has(last.trim().toLowerCase()) || SENT_NAMES.has(path.toLowerCase());
}

function sameRef(a: string, b: string, graph: boolean) {
  return graph ? a === b : a.toLowerCase() === b.toLowerCase();
}

function folderForRef(folders: MailFolderRow[], ref: string, graph: boolean) {
  if (!graph) return folders.find((f) => sameRef(f.path, ref, false));
  return folders.find((f) => ref === `id:${f.id}` || ref === f.id || ref === f.path);
}

/**
 * The sent mail folders after the selection changed: folders taken out of the selection are dropped, and a newly
 * selected folder that looks like sent mail is ticked. `seen` holds the folders already considered (and is updated),
 * so a folder the owner unticks stays unticked. Outlook folders wait until their names have loaded.
 */
export function nextSentFolders(
  allowed: string[], sent: string[], folders: MailFolderRow[], graph: boolean, seen: Set<string>,
) {
  const next = sent.filter((ref) => allowed.some((a) => sameRef(a, ref, graph)));
  for (const ref of allowed) {
    if (seen.has(ref)) continue;
    const folder = folderForRef(folders, ref, graph);
    if (!folder && graph && ref.startsWith("id:")) continue;
    seen.add(ref);
    const looks = folder ? folder.looks_sent ?? looksSentName(folder.path) : looksSentName(ref);
    if (looks && !next.some((s) => sameRef(s, ref, graph))) next.push(ref);
  }
  return next;
}
