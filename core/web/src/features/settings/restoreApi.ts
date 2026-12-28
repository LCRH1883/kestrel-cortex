import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { isDesktopApp } from "./desktopBridge";
import type { LostMarks, RestorePlan } from "./restoreWords";

export interface LastRestore {
  at: string;
  backup_made_at: string;
  safety_name: string;
  /** The safety backup's number in the list; null when its file is gone. */
  undo_id: number | null;
  files_added: number;
  files_away: number;
  pair_again: boolean;
  marks_lost: number;
  seen: boolean;
}

export interface RestoreStatus {
  /** Owner, in the desktop app, not on a copy other computers sync with, and turned on. */
  offered: boolean;
  comparing: { backup_id: number; step: string } | null;
  undone_at: string | null;
  last: LastRestore | null;
}

export const RESTORE_KEY = ["settings-restore"];
const post = <T,>(path: string, body: object = {}) => api<T>(path, { method: "POST", body: JSON.stringify(body) });

/** Only the desktop app can stop and start its own services, so a browser is never offered a restore. */
export function useRestoreStatus(comparing = false) {
  return useQuery({
    queryKey: RESTORE_KEY,
    queryFn: () => api<RestoreStatus>("settings/restore"),
    select: (s) => ({ ...s, offered: s.offered && isDesktopApp() }),
    refetchInterval: comparing ? 1000 : false,
  });
}

export const compareBackup = (id: number) => post<RestorePlan>(`settings/backups/${id}/restore/compare`);
export const cancelRestore = () => post("settings/restore/cancel");
export const confirmRestore = (plan: string, word: string) => post<{ key: string }>("settings/restore/confirm", { plan, word });
export const markRestoreSeen = () => post("settings/restore/seen");
export const lostMarks = () => api<LostMarks>("settings/restore/marks");
