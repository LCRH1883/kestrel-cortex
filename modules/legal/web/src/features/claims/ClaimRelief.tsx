import { LinkOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Form, Modal, Select } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { amountText, reliefApi, reliefKey, type ReliefItem } from "../case/relief/api";
import { NewReliefModal } from "../case/relief/ReliefSection";
import { TextAction } from "./ui";

export const claimReliefQuery = (code: string, localId: string) => ({
  queryKey: [...reliefKey(code), "claim", localId],
  queryFn: () => reliefApi.list(code, { claim: localId }),
});

/** The relief that rests on this claim. Relief is its own list; this tab links items to the claim. */
export function ClaimRelief({ code, localId, items }: { code: string; localId: string; items: ReliefItem[] }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: reliefKey(code) });
  const unlink = useMutation({
    mutationFn: (r: ReliefItem) =>
      reliefApi.update(code, r.local_id, { claims: r.claims.map((c) => c.local_id).filter((id) => id !== localId) }),
    onSuccess: refresh,
    onError: (e) => message.error(e instanceof ApiError ? e.message : "Could not unlink."),
  });
  const caseUrl = (id?: string) => `/c/${code}/case/relief${id ? `?relief=${encodeURIComponent(id)}` : ""}`;

  return (
    <div>
      <div className="cl-tabbar">
        <span className="cl-hint">Remedies this claim supports. One item can rest on several claims.</span>
        <Link to={caseUrl()} style={{ whiteSpace: "nowrap" }}>
          All relief
        </Link>
        <TextAction icon={<LinkOutlined />} onClick={() => setLinking(true)}>
          Link relief
        </TextAction>
        <TextAction icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          New relief for this claim
        </TextAction>
      </div>
      {items.length === 0 ? (
        <div className="cl-empty">No relief linked to this claim yet.</div>
      ) : (
        <ul className="cl-relief">
          {items.map((r) => {
            const others = r.claims.filter((c) => c.local_id !== localId).map((c) => c.local_id);
            return (
              <li key={r.id}>
                <div>
                  <Link to={caseUrl(r.local_id)}>
                    <span className="mono">{r.local_id}</span> {r.kind_label}
                  </Link>
                  <span className="muted">
                    {[amountText(r), r.status !== "sought" ? r.status_label : null, others.length ? `also on ${others.join(", ")}` : null]
                      .filter(Boolean)
                      .map((t) => ` · ${t}`)
                      .join("")}
                  </span>
                </div>
                <div className="cl-relief-wording">{r.wording}</div>
                <TextAction onClick={() => unlink.mutate(r)}>Unlink from {localId}</TextAction>
              </li>
            );
          })}
        </ul>
      )}
      <NewReliefModal code={code} open={adding} claims={[localId]} onClose={() => setAdding(false)} onAdded={() => void refresh()} />
      <LinkReliefModal code={code} localId={localId} open={linking} onClose={() => setLinking(false)} onLinked={refresh} />
    </div>
  );
}

function LinkReliefModal({
  code,
  localId,
  open,
  onClose,
  onLinked,
}: {
  code: string;
  localId: string;
  open: boolean;
  onClose: () => void;
  onLinked: () => Promise<unknown>;
}) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const all = useQuery({ queryKey: [...reliefKey(code), "all"], queryFn: () => reliefApi.list(code), enabled: open });
  const candidates = (all.data ?? []).filter((r) => !r.claims.some((c) => c.local_id === localId));
  const link = useMutation({
    mutationFn: async () => {
      for (const id of chosen) {
        const r = candidates.find((x) => x.local_id === id);
        if (r) await reliefApi.update(code, id, { claims: [...r.claims.map((c) => c.local_id), localId] });
      }
    },
    onSuccess: async () => {
      await onLinked();
      setChosen([]);
      onClose();
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not link."),
  });
  return (
    <Modal
      open={open}
      title={`Link relief to ${localId}`}
      okText="Link"
      okButtonProps={{ disabled: chosen.length === 0 }}
      onOk={() => link.mutate()}
      onCancel={onClose}
      confirmLoading={link.isPending}
      destroyOnHidden
    >
      {error && <div className="cl-empty" role="alert">{error}</div>}
      <Form layout="vertical" size="small" name="relief-link">
        <Form.Item label="Relief items" htmlFor="relief-link-items">
          <Select
            id="relief-link-items"
            mode="multiple"
            value={chosen}
            onChange={setChosen}
            loading={all.isPending}
            placeholder={candidates.length || all.isPending ? "Choose items" : "Every item is already linked"}
            options={candidates.map((r) => ({
              value: r.local_id,
              label: `${r.local_id} · ${r.kind_label} · ${r.claims.length ? `on ${r.claims.map((c) => c.local_id).join(", ")}` : "general"}`,
            }))}
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}
