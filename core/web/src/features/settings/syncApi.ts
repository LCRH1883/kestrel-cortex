/** Settings › Sync API calls (/api/settings/sync/…). Words and types are in sync.ts. */
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type {
  ConflictChoice,
  DevicesOverview,
  FileMode,
  NewPairingCode,
  PullResult,
  SyncCase,
  SyncConflict,
  SyncDevice,
  SyncPeer,
  SyncStatus,
} from "./sync";

export const SYNC_STATUS_KEY = ["sync-status"] as const;

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

export const getSyncStatus = () => api<SyncStatus>("settings/sync/status");

/** This computer's connection; refreshed every minute so the top bar follows background pulls. */
export function useSyncStatus() {
  return useQuery({ queryKey: SYNC_STATUS_KEY, queryFn: getSyncStatus, refetchInterval: 60_000 });
}

export const pairWithServer = (body: { server_url: string; pairing_code: string; device_name?: string }) =>
  api<SyncPeer>("settings/sync/pair", json("POST", body));

export const updatePeer = (
  body: Partial<{ file_mode: FileMode; sync_all_cases: boolean; selected_proceeding_uuids: string[] }>,
) => api<SyncPeer>("settings/sync/peer", json("PUT", body));

export const syncNow = () => api<{ peer: SyncPeer | null; result: PullResult }>("settings/sync/pull", json("POST"));

export const disconnect = () => api<{ peer: null }>("settings/sync/disconnect", json("POST"));

export const getDevices = () => api<DevicesOverview>("settings/sync/devices");

export const createPairingCode = (device_name: string, trust_site: boolean) =>
  api<NewPairingCode>("settings/sync/pairing-codes", json("POST", { device_name, trust_site }));

export const revokeDevice = (id: number) => api<SyncDevice>(`settings/sync/devices/${id}/revoke`, json("POST"));

export const getSyncCases = () => api<{ cases: SyncCase[] }>("settings/sync/cases");

export const setCasePolicy = (uuid: string, body: Partial<Pick<SyncCase, "keep_local_only" | "allow_privileged_sync">>) =>
  api(`settings/sync/policies/${uuid}`, json("PUT", body));

export const getConflicts = () => api<{ conflicts: SyncConflict[] }>("settings/sync/conflicts");

export const resolveConflict = (id: number, choice: ConflictChoice) =>
  api<SyncConflict>(`settings/sync/conflicts/${id}/resolve`, json("POST", { choice }));
