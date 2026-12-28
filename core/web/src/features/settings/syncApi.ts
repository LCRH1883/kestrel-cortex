/** Settings › Sync API calls (/api/settings/sync/…). Words and types are in sync.ts. */
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type {
  ConflictChoice,
  MergePicks,
  DevicesOverview,
  FileMode,
  NewPairingCode,
  PullResult,
  SyncCase,
  SyncConflict,
  SyncDevice,
  SyncPeer,
  SyncStatus,
  Tone,
} from "./sync";
import { isSharedWindow } from "./desktopBridge";
import { peerLabel, peerTone } from "./syncPause";

export const SYNC_STATUS_KEY = ["sync-status"] as const;

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

export const getSyncStatus = () => api<SyncStatus>("settings/sync/status");

/** This computer's connection; refreshed every minute so the top bar follows background pulls.
 * A window that shows another computer's app never asks: sync belongs to that computer. */
export function useSyncStatus() {
  return useQuery({ queryKey: SYNC_STATUS_KEY, queryFn: getSyncStatus, refetchInterval: 60_000, enabled: !isSharedWindow() });
}

/** Sync in one word and a mark, for the sidebar; null on a computer without a server. */
export function useSidebarSync(): { label: string; tone: Tone } | null {
  const peer = useSyncStatus().data?.peer;
  return peer ? { label: peerLabel(peer), tone: peerTone(peer) } : null;
}

export const pairWithServer = (body: { server_url: string; pairing_code: string; device_name?: string }) =>
  api<SyncPeer>("settings/sync/pair", json("POST", body));

export const updatePeer = (
  body: Partial<{ file_mode: FileMode; sync_all_cases: boolean; selected_proceeding_uuids: string[] }>,
) => api<SyncPeer>("settings/sync/peer", json("PUT", body));

export const syncNow = () => api<{ peer: SyncPeer | null; result: PullResult }>("settings/sync/pull", json("POST"));

/** "Compare and continue", after the server was restored from an older backup. */
export const rejoinServer = () => api<SyncPeer>("settings/sync/rejoin", json("POST"));

/** Pause until a time, or (null) until someone resumes. */
export const pauseSync = (until: Date | null) =>
  api<SyncPeer>("settings/sync/pause", json("POST", { until: until?.toISOString() ?? null }));

export const resumeSync = () => api<SyncPeer>("settings/sync/resume", json("POST"));

export const disconnect = () => api<{ peer: null }>("settings/sync/disconnect", json("POST"));

export const getDevices = () => api<DevicesOverview>("settings/sync/devices");

export const createPairingCode = (device_name: string, trust_site: boolean) =>
  api<NewPairingCode>("settings/sync/pairing-codes", json("POST", { device_name, trust_site }));

export const revokeDevice = (id: number) => api<SyncDevice>(`settings/sync/devices/${id}/revoke`, json("POST"));

export const getSyncCases = () => api<{ cases: SyncCase[] }>("settings/sync/cases");

export const setCasePolicy = (uuid: string, body: Partial<Pick<SyncCase, "keep_local_only" | "allow_privileged_sync">>) =>
  api(`settings/sync/policies/${uuid}`, json("PUT", body));

export const getConflicts = () => api<{ conflicts: SyncConflict[] }>("settings/sync/conflicts");

export const resolveConflict = (id: number, choice: ConflictChoice, reviewToken?: string, shownToken?: string | null,
  picks?: MergePicks) =>
  api<SyncConflict>(`settings/sync/conflicts/${id}/resolve`,
    json("POST", { choice, review_token: reviewToken, shown_token: shownToken, picks }));
