// Case scope windows: Included / Excluded stretches of time across every chat of the case (chats/api_scopes.py).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Input, Modal, Radio, Switch } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { chatKeys } from "../api";
import { errorText } from "../timeline/api";
import { clock, dateLabel, dayKey, zonedToUtc } from "../timeline/rows";

export type ScopeMode = "include" | "exclude";

export interface ScopeWindow {
  id: number;
  name: string;
  mode: ScopeMode;
  start: string | null;
  end: string | null;
  enabled: boolean;
}

export interface ScopeLogEntry {
  id: number;
  scope: number;
  action: "added" | "changed" | "on" | "off" | "removed";
  name: string;
  mode: ScopeMode;
  start: string | null;
  end: string | null;
  enabled: boolean;
  at: string;
  by: string | null;
}

const path = (code: string) => `proceedings/${code}/chats/scopes`;
export const scopeKey = (code: string) => [...chatKeys.all(code), "scopes"] as const;

export function useScopes(code: string) {
  return useQuery({
    queryKey: scopeKey(code),
    queryFn: () => api<{ scopes: ScopeWindow[]; log: ScopeLogEntry[] }>(path(code)),
  });
}

/** Everything that reads the case scope: the timeline, its search and day strip, the list and the log. */
const refresh = (client: ReturnType<typeof useQueryClient>, code: string) =>
  client.invalidateQueries({ queryKey: chatKeys.all(code) });

export function useScopeChange(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: number; body: Partial<Omit<ScopeWindow, "id">> | null }) =>
      api<ScopeWindow | undefined>(id ? `${path(code)}/${id}` : path(code), {
        method: id ? (body ? "PATCH" : "DELETE") : "POST",
        ...(body ? { body: JSON.stringify(body) } : {}),
      }),
    onSuccess: () => refresh(client, code),
  });
}

export const MODE_WORDS = { include: "Included", exclude: "Excluded" } as const;

/** "13 Oct 2024 10:01" in a zone. */
export function whenIn(iso: string, tz: string) {
  const ms = Date.parse(iso);
  return `${dateLabel(ms, tz)} ${clock(ms, tz)}`;
}

/** "before 14 Oct 2024 00:00", "from …", or "… – …". */
export function windowSpan(w: Pick<ScopeWindow, "start" | "end">, tz: string) {
  if (w.start && w.end) return `${whenIn(w.start, tz)} – ${whenIn(w.end, tz)}`;
  if (w.end) return `before ${whenIn(w.end, tz)}`;
  return w.start ? `from ${whenIn(w.start, tz)}` : "";
}

/** Wall clock of an instant in a zone, as a datetime-local input takes it ("2024-10-13T10:01:00"). */
function wall(ms: number, tz: string) {
  return `${dayKey(ms, tz)}T${clock(ms, tz, true)}`;
}

export type ScopeDraft = Partial<ScopeWindow> & { mode: ScopeMode };

/**
 * The dialog to add or change a window. Open it with a draft (from a button, the list or the time column's menu);
 * times are typed in ``tz``. Returns [open, element].
 */
export function useScopeEditor(code: string, tz: string) {
  const [draft, setDraft] = useState<ScopeDraft & { from: string; to: string }>();
  const change = useScopeChange(code);
  const open = (d: ScopeDraft) => {
    change.reset();
    setDraft({ ...d, from: d.start ? wall(Date.parse(d.start), tz) : "", to: d.end ? wall(Date.parse(d.end), tz) : "" });
  };
  const at = (value: string, original: string | null | undefined) => {
    if (!value) return null;
    const ms = zonedToUtc(value, tz);
    if (ms == null) return undefined;
    // Unchanged (to the second): keep the exact instant; one from the time column can carry milliseconds.
    if (original && Math.floor(Date.parse(original) / 1000) * 1000 === ms) return original;
    return new Date(ms).toISOString();
  };
  const save = () => {
    if (!draft) return;
    const start = at(draft.from, draft.start);
    const end = at(draft.to, draft.end);
    if (start === undefined || end === undefined) return;
    change.mutate(
      { id: draft.id, body: { name: draft.name ?? "", mode: draft.mode, start, end, enabled: draft.enabled ?? true } },
      { onSuccess: () => setDraft(undefined) },
    );
  };
  const element = draft && (
    <Modal open title={draft.id ? "Change scope window" : "Add a scope window"} okText="Save" onOk={save}
      confirmLoading={change.isPending} onCancel={() => setDraft(undefined)} destroyOnHidden>
      <div className="scope-editor">
        <Radio.Group value={draft.mode} onChange={(e) => setDraft({ ...draft, mode: e.target.value })}
          aria-label="Included or excluded" optionType="button" options={[
            { value: "include", label: "Included" }, { value: "exclude", label: "Excluded" }]} />
        <p className="muted chat-small">
          {draft.mode === "include"
            ? "Only time inside an Included window is in the case scope (when one or more are on)."
            : "Time inside an Excluded window is out of the case scope."}{" "}
          Out-of-scope messages fold into one bar in the side-by-side timeline and stay out of chat search, search
          across chats, case search and AI. Nothing is deleted, and exports are not affected.
        </p>
        <label className="scope-field">Name
          <Input maxLength={200} value={draft.name ?? ""} placeholder="For example: Before the agreement"
            onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        </label>
        <label className="scope-field">From <span className="muted chat-small">(empty: from the beginning)</span>
          <Input type="datetime-local" step={1} value={draft.from} aria-label="From"
            onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
        </label>
        <label className="scope-field">Until <span className="muted chat-small">(not included; empty: to the end)</span>
          <Input type="datetime-local" step={1} value={draft.to} aria-label="Until"
            onChange={(e) => setDraft({ ...draft, to: e.target.value })} />
        </label>
        <p className="muted chat-small">Times in {tz === "UTC" ? "UTC (private imports: as written)" : tz}.</p>
        <label className="scope-switch">
          <Switch size="small" checked={draft.enabled ?? true} onChange={(on) => setDraft({ ...draft, enabled: on })} />{" "}
          {draft.enabled ?? true ? "On" : "Off (kept, not applied)"}
        </label>
        {!draft.from && !draft.to && <Alert type="info" title="Give a start, an end or both." />}
        {change.error && <Alert type="error" title={errorText(change.error)} />}
      </div>
    </Modal>
  );
  return [open, element] as const;
}
