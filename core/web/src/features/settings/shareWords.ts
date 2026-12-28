/** Words and checks for "Share on my network". Pure functions, so they can be tested with node --test. */
import type { ShareInvite, SharedComputer, ShareStatus } from "./shareBridge";
import { parseSection, type SectionKey } from "./settingsTypes.ts";

export const HOST_ONLY = "Change this on the computer that shares its app.";

export const STATE: Record<ShareStatus["state"], { word: string; tone: "ok" | "info" | "bad" | "neutral" }> = {
  off: { word: "Off", tone: "neutral" },
  starting: { word: "Starting", tone: "info" },
  on: { word: "On", tone: "ok" },
  problem: { word: "Problem", tone: "bad" },
};

/** The desktop app rejects with a plain sentence, not with an Error. */
export function problemText(error: unknown): string {
  if (typeof error === "string" && error.trim()) return error;
  if (error instanceof Error && error.message) return error.message;
  return "That didn't work. Try again.";
}

export function withPort(address: string, port: number | null): string {
  return port ? `${address}:${port}` : address;
}

/** The invite while it can still be used. */
export function liveInvite(invite: ShareInvite | null, now: number): ShareInvite | null {
  return invite && Date.parse(invite.expires_at) > now ? invite : null;
}

/** Connected ones first, then the most recently seen, then by name. */
export function orderComputers(list: SharedComputer[]): SharedComputer[] {
  const seen = (c: SharedComputer) => (c.last_seen ? Date.parse(c.last_seen) : 0);
  return [...list].sort(
    (a, b) => Number(b.connected) - Number(a.connected) || seen(b) - seen(a) || a.name.localeCompare(b.name),
  );
}

export function lastConnected(c: SharedComputer, date: (iso: string) => string): string {
  return c.last_seen ? `Last connected ${date(c.last_seen)}` : "Not connected yet";
}

/** Only what is certain without reading the code: the desktop app checks the rest. */
export function inviteProblem(code: string): string | null {
  const plain = code.replace(/[\s-]/g, "").toUpperCase();
  if (!plain) return "Paste the invite code.";
  if (!/^C[O0]RTEX/.test(plain)) return "This is not an invite code. It starts with CORTEX.";
  // 38 bytes (no address in the code) are 61 characters of base32.
  if (plain.length - "CORTEX".length < 61) return "Part of the code is missing. Copy all of it.";
  return null;
}

const HOST_NAME = /^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$/i;

/** An IPv4 address or a host name, with `:port` if it has one. */
export function addressProblem(text: string): string | null {
  const address = text.trim();
  if (!address) return "Enter an address.";
  const [host, port, ...rest] = address.split(":");
  if (rest.length || !HOST_NAME.test(host)) return "Enter an address such as 192.168.1.20, or a computer name.";
  if (/^[\d.]+$/.test(host)) {
    const parts = host.split(".");
    if (parts.length !== 4 || parts.some((n) => !n || Number(n) > 255)) return "An address has four numbers from 0 to 255.";
  }
  if (port !== undefined && (!/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535)) {
    return "The number after the colon is from 1 to 65535.";
  }
  return null;
}

/** What still works in Settings when the window shows another computer's app. The server refuses the rest by default, so
 * a section added later stays closed here too until it is listed. */
const OPEN_WHEN_SHARED: readonly SectionKey[] = ["account", "general"];

export interface Place {
  desktop: boolean;
  shared: boolean;
}

/** Is this section in the list of sections here? */
export function offersSection(key: SectionKey, { desktop, shared }: Place): boolean {
  if (shared) return OPEN_WHEN_SHARED.includes(key);
  return key !== "share" || desktop;
}

/** The section an address opens here. A closed one keeps its address and says where to change it. */
export function sectionHere(raw: string | null | undefined, place: Place): SectionKey {
  const section = parseSection(raw);
  if (place.shared) return section === "share" || (section === "demo-data" && raw !== "demo-data") ? "account" : section;
  return offersSection(section, place) ? section : parseSection(null);
}
