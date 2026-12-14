import { LoadingOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useEffect, useState } from "react";
import { apiUrl } from "@caseorg/api-client/api";
import { connectionState, downFor, onConnectionChange, reportUp } from "@caseorg/api-client/connection";
import { createSupportBundle, isDesktopApp, restartServices } from "../settings/desktopBridge";
import "./connection.css";

const POLL_MS = 2000;
/** After this long the banner offers the desktop recovery actions. */
export const SLOW_MS = 30_000;

/**
 * Shown while the app's server can't be reached (it is restarting). The screen keeps what it already shows; this
 * polls /api/health/ready and, once it answers, refreshes the screen's data. Never a raw error page.
 */
export function ConnectionBanner() {
  const qc = useQueryClient();
  const [down, setDown] = useState(connectionState() === "down");
  const [slow, setSlow] = useState(false);
  const [busy, setBusy] = useState<"" | "restart" | "bundle">("");
  const [note, setNote] = useState("");

  useEffect(() => onConnectionChange((s) => setDown(s === "down")), []);

  useEffect(() => {
    if (!down) {
      setSlow(false);
      setNote("");
      return;
    }
    let stopped = false;
    const tick = async () => {
      try {
        const r = await fetch(apiUrl("health/ready"), { credentials: "same-origin", cache: "no-store" });
        if (r.ok && !stopped) {
          reportUp();
          void qc.invalidateQueries();
          return;
        }
      } catch {
        /* still away */
      }
      if (!stopped) setSlow(downFor() >= SLOW_MS);
    };
    const id = window.setInterval(() => void tick(), POLL_MS);
    void tick();
    return () => {
      stopped = true;
      window.clearInterval(id);
    };
  }, [down, qc]);

  if (!down) return null;
  const desktop = isDesktopApp();

  async function restart() {
    setBusy("restart");
    setNote("");
    try {
      const { server_url } = await restartServices();
      // The server may come back on the same address; reload so every screen starts fresh.
      window.location.href = server_url.replace(/\/+$/, "") + window.location.pathname + window.location.search;
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Couldn't restart. Quit Cortex Case and open it again.");
    } finally {
      setBusy("");
    }
  }

  async function bundle() {
    setBusy("bundle");
    try {
      const res = await createSupportBundle();
      setNote(`Saved a support file: ${res.path}`);
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Couldn't save the support file.");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="conn-banner" role="status" aria-live="polite">
      <LoadingOutlined aria-hidden />
      <span>
        {slow
          ? "Still reconnecting to your data. This is taking longer than usual."
          : "Reconnecting to your data… Nothing you saved is lost."}
      </span>
      {slow && desktop && (
        <span className="conn-banner-actions">
          <Button size="small" type="primary" loading={busy === "restart"} onClick={() => void restart()}>
            Restart Cortex Case services
          </Button>
          <Button size="small" loading={busy === "bundle"} onClick={() => void bundle()}>
            Save a support file
          </Button>
        </span>
      )}
      {slow && !desktop && <span className="muted">The server is restarting; this page refreshes by itself.</span>}
      {note && <span className="conn-banner-note">{note}</span>}
    </div>
  );
}
