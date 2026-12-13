import { PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Form, Modal, Segmented, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { amountText, reliefApi, type ReliefItem } from "./api";
import { ReliefForm, reliefBody, type ReliefValues } from "./ReliefForm";

type Scope = "all" | "general" | "linked";

/** Centre of the Relief sought section: every remedy asked for, in pleading order. */
export function ReliefSection({
  code,
  items,
  loading,
  selectedId,
  onSelect,
  onAdded,
}: {
  code: string;
  items: ReliefItem[] | undefined;
  loading: boolean;
  selectedId?: string;
  onSelect: (id: string) => void;
  onAdded: (id: string) => void;
}) {
  const [adding, setAdding] = useState(false);
  const [scope, setScope] = useState<Scope>("all");
  const list = (items ?? []).filter((r) =>
    scope === "all" ? true : scope === "general" ? r.claims.length === 0 : r.claims.length > 0,
  );

  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <h1 className="case-title">Relief sought</h1>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          New relief
        </Button>
      </div>
      <p className="case-sub">
        Every remedy asked for, in the order the pleading lists them. Link an item to the claims it rests on, or leave
        it unlinked for general relief such as costs and interest. R-numbers stay the same when you reorder.
      </p>
      <Segmented<Scope>
        aria-label="Show"
        size="small"
        value={scope}
        onChange={setScope}
        options={[
          { value: "all", label: "All" },
          { value: "general", label: "General" },
          { value: "linked", label: "Linked to a claim" },
        ]}
        style={{ marginBottom: 8 }}
      />
      {loading && <Skeleton active />}
      {!loading && (items ?? []).length === 0 && <p className="case-missing">No relief recorded yet.</p>}
      {!loading && list.length > 0 && (
        <PanelSection title={scope === "all" ? "In pleading order" : scope === "general" ? "General relief" : "Linked to a claim"} count={list.length}>
          {list.map((r) => (
            <ListRow
              key={r.id}
              selected={r.local_id === selectedId}
              title={
                <span>
                  {/* The wording is what was asked for; the kind alone ("Other") says little. */}
                  <span className="mono">{r.local_id}</span> {r.wording || r.kind_label}
                </span>
              }
              meta={[
                r.wording && r.kind !== "other" ? r.kind_label : null,
                r.claims.length ? `rests on ${r.claims.map((c) => c.local_id).join(", ")}` : "general",
                r.status !== "sought" ? r.status_label : null,
              ]
                .filter(Boolean)
                .join(" · ")}
              trailing={amountText(r) || undefined}
              onClick={() => onSelect(r.local_id)}
            />
          ))}
        </PanelSection>
      )}
      <NewReliefModal code={code} open={adding} onClose={() => setAdding(false)} onAdded={onAdded} />
    </>
  );
}

/** Add a relief item; `claims` pre-links it (e.g. from a claim's Relief tab). */
export function NewReliefModal({
  code,
  open,
  claims = [],
  onClose,
  onAdded,
}: {
  code: string;
  open: boolean;
  claims?: string[];
  onClose: () => void;
  onAdded: (id: string) => void;
}) {
  const [form] = Form.useForm<ReliefValues>();
  const [error, setError] = useState<string | null>(null);
  const preset = claims.join(",");
  useEffect(() => {
    if (!open) return;
    setError(null);
    form.resetFields();
    form.setFieldsValue({ kind: "general_damages", currency: "CAD", claims: preset ? preset.split(",") : [] });
  }, [open, form, preset]);
  const add = useMutation({
    mutationFn: (v: ReliefValues) => reliefApi.create(code, reliefBody(v, false)),
    onSuccess: (r) => {
      onAdded(r.local_id);
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not add."),
  });
  return (
    <Modal open={open} title="New relief" okText="Add" onOk={() => form.submit()} onCancel={onClose} confirmLoading={add.isPending} destroyOnHidden width={560}>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <ReliefForm code={code} form={form} formName="relief-add" withStatus={false} onFinish={(v) => add.mutate(v)} />
    </Modal>
  );
}
