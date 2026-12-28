import { App, Button, Spin } from "antd";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { ExportOutlined, PanelRightIcon } from "../icons";
import { MoreMenu } from "../menus/MoreMenu";
import { FloatWindow } from "./FloatWindow";
import { popChannel, windowName, type PopChannel } from "./popChannel";
import { PopOutContext, PopTitleContext, type PopItem, type PopKinds, type PopOutApi, type PopTitle } from "./popOut";
import { useSharedChanges } from "./useSharedChanges";
import { closePop, openPop, popKey, popUrl, readItems, shrinkPop, type OpenPop } from "./popWindows";

/** Opens an address in a window of its own and says whether it worked. The desktop app supplies its own way. */
export type OpenWindow = (url: string, name: string, size: { w: number; h: number }) => Promise<boolean>;

const inBrowser: OpenWindow = async (url, name, { w, h }) => {
  const opened = window.open(url, name, `popup=yes,width=${w},height=${h}`);
  opened?.focus();
  return !!opened;
};

/** The windows items were popped out into: over the app, or separate (listed here only so they can come back). */
export function PopOutProvider({ user, kinds, openWindow = inBrowser, onBring, onGo, children }: {
  /** Whose separate windows to reopen next time. */
  user: string;
  kinds: PopKinds;
  openWindow?: OpenWindow;
  /** Takes back an item that has its own place in the app (a note); return true when it did. */
  onBring?: (item: PopItem) => boolean;
  /** A separate window sent the main window somewhere (bring it to the front). */
  onGo?: () => void;
  children: ReactNode;
}) {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [windows, setWindows] = useState<OpenPop[]>([]);
  const store = `caseorg:popouts:${user}`;
  const main = useMemo(windowName, []);
  const channel = useRef<PopChannel | null>(null);
  const apart = useRef(new Map<string, PopItem>());
  const remember = useCallback(() => {
    try { localStorage.setItem(store, JSON.stringify([...apart.current.values()])); } catch { /* not remembered */ }
  }, [store]);

  const open = useCallback((item: PopItem) => setWindows((list) => openPop(list, item)), []);
  const openApart = useCallback(async (item: PopItem) => {
    const ok = await openWindow(popUrl(item, main), `pop:${popKey(item)}`, { w: kinds[item.kind]?.width ?? 760, h: 820 }).catch(() => false);
    if (!ok) {
      message.warning("A separate window could not be opened. Allow pop-up windows for this app and try again.");
      return false;
    }
    apart.current.set(popKey(item), item);
    remember();
    setWindows((list) => closePop(list, item));
    return true;
  }, [openWindow, main, kinds, message, remember]);
  const can = useCallback((item: PopItem) => item.kind in kinds, [kinds]);
  const api = useMemo<PopOutApi>(() => ({ open, openApart, can }), [open, openApart, can]);

  const refresh = useSharedChanges(channel);
  const hear = useRef({ onBring, onGo, navigate, refresh });
  hear.current = { onBring, onGo, navigate, refresh };
  useEffect(() => {
    const line = popChannel(main, (m) => {
      if (m.type === "changed") return hear.current.refresh();
      if (m.type === "pop-here") apart.current.set(popKey(m.item), m.item);
      else if (m.type === "pop-closed") apart.current.delete(popKey(m.item));
      else if (m.type === "bring-back") {
        apart.current.delete(popKey(m.item));
        if (!hear.current.onBring?.(m.item)) open(m.item);
        window.focus();
        hear.current.onGo?.();
      } else if (m.type === "go" && m.url.startsWith("/") && !m.url.startsWith("//")) {
        hear.current.navigate(m.url);
        window.focus();
        hear.current.onGo?.();
        return;
      } else return;
      remember();
    });
    channel.current = line;
    // Separate windows left open last time and gone since: they wait on the bottom edge (a browser lets a page open
    // windows only when something is pressed).
    const last = readItems(localStorage.getItem(store));
    line.send({ type: "main-here" });
    const wait = window.setTimeout(() => {
      const gone = last.filter((item) => !apart.current.has(popKey(item)) && item.kind in kinds);
      if (gone.length) setWindows((list) => gone.reduce((l, item) => (l.some((p) => popKey(p.item) === popKey(item)) ? l : [...l, { item, small: true, at: 0 }]), list));
      remember();
    }, 1500);
    const leave = () => line.send({ type: "main-gone" });
    window.addEventListener("pagehide", leave);
    return () => {
      window.clearTimeout(wait);
      window.removeEventListener("pagehide", leave);
      line.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [main, store]);

  const standing = windows.filter((p) => !p.small);
  return (
    <PopOutContext.Provider value={api}>
      {children}
      {windows.map((p) => (
        <PopFloat key={popKey(p.item)} open={p} step={Math.max(0, standing.indexOf(p))} kinds={kinds}
          onSmall={(small) => setWindows((list) => (small ? shrinkPop(list, p.item) : openPop(list, p.item)))}
          onClose={() => setWindows((list) => closePop(list, p.item))}
          onApart={() => void openApart(p.item)}
          onBack={() => { navigate(kinds[p.item.kind].url(p.item)); setWindows((list) => closePop(list, p.item)); }}
          onOpen={() => { const k = kinds[p.item.kind]; navigate((k.openUrl ?? k.url)(p.item)); setWindows((list) => closePop(list, p.item)); }} />
      ))}
    </PopOutContext.Provider>
  );
}

function PopFloat({ open, step, kinds, onSmall, onClose, onApart, onBack, onOpen }: {
  open: OpenPop;
  step: number;
  kinds: PopKinds;
  onSmall: (small: boolean) => void;
  onClose: () => void;
  onApart: () => void;
  onBack: () => void;
  onOpen: () => void;
}) {
  const { item, small, at } = open;
  const kind = kinds[item.kind];
  const [title, setTitle] = useState<PopTitle>();
  const [firstStep] = useState(step);
  const what = kind.name.toLowerCase();
  const plain = [title?.labelText, title?.title ?? kind.name].filter(Boolean).join(" · ");
  return (
    <FloatWindow label={plain} what={what} place={`caseorg:pop:${item.kind}`} step={firstStep} width={kind.width} front={at}
      small={small} onSmall={onSmall} onClose={onClose}
      bar={<PopHeading title={title} fallback={kind.name} />}
      tab={<span className="float-name">{plain}</span>}
      buttons={(move) => <>
        <Button size="small" type="text" icon={<ExportOutlined />} title="Open in a separate window" aria-label={`Open the ${what} in a separate window`} onClick={onApart} />
        <Button size="small" type="text" icon={<PanelRightIcon />} title="Put back in its place" aria-label={`Put the ${what} back in its place`} onClick={onBack} />
        <MoreMenu label={`More for this ${what}`} items={[
          { key: "open", label: kind.openLabel ?? "Open its page", onSelect: onOpen },
          { key: "move", label: move.label, onSelect: move.go },
        ]} />
      </>}>
      <PopTitleContext.Provider value={setTitle}>
        <Suspense fallback={<Spin className="float-wait" />}><kind.Content item={item} /></Suspense>
      </PopTitleContext.Provider>
    </FloatWindow>
  );
}

function PopHeading({ title, fallback }: { title?: PopTitle; fallback: string }) {
  return <>
    {title?.label}
    {title?.tag && <span className="file-tag">{title.tag}</span>}
    <span className="float-name" title={title?.title}>{title?.title ?? fallback}</span>
  </>;
}
