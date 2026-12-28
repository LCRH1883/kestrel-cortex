import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Modal, Table } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { resetChatAccess } from "../chats/cache";

export interface CopyGap {
  label: string;
  title: string;
  /** The original's number; null when it is no longer in this case. */
  original: string | null;
  missing: string[];
}

/** Copies in the case without the privilege tag or restriction their original has. */
export const copyGapsQuery = (code: string) => ({
  queryKey: ["copy-protection", code],
  queryFn: () => api<{ copies: CopyGap[] }>(`proceedings/${encodeURIComponent(code)}/copy-protection`),
  staleTime: 30_000,
});

/** Protect those copies like their originals, or leave them as they are; either way they are not asked about again. */
export function CopyProtection({ code, open, onClose }: { code: string; open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const gaps = useQuery({ ...copyGapsQuery(code), enabled: open });
  const rows = gaps.data?.copies ?? [];
  const decide = useMutation({
    mutationFn: ({ labels, action }: { labels: string[]; action: "protect" | "leave" }) =>
      api<{ copies: CopyGap[]; done: string[] }>(`proceedings/${encodeURIComponent(code)}/copy-protection`, {
        method: "POST", body: JSON.stringify({ labels, action }),
      }),
    onSuccess: (res, { action }) => {
      queryClient.setQueryData(["copy-protection", code], { copies: res.copies });
      void queryClient.invalidateQueries({ queryKey: ["evidence", code] });
      void queryClient.invalidateQueries({ queryKey: ["item-review"] });
      void resetChatAccess(queryClient, code);
      const n = res.done.length === 1 ? res.done[0] : `${res.done.length} copies`;
      message.success(action === "protect" ? `Protected ${n}.` : `Left ${n} as before.`);
      if (!res.copies.length) onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Modal open={open} onCancel={onClose} width={720} title="Copies without their original’s protection" destroyOnHidden
      footer={<>
        <Button onClick={onClose}>Close</Button>
        <Button type="primary" disabled={!rows.length} loading={decide.isPending}
          onClick={() => decide.mutate({ labels: rows.map((r) => r.label), action: "protect" })}>
          {rows.length > 1 ? `Protect all ${rows.length}` : "Protect"}
        </Button>
      </>}>
      <p className="note" style={{ marginBottom: 12 }}>
        The original was marked after the copy was made, so the copy can still be shared or used in court. New marks
        reach copies by themselves.
      </p>
      <Table<CopyGap> size="small" rowKey="label" dataSource={rows} loading={gaps.isPending && open}
        pagination={rows.length > 20 ? { pageSize: 20 } : false}
        locale={{ emptyText: gaps.isError ? gaps.error.message : "Every copy is protected like its original." }}
        columns={[
          { title: "Copy", render: (_, r) => <><RefLink to={evidenceUrl(code, r.label)} className="mono">{r.label}</RefLink> {r.title}</> },
          { title: "Original", width: 110, render: (_, r) => (r.original ? <RefLink to={evidenceUrl(code, r.original)} className="mono">{r.original}</RefLink> : <span className="muted">Not in this case now</span>) },
          { title: "Original is marked", width: 180, render: (_, r) => r.missing.join(", ") },
          { title: "", width: 110, align: "right", render: (_, r) => (
            <Button size="small" type="text" disabled={decide.isPending} aria-label={`Leave ${r.label} as it is`}
              onClick={() => decide.mutate({ labels: [r.label], action: "leave" })}>Leave as is</Button>
          ) },
        ]} />
    </Modal>
  );
}
