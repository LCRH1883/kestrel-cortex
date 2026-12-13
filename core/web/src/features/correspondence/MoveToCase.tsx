import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Popconfirm, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import type { AssignResponse, InboxRow } from "../inbox/types";

/** The cases a row is in (approved), each once. */
export const casesOf = (row: InboxRow) => [
  ...new Set(row.proceedings.filter((g) => g.status === "approved").map((g) => g.code)),
];

/** Take an item (and its attachments) out of one case. It goes back to Unsorted unless another case has it. */
export async function removeFromCase(code: string, label: string): Promise<void> {
  await api(`proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/move`, {
    method: "POST",
    body: JSON.stringify({ to: "inbox", reason: "Removed from this case" }),
  });
}

export function useRemoveFromCase() {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  return useMutation({
    mutationFn: ({ code, label }: { code: string; label: string }) => removeFromCase(code, label),
    onSuccess: (_, { code, label }) => {
      message.success(`${label} removed from ${code}`);
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
    },
    onError: (e: Error) => message.error(e.message),
  });
}

/**
 * Sort correspondence: the cases an email or letter is in (each can be removed), and "Move to case" for one or more
 * selected rows. An email's attachments always go with it. Nothing else to choose.
 */
export function MoveToCase({ rows, onDone }: { rows: InboxRow[]; onDone?: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [chosen, setChosen] = useState<string[]>([]);
  const ids = rows.map((r) => r.id);
  const idKey = ids.join(",");
  useEffect(() => setChosen([]), [idKey]);
  const single = rows.length === 1 ? rows[0] : undefined;
  const inCases = single ? casesOf(single) : [];
  // A case every selected row is already in has nothing left to add.
  const inAll = new Set(
    (proceedings.data ?? []).map((p) => p.code).filter((c) => rows.length > 0 && rows.every((r) => casesOf(r).includes(c))),
  );
  const remove = useRemoveFromCase();
  const move = useMutation({
    mutationFn: () =>
      api<AssignResponse>("inbox/bulk", {
        method: "POST",
        body: JSON.stringify({ ids, action: "assign", proceedings: chosen }),
      }),
    onSuccess: () => {
      const what = rows.length === 1 ? rows[0].label : `${rows.length} items`;
      message.success(`${what} moved to ${chosen.join(", ")}`);
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      setChosen([]);
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <div className="form-rows" style={{ padding: "8px 12px", display: "grid", gap: 8 }}>
      {single && (
        <div>
          <div className="muted" style={{ fontSize: 12 }}>In</div>
          {inCases.length === 0 ? (
            <div className="muted">No case yet (Unsorted)</div>
          ) : (
            inCases.map((c) => (
              <div key={c} style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
                <RefLink to={correspondenceUrl(c, single.label)} title={`Open ${single.label} in ${c}`}>
                  <span className="mono">{c}</span>
                </RefLink>
                <Popconfirm
                  title={`Remove ${single.label} from ${c}?`}
                  description={
                    inCases.length > 1
                      ? "It stays in the other cases. Its attachments leave with it."
                      : "It goes back to Unsorted. Its attachments go with it."
                  }
                  okText="Remove"
                  onConfirm={() => remove.mutate({ code: c, label: single.label })}
                >
                  <Button size="small" type="link" style={{ padding: 0, height: 20 }} loading={remove.isPending}>
                    Remove from case
                  </Button>
                </Popconfirm>
              </div>
            ))
          )}
        </div>
      )}
      <Select
        size="small"
        mode="multiple"
        aria-label="Cases to move to"
        placeholder={rows.length > 1 ? `Move ${rows.length} items to…` : "Move to case…"}
        style={{ width: "100%" }}
        showSearch={{ optionFilterProp: "label" }}
        value={chosen}
        onChange={setChosen}
        disabled={move.isPending}
        options={(proceedings.data ?? [])
          .filter((p) => !inAll.has(p.code))
          .map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
      />
      <div style={{ display: "flex", justifyContent: "flex-end" }}>
        <Button
          size="small"
          type="primary"
          disabled={!chosen.length}
          loading={move.isPending}
          onClick={() => move.mutate()}
        >
          {chosen.length > 1 ? `Move to ${chosen.length} cases` : chosen.length ? `Move to ${chosen[0]}` : "Move to case"}
        </Button>
      </div>
      <p className="note" style={{ margin: 0 }}>
        Attachments always go with their email. It stays correspondence: use Convert to evidence in the case to make
        an evidence copy.
      </p>
    </div>
  );
}
