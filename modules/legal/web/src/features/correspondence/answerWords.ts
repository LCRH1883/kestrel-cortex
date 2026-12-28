/** Which messages can answer a request in an email, and what is sent when one is chosen. No React. */
interface ThreadMessage { label: string; from: { name: string; address: string }[]; sent_at: string | null }

const senders = (m: ThreadMessage) => m.from.map((p) => (p.address || p.name).toLowerCase());

/** Later messages of the thread from someone other than the one who asked, oldest first. */
export function answerOptions<T extends ThreadMessage>(thread: T[], asked: string): T[] {
  const origin = thread.find((m) => m.label === asked);
  if (!origin) return [];
  const who = senders(origin);
  const at = origin.sent_at ? Date.parse(origin.sent_at) : null;
  return thread.filter((m) => m.label !== asked && !senders(m).some((s) => who.includes(s))
    && (at === null || !m.sent_at || Date.parse(m.sent_at) > at));
}

/** The activity to record; undefined until something is chosen. A letter with files names its current version. */
export function answerValues(choice: string | undefined, other: string | undefined,
  letters: { id: number; versions: { id: number; is_current: boolean }[] }[]): Record<string, unknown> | undefined {
  if (choice === "none") return { kind: "close" };
  const picked = choice === "other" ? other : choice;
  if (!picked) return undefined;
  const id = picked.slice(picked.indexOf(":") + 1);
  if (picked.startsWith("email:")) return { kind: "response", closes: true, email_label: id };
  const versions = letters.find((l) => l.id === Number(id))?.versions ?? [];
  const version = versions.find((v) => v.is_current) ?? versions.at(-1);
  return { kind: "response", closes: true, entry_id: Number(id), ...(version ? { version_id: version.id } : {}) };
}
