/** A toolbar-initiated transfer is consumed once and held in this tab until reviewed. */
interface Runtime {
  sendMessage(id: string, message: { type: string; version: number }, callback: (reply?: { ok: boolean; capture?: object; error?: string }) => void): void;
  lastError?: { message?: string };
}
type Transfer = { file: File; error?: never } | { error: string; file?: never };
let pending: Promise<Transfer> | undefined;
export function receiveHandoff(): Promise<Transfer> {
  if (pending) return pending;
  const runtime = (window as Window & { chrome?: { runtime?: Runtime } }).chrome?.runtime;
  const extension = window.location.hash.slice(1);
  const unavailable = "The browser transfer is unavailable. Open the capture helper again, or download the capture file and import it from Evidence.";
  if (!runtime?.sendMessage || !/^[a-p]{32}$/.test(extension) || window.location.pathname !== "/capture-import" || window.location.hostname !== "127.0.0.1") {
    return Promise.resolve({ error: unavailable });
  }
  pending = new Promise<Transfer>(resolve => {
    try {
      runtime.sendMessage(extension, { type: "kestrel-osint.read-capture", version: 1 }, (reply) => {
        if (runtime.lastError || !reply?.ok || !reply.capture) { resolve({ error: unavailable }); return; }
        try { resolve({ file: new File([JSON.stringify(reply.capture)], "browser-page.osintcapture", { type: "application/json" }) }); }
        catch { resolve({ error: unavailable }); }
      });
    } catch { resolve({ error: unavailable }); }
  });
  return pending;
}
export function clearHandoff() { pending = undefined; }
