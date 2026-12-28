/** Words for Settings › General & updates in the desktop app. Pure functions, so they can be tested with node --test. */
import type { InstalledAs } from "./desktopBridge";

const FROM_FILE: Record<InstalledAs, string> = {
  mac: "Select a signed .cortexmac file. This Mac will back up and restart after you confirm.",
  windows:
    "Select a signed .cortexwin file. After you confirm, this computer will back up, install the update and open the app again.",
  appimage: "Select a signed .cortexlinux file. This computer will back up and restart the app after you confirm.",
  deb: "Select a signed .cortexlinux file. The app checks it and backs up. You then install it with your computer's own software installer.",
};

export function desktopUpdateLead(from: InstalledAs | null | undefined, paired: boolean): string {
  if (from) return FROM_FILE[from];
  return paired
    ? "Check both versions, create a backup or install the latest verified release on this Mac and the server."
    : "Desktop updates apply to this computer only. Any shared server is updated separately.";
}

/** A newer version, told by a paired desktop or by this desktop's server. Without a `version`, `detail` is what sync said. */
export interface NewerVersion {
  version: string;
  computer: string;
  detail: string;
  source: "desktop" | "server";
}

export function newerVersionLine(newer: NewerVersion): string {
  if (!newer.version) return newer.detail;
  if (newer.source === "server") return `Your server runs version ${newer.version}. Install the same version on this computer.`;
  return `Version ${newer.version} is available. ${newer.computer} already runs it. Upload its server package here to update.`;
}

/** Whether Home says it: not for the version that was put away, nor an older one. Both are plain x.y.z. */
export function showOnHome(version: string | undefined, putAway: string | undefined): boolean {
  if (!version) return false;
  if (!putAway) return true;
  const [a, b] = [version, putAway].map((v) => v.split(".").map(Number));
  const i = a.findIndex((n, k) => n !== b[k]);
  return i >= 0 && !(a[i] < b[i]);
}
