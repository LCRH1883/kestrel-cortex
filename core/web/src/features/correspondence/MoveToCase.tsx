import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Popconfirm } from "antd";
import { useEffect, useState } from "react";
import { FolderOpenOutlined } from "@caseorg/ui/icons";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import { MAX_CASES } from "../inbox/caseHintWords";
import { CasePick } from "../inbox/CasePick";
import { Disclosure } from "../inbox/Disclosure";
import "../inbox/inboxMailWorkspace.css";
import type { AssignResponse, InboxRow } from "../inbox/types";

/** The cases a row is in (approved), each once. */
export const casesOf = (row: InboxRow) => [
  ...new Set(row.proceedings.filter((g) => g.status === "approved").map((g) => g.code)),
];

/** Take an item (and its attachments) out of one case. It goes back to To file unless another case has it.
 * `not_released`: why it can't be filed in another case yet. */
export function takeOutOfCase(code: string, label: string, reason: string) {
  return api<{ not_released?: string[] }>(`proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/move`, {
    method: "POST",
    body: JSON.stringify({ to: "inbox", reason }),
  });
}

export async function removeFromCase(code: string, label: string): Promise<void> {
  await takeOutOfCase(code, label, "Removed from this case");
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
 * Sort correspondence: the cases an email or letter is in (each can be removed), and "File in a case" for one or more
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

  const form = (
    <div className="move-cases">
      <CasePick
        multiple
        ids={ids}
        label={rows.length > 1 ? `File ${rows.length} items in` : "File in"}
        value={chosen}
        onChange={(codes) => setChosen(codes.slice(0, MAX_CASES))}
        disabled={move.isPending}
        empty={proceedings.isPending ? "Loading cases…" : "It is already in every case."}
        cases={(proceedings.data ?? []).filter((p) => !inAll.has(p.code))}
      />
      <Button block type="primary" icon={<FolderOpenOutlined aria-hidden />} disabled={!chosen.length} loading={move.isPending}
        onClick={() => move.mutate()}>
        {chosen.length > 1 ? `File in ${chosen.length} cases` : chosen.length ? `File in ${chosen[0]}` : "File in a case"}
      </Button>
      <p className="note">Attachments go with their email. It stays correspondence, not evidence.</p>
    </div>
  );
  return (
    <div className="move-cases">
      {single && inCases.map((c) => (
        <div key={c} className="move-case-in">
          <span className="muted">In</span>
          <RefLink className="id" to={correspondenceUrl(c, single.label)} title={`Open ${single.label} in ${c}`}>{c}</RefLink>
          <Popconfirm
            title={`Remove ${single.label} from ${c}?`}
            description={
              inCases.length > 1
                ? "It stays in the other cases. Its attachments leave with it."
                : "It goes back to Inbox → Mail (To file). Its attachments go with it."
            }
            okText="Remove"
            onConfirm={() => remove.mutate({ code: c, label: single.label })}
          >
            <Button size="small" type="link" loading={remove.isPending}>Remove from case</Button>
          </Popconfirm>
        </div>
      ))}
      {inCases.length ? <Disclosure label="File in another case">{form}</Disclosure> : form}
    </div>
  );
}
