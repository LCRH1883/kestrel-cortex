import { Alert } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ImportDrawer } from "./ImportDrawer";
import { readArchive, type WebArchive } from "./webArchive";

export function ArchivePage() {
  const navigate = useNavigate();
  const [archive, setArchive] = useState<WebArchive>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const source = window.opener;
    const fragment = window.location.hash.slice(1);
    let origin: string;
    try {
      origin = decodeURIComponent(fragment);
      if (!source || new URL(origin).origin !== origin || !/^https?:\/\//.test(origin)) throw Error();
    } catch {
      window.opener = null;
      setFailed(true);
      return;
    }
    function receive(event: MessageEvent) {
      if (event.source !== source || event.origin !== origin) return;
      cleanup();
      window.opener = null;
      const page = readArchive(event.data, origin);
      if (page) setArchive(page);
      else setFailed(true);
    }
    function cleanup() {
      window.clearTimeout(timer);
      window.removeEventListener("message", receive);
    }
    const timer = window.setTimeout(() => {
      cleanup();
      window.opener = null;
      setFailed(true);
    }, 15000);
    window.addEventListener("message", receive);
    source.postMessage("archive-ready", origin);
    return cleanup;
  }, []);

  if (archive) return (
    <ImportDrawer archive={archive} onClose={() => navigate("/", { replace: true })} />
  );
  return (
    <div className="cap-body">
      <h1>Archive to evidence</h1>
      {failed ? (
        <Alert type="warning" title="No page received" description="Try the bookmark again while signed in. If your browser blocks the transfer, use Import to add a saved HTML file." />
      ) : <p role="status">Waiting for the source tab…</p>}
    </div>
  );
}
