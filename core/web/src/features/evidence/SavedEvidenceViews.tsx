import { DeleteOutlined, EditOutlined, EllipsisOutlined, SyncOutlined, WarningOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Dropdown, Input, Modal } from "antd";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import type { Side } from "./evidenceList";
import {
  activeView, legacyKeys, nameTaken, readLegacyViews, SAVED_PARAM, viewDefinition, viewParams, type SavedView,
} from "./savedViews";

const viewsKey = (code: string) => ["evidence-views", code];
const base = (code: string) => `proceedings/${encodeURIComponent(code)}/evidence-views`;

function requestKey() {
  // crypto.randomUUID needs a secure page; the server is often reached over plain http on the LAN.
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

function failure(err: unknown) {
  if (err instanceof ApiError && err.status === 0) return "The server cannot be reached. Nothing was changed; try again when it is back.";
  return err instanceof Error ? err.message : "Something went wrong. Try again.";
}

/** Views kept in this browser before they moved into the database: imported once per case, then removed here. */
function useBrowserViewsImport(username: string, code: string) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    let keys: Map<string, string>;
    try { keys = legacyKeys(Object.keys(localStorage), username); } catch { return; }
    for (const [caseCode, key] of keys) {
      const views = readLegacyViews(localStorage.getItem(key));
      if (!views.length) { localStorage.removeItem(key); continue; }
      api<{ imported: number }>(`${base(caseCode)}/import`, { method: "POST", body: JSON.stringify({ views }) })
        .then(({ imported }) => {
          localStorage.removeItem(key);  // safe: the server skips anything it already holds
          void qc.invalidateQueries({ queryKey: viewsKey(caseCode) });
          if (imported && caseCode === code) {
            message.info(`Moved ${imported} saved ${imported === 1 ? "view" : "views"} from this browser into ${code}. They now sync with the desktop app.`);
          }
        })
        .catch(() => { /* kept in this browser; tried again next time */ });
    }
  }, [username, code, qc, message]);
}

type Draft = { view?: SavedView; key: string };

export function SavedEvidenceViews({ username, code, side, params, description, onOpen }: {
  username: string; code: string; side: Side; params: URLSearchParams;
  description: string; onOpen: (filters: URLSearchParams) => void;
}) {
  useBrowserViewsImport(username, code);
  const qc = useQueryClient();
  const { message, modal } = App.useApp();
  // Another device's changes arrive through sync; look again now and then, and whenever the window returns.
  const query = useQuery({
    queryKey: viewsKey(code),
    queryFn: ({ signal }) => api<SavedView[]>(base(code), { signal }),
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
  const views = query.data ?? [];
  const definition = viewDefinition(side, params);
  const { current, changedFrom } = activeView(views, definition, params.get(SAVED_PARAM));
  const [draft, setDraft] = useState<Draft>();
  const [name, setName] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const taken = nameTaken(views, name, draft?.view?.id);

  function edit(view?: SavedView) {
    setDraft({ view, key: requestKey() });
    setName(view?.name ?? "");
    setError(undefined);
  }
  function remember(saved: SavedView) {
    qc.setQueryData<SavedView[]>(viewsKey(code), (list = []) =>
      [...list.filter((v) => v.id !== saved.id), saved].sort((a, b) => a.name.localeCompare(b.name)));
  }
  async function run<T>(work: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    try {
      return await work();
    } catch (err) {
      const changed = err instanceof ApiError && (err.status === 409 || err.status === 404);
      if (changed) void qc.invalidateQueries({ queryKey: viewsKey(code) });
      if (draft) setError(failure(err)); else message.error(failure(err));
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  async function submit() {
    if (!draft || !name.trim() || taken || busy) return;
    const saved = await run(() => draft.view
      ? api<SavedView>(`${base(code)}/${draft.view.id}`, { method: "PATCH",
        body: JSON.stringify({ name: name.trim(), revision: draft.view.revision }) })
      : api<SavedView>(base(code), { method: "POST",
        body: JSON.stringify({ name: name.trim(), definition, client_key: draft.key }) }));
    if (!saved) return;
    remember(saved);
    setDraft(undefined);
    message.success(draft.view ? "View renamed" : "View saved");
  }
  async function update(view: SavedView) {
    const saved = await run(() => api<SavedView>(`${base(code)}/${view.id}`, { method: "PATCH",
      body: JSON.stringify({ definition, revision: view.revision }) }));
    if (saved) { remember(saved); message.success(`“${saved.name}” now uses these filters`); }
  }
  function remove(view: SavedView) {
    modal.confirm({
      title: `Delete the view “${view.name}”?`,
      content: "It is removed from every device. All files and links stay in the case.",
      okText: "Delete view", okButtonProps: { danger: true },
      onOk: () => run(async () => {
        await api<void>(`${base(code)}/${view.id}`, { method: "DELETE" });
        qc.setQueryData<SavedView[]>(viewsKey(code), (list = []) => list.filter((v) => v.id !== view.id));
        message.success("View deleted");
      }),
    });
  }
  function open(view: SavedView) {
    if (view.unavailable.includes("related")) {
      message.warning(`The group item in “${view.name}” is no longer available in this case. Showing its other filters.`);
    }
    onOpen(viewParams(view));
  }

  return (
    <PanelSection title="Saved views" extra={
      query.isSuccess && !current && <Button size="small" type="link" onClick={() => edit()}>Save view</Button>
    }>
      {query.isPending && <div className="note" style={{ paddingInline: 12 }}>Loading saved views…</div>}
      {query.isError && <div className="note" role="alert" style={{ paddingInline: 12 }}>
        <WarningOutlined aria-hidden /> Saved views could not be loaded.
        <Button size="small" type="link" onClick={() => query.refetch()}>Retry</Button>
      </div>}
      {query.isSuccess && !views.length &&
        <div className="note" style={{ paddingInline: 12 }}>Save a search or group to reopen it here and in the desktop app.</div>}
      {views.map((view) => (
        <div key={view.id}>
          <div className="ev-saved-row">
            <ListRow title={<span title={view.name}>{view.name}</span>} selected={view === current}
              aria-pressed={view === current} style={{ flex: 1, minWidth: 0 }}
              trailing={view.unavailable.length ? <WarningOutlined aria-label="Part of this view is no longer available"
                title="Its group item is no longer available in this case" /> : undefined}
              onClick={() => open(view)} />
            <Dropdown trigger={["click"]} menu={{ items: [
              { key: "rename", label: "Rename", icon: <EditOutlined aria-hidden />, onClick: () => edit(view) },
              ...(view === changedFrom ? [{ key: "update", label: "Use the current filters", icon: <SyncOutlined aria-hidden />,
                onClick: () => void update(view) }] : []),
              { key: "delete", label: "Delete view", danger: true, icon: <DeleteOutlined aria-hidden />, onClick: () => remove(view) },
            ] }}>
              <Button type="text" size="small" aria-label={`Manage view ${view.name}`} icon={<EllipsisOutlined />} />
            </Dropdown>
          </div>
          {view === changedFrom && <div className="ev-saved-changed" role="status">
            <span>Filters changed</span>
            <Button size="small" type="link" disabled={busy} onClick={() => void update(view)}>Update view</Button>
            <Button size="small" type="link" onClick={() => edit()}>Save as new</Button>
          </div>}
        </div>
      ))}
      {draft && <Modal open title={draft.view ? "Rename view" : "Save evidence view"} width={400}
        onCancel={() => setDraft(undefined)} onOk={() => void submit()} okText={draft.view ? "Rename" : "Save"}
        okButtonProps={{ disabled: !name.trim() || taken || busy }}>
        {!draft.view && <>
          <p style={{ overflowWrap: "anywhere" }}>{description}</p>
          <p className="note" style={{ marginBottom: 10 }}>
            Saved to your account for {code} and synced with the desktop app. Results always follow the case's current evidence.
          </p>
        </>}
        <Input autoFocus aria-label="View name" placeholder="View name" value={name} maxLength={80}
          onChange={(e) => { setName(e.target.value); setError(undefined); }} onPressEnter={() => void submit()} />
        {taken && <Alert type="warning" showIcon title="Choose a different name. This one is already in use." />}
        {error && <Alert type="error" showIcon title={error} />}
      </Modal>}
    </PanelSection>
  );
}
