import { editPoller, type EditedFileCheck } from "./editedFile.ts";

export interface DesktopInfo {
  is_desktop: boolean;
  version: string;
  mode: string;
  data_dir: string;
  server_url: string | null;
  updater_configured: boolean;
  paired_updater?: boolean;
  status_message?: string;
  startup_error?: string | null;
  releases_url?: string | null;
}

export interface SupportBundleResult {
  path: string;
  files: string[];
}

export interface TauriInternals {
  invoke: <T = unknown>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

export interface DesktopHost {
  __TAURI_INTERNALS__?: TauriInternals;
}

function resolveHost(host?: DesktopHost): DesktopHost | undefined {
  if (host) return host;
  if (typeof globalThis !== "undefined" && "window" in globalThis) {
    return (globalThis as unknown as { window?: DesktopHost }).window;
  }
  return undefined;
}

export function isDesktopApp(host?: DesktopHost): boolean {
  const h = resolveHost(host);
  return typeof h?.__TAURI_INTERNALS__?.invoke === "function";
}

async function invokeDesktop<T>(
  cmd: string,
  args?: Record<string, unknown>,
  host?: DesktopHost,
): Promise<T> {
  const h = resolveHost(host);
  const invoke = h?.__TAURI_INTERNALS__?.invoke;
  if (typeof invoke !== "function") {
    throw new Error("Desktop IPC bridge is only available inside the desktop application.");
  }
  return invoke<T>(cmd, args);
}

export function getDesktopInfo(host?: DesktopHost): Promise<DesktopInfo> {
  return invokeDesktop<DesktopInfo>("desktop_info", undefined, host);
}

/** The native dialog owns confirmation, signature verification, and restart. */
export function showUpdates(host?: DesktopHost, chooseFile = false): Promise<void> {
  return invokeDesktop<void>("show_updates", chooseFile ? { chooseFile } : undefined, host);
}

export function createSupportBundle(host?: DesktopHost): Promise<SupportBundleResult> {
  return invokeDesktop<SupportBundleResult>("create_support_bundle", undefined, host);
}

export interface OpenedFileResult {
  path: string;
  filename: string;
  editable: boolean;
  mtime_ms: number;
  preserved_path?: string | null;
}

export interface OpenInDefaultAppOptions {
  /** Authenticated API URL to fetch the file bytes from (always enforced by backend scope/policy). */
  url: string;
  /** Filename with extension so the OS chooses the right default app (PDF reader, Word, Excel, etc.). */
  filename: string;
  /** When false (vault originals), opens a read-only local copy. When true (drafts/letters), opens an editable copy and watches for saves. */
  editable?: boolean;
  /** Stable identifier for the editable working copy folder (e.g. "draft-12" or "corr-4"). */
  editKey?: string;
  /** Retries of one external edit always carry the same key. */
  onSaveBack?: (blob: Blob, filename: string, key: string) => Promise<void>;
  /** Optional notification callback when save-back completes or errors. */
  onSaveStatus?: (status: { ok: boolean; message: string; retrying?: boolean }) => void;
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read downloaded file bytes"));
    reader.onload = () => {
      const result = String(reader.result ?? "");
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.readAsDataURL(blob);
  });
}

function base64ToBlob(b64: string, mime = "application/octet-stream"): Blob {
  const raw = atob(b64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

const activeWatches = new Map<string, () => void>();

export function stopWatchingEditedFile(path: string) {
  activeWatches.get(path)?.();
  activeWatches.delete(path);
}

/**
 * Fetch a file through the authenticated backend and open it in the OS default
 * desktop application (PDF reader, Microsoft Word, Excel, Pages, etc.).
 *
 * - Read-only vault files (`editable: false`) are saved to a read-only cache copy.
 * - Editable files (`editable: true`, such as drafts and correspondence letters)
 *   are opened writable and watched for in-place saves, syncing each save back
 *   to Cortex Case as a new revision.
 */
export async function openInDefaultApp(
  opts: OpenInDefaultAppOptions,
  host?: DesktopHost,
): Promise<OpenedFileResult> {
  if (!isDesktopApp(host)) {
    window.open(opts.url, "_blank", "noopener");
    return { path: opts.url, filename: opts.filename, editable: false, mtime_ms: 0 };
  }

  const res = await fetch(opts.url, { credentials: "include" });
  if (!res.ok) {
    throw new Error(`Could not load file (${res.status} ${res.statusText})`);
  }
  const blob = await res.blob();
  const contentBase64 = await blobToBase64(blob);
  const editable = !!opts.editable;

  const opened = await invokeDesktop<OpenedFileResult>(
    "open_file_in_default_app",
    {
      filename: opts.filename,
      contentBase64,
      editable,
      editKey: opts.editKey ?? null,
    },
    host,
  );

  if (opened.preserved_path) {
    stopWatchingEditedFile(opened.preserved_path);
    opts.onSaveStatus?.({
      ok: false,
      message: `A different local copy was kept at ${opened.preserved_path}. Check it for unsynced edits. Only the newly opened file will sync.`,
    });
  }
  const saveBack = opts.onSaveBack;
  if (editable && saveBack) {
    stopWatchingEditedFile(opened.path);
    const watch = editPoller({
      initial: { mtime: opened.mtime_ms, bytes: contentBase64 },
      read: (lastMtimeMs) => invokeDesktop<EditedFileCheck>("check_edited_file", { path: opened.path, lastMtimeMs }, host),
      save: (bytes, key) => saveBack(base64ToBlob(bytes, blob.type), opened.filename, key),
      saved: () => opts.onSaveStatus?.({ ok: true, message: `Synced changes to ${opened.filename}` }),
      failed: (message, stopped) => {
        if (stopped) stopWatchingEditedFile(opened.path);
        const action = stopped ? `Sync stopped. Check your local file at ${opened.path}.` : "Retrying automatically.";
        opts.onSaveStatus?.({ ok: false, retrying: !stopped, message: `${message} ${action}` });
      },
    });
    const timer = setInterval(() => void watch.poll(), 2000);
    activeWatches.set(opened.path, () => {
      watch.stop();
      clearInterval(timer);
    });
  }

  return opened;
}


/** Desktop only: stop and start the app's database, server and worker again (the recovery button). */
export function restartServices(host?: DesktopHost): Promise<{ server_url: string }> {
  return invokeDesktop<{ server_url: string }>("restart_services", undefined, host);
}
