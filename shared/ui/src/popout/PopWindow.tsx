import { Button, Spin } from "antd";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ExportOutlined, PopOutIcon } from "../icons";
import { popChannel, type PopChannel } from "./popChannel";
import { PopTitleContext, type PopKinds, type PopTitle } from "./popOut";
import { popFromUrl } from "./popWindows";
import { useSharedChanges } from "./useSharedChanges";
import "./float.css";

/** How long a separate window waits for its main window to come back (a reload) before it closes with it. */
const WAIT = 4000;

/**
 * One item in a separate window: no sidebar. Links and buttons that lead elsewhere open in the main window; without
 * one (it was closed) they open here.
 */
export function PopWindow({ kinds, appName }: { kinds: PopKinds; appName: string }) {
  const here = useLocation();
  const navigate = useNavigate();
  const [start] = useState(() => ({ at: popFromUrl(here.pathname, here.search), url: here.pathname + here.search }));
  const [title, setTitle] = useState<PopTitle>();
  const channel = useRef<PopChannel | null>(null);
  const [alone, setAlone] = useState(!start.at?.from);
  const item = start.at?.item;
  const kind = item && kinds[item.kind];
  const refresh = useSharedChanges(channel);

  useEffect(() => {
    if (!item || !start.at?.from) return;
    let closing = 0;
    const line = popChannel(start.at.from, (m) => {
      if (m.type === "changed") return refresh();
      if (m.type === "main-gone") closing = window.setTimeout(() => { setAlone(true); window.close(); }, WAIT);
      if (m.type !== "main-here") return;
      window.clearTimeout(closing);
      setAlone(false);
      line.send({ type: "pop-here", item });
    });
    channel.current = line;
    line.send({ type: "pop-here", item });
    const leave = () => { if (!closing) line.send({ type: "pop-closed", item }); };
    window.addEventListener("pagehide", leave);
    return () => { window.clearTimeout(closing); window.removeEventListener("pagehide", leave); line.close(); };
  }, [item, start, refresh]);

  // Anything inside that goes to another page: the main window goes there and this one stays as it is.
  const away = here.pathname + here.search !== start.url && !here.pathname.startsWith("/pop/");
  useEffect(() => {
    if (!away || alone) return;
    channel.current?.send({ type: "go", url: here.pathname + here.search + here.hash });
    navigate(start.url, { replace: true });
  }, [away, alone, here, navigate, start]);

  const name = useMemo(() => [title?.labelText, title?.title ?? kind?.name].filter(Boolean).join(" · "), [title, kind]);
  useEffect(() => { document.title = [name, appName].filter(Boolean).join(" · "); }, [name, appName]);

  useEffect(() => {
    // Its main window is gone: a link has nowhere else to open, so this becomes an ordinary window.
    if (away && alone) window.location.assign(here.pathname + here.search + here.hash);
  }, [away, alone, here]);

  if (!item || !kind) return <p className="pop-window" role="alert">This window has nothing to show.</p>;
  return (
    <div className="pop-window">
      <header className="pop-window-head">
        {title?.label}
        {title?.tag && <span className="file-tag">{title.tag}</span>}
        <h1 title={title?.title}>{title?.title ?? kind.name}</h1>
        {!alone && <Button icon={<PopOutIcon />} onClick={() => { channel.current?.send({ type: "bring-back", item }); window.close(); }}>Bring back</Button>}
        <Button type="primary" icon={<ExportOutlined />} onClick={() => navigate((kind.openUrl ?? kind.url)(item))}>{kind.openLabel ?? "Open its page"}</Button>
      </header>
      <main className="pop-window-body">
        <PopTitleContext.Provider value={setTitle}>
          <Suspense fallback={<Spin className="float-wait" />}><kind.Content item={item} /></Suspense>
        </PopTitleContext.Provider>
      </main>
    </div>
  );
}
