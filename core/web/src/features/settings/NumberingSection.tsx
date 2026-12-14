import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";

export interface NumberingKind {
  area: string;
  name: string;
  prefix: string;
  default_prefix: string;
  next_label: string;
}

const KEY = ["settings", "numbering"] as const;

export function useNumbering(enabled = true) {
  return useQuery({ queryKey: KEY, queryFn: () => api<{ kinds: NumberingKind[] }>("settings/numbering"), enabled });
}

/** What a typed prefix becomes when saved: capitals, ending in "-". */
export function cleanPrefix(raw: string): string {
  const p = raw.trim().toUpperCase();
  return p && !p.endsWith("-") ? `${p}-` : p;
}

/** Settings › Numbering: the prefix of each kind of file (evidence, court documents, correspondence). */
export function NumberingCentre() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const query = useNumbering();
  const [draft, setDraft] = useState<Record<string, string>>({});
  const kinds = query.data?.kinds ?? [];
  const stamp = kinds.map((k) => `${k.area}=${k.prefix}`).join(",");
  useEffect(() => setDraft(Object.fromEntries(kinds.map((k) => [k.area, k.prefix]))), [stamp]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: (prefixes: Record<string, string>) =>
      api<{ kinds: NumberingKind[] }>("settings/numbering", { method: "PATCH", body: JSON.stringify({ prefixes }) }),
    onSuccess: (next) => {
      client.setQueryData(KEY, next);
      message.success("Prefixes saved. New numbers use them; existing numbers stay as they are.");
    },
    onError: (e: Error) => message.error(e.message),
  });

  if (query.error) return <Alert type="error" showIcon title={query.error.message} />;
  if (query.isPending) return <Skeleton active paragraph={{ rows: 4 }} />;
  const changed = kinds.filter((k) => cleanPrefix(draft[k.area] ?? "") !== k.prefix);

  return (
    <div className="settings-block">
      <h2>Numbering</h2>
      <p className="settings-lead">
        Evidence, court documents and correspondence each have their own numbers, so they never mix. Change a prefix to
        number new files differently; files that already have a number keep it.
      </p>
      <table className="settings-numbering">
        <thead>
          <tr>
            <th>Kind</th>
            <th>Prefix</th>
            <th>Next number</th>
          </tr>
        </thead>
        <tbody>
          {kinds.map((k) => {
            const value = draft[k.area] ?? k.prefix;
            const preview = `${cleanPrefix(value) || k.prefix}${k.next_label.slice(k.prefix.length)}`;
            return (
              <tr key={k.area || "evidence"}>
                <td>{k.name}</td>
                <td>
                  <Input
                    aria-label={`${k.name} prefix`}
                    value={value}
                    maxLength={11}
                    style={{ width: 110 }}
                    onChange={(e) => setDraft({ ...draft, [k.area]: e.target.value })}
                  />
                </td>
                <td className="mono">{preview}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
        <Button
          type="primary"
          disabled={!changed.length}
          loading={save.isPending}
          onClick={() => save.mutate(Object.fromEntries(changed.map((k) => [k.area, cleanPrefix(draft[k.area] ?? "")])))}
        >
          Save
        </Button>
        <Button
          disabled={!changed.length || save.isPending}
          onClick={() => setDraft(Object.fromEntries(kinds.map((k) => [k.area, k.prefix])))}
        >
          Cancel
        </Button>
      </div>
    </div>
  );
}

export function NumberingRight() {
  return (
    <PanelSection title="How numbering works">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p>Each kind of file has its own series: evidence EV-0001, court documents CD-0001, correspondence COR-0001.</p>
        <p>A prefix is 1–10 letters or digits followed by “-”. Two kinds can’t use the same prefix.</p>
        <p>Changing a prefix only affects new files. Old numbers never change, so nothing you have written goes stale.</p>
        <p>
          A court document or letter marked as evidence gets an evidence copy with its own EV number; the original keeps
          its number.
        </p>
      </div>
    </PanelSection>
  );
}
