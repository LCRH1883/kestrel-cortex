import { ArrowDownOutlined, ArrowUpOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Form, Popconfirm, Space, Typography } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { groupsQueryKey } from "@caseorg/ui/parties/api";
import { PartySidesSection } from "../parties/PartySides";
import { amountText, RELIEF_SIDES, reliefApi, reliefKey, type ReliefItem } from "./api";
import { ReliefForm, reliefBody, type ReliefValues } from "./ReliefForm";

/** Right panel for one relief item: details, claims, who seeks it and against whom, order, delete. */
export function ReliefDetail({
  code,
  item: r,
  all,
  onGone,
}: {
  code: string;
  item: ReliefItem;
  /** Every item in pleading order, for moving this one up or down. */
  all: ReliefItem[];
  onGone: () => void;
}) {
  const [form] = Form.useForm<ReliefValues>();
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const { message } = AntApp.useApp();

  useEffect(() => {
    setError(null);
    form.setFieldsValue({
      kind: r.kind,
      wording: r.wording,
      amount: r.amount ?? "",
      currency: r.currency,
      status: r.status,
      claims: r.claims.map((c) => c.local_id),
      notes: r.notes,
    });
  }, [r, form]);

  const refresh = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: reliefKey(code) }),
      qc.invalidateQueries({ queryKey: groupsQueryKey(code) }),
    ]);
  const fail = (fallback: string) => (err: unknown) => setError(err instanceof ApiError ? err.message : fallback);
  const save = useMutation({
    mutationFn: (v: ReliefValues) => reliefApi.update(code, r.local_id, reliefBody(v, true)),
    onSuccess: async () => {
      setError(null);
      await refresh();
      message.success("Saved");
    },
    onError: fail("Could not save."),
  });
  const move = useMutation({
    mutationFn: (step: -1 | 1) => {
      const ids = all.map((x) => x.local_id);
      const i = ids.indexOf(r.local_id);
      [ids[i], ids[i + step]] = [ids[i + step], ids[i]];
      return reliefApi.reorder(code, ids);
    },
    onSuccess: refresh,
    onError: fail("Could not move."),
  });
  const remove = useMutation({
    mutationFn: () => reliefApi.remove(code, r.local_id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: fail("Could not delete."),
  });
  const pos = all.findIndex((x) => x.local_id === r.local_id);

  return (
    <div>
      <div className="case-detail">
        <Typography.Title level={5} style={{ margin: "4px 0 0" }}>
          <span className="mono">{r.local_id}</span> {r.kind_label}
        </Typography.Title>
        <Typography.Text type="secondary">
          {[r.claims.length ? `Rests on ${r.claims.map((c) => c.local_id).join(", ")}` : "General relief", r.status_label, amountText(r)]
            .filter(Boolean)
            .join(" · ")}
        </Typography.Text>
        {error && <Alert type="error" showIcon message={error} style={{ margin: "8px 0" }} />}
      </div>
      <PanelSection title="Details">
        <ReliefForm code={code} form={form} formName="relief-detail" withStatus onFinish={(v) => save.mutate(v)} />
        <Button type="primary" size="small" loading={save.isPending} onClick={() => form.submit()}>
          Save
        </Button>
      </PanelSection>
      <PartySidesSection
        code={code}
        title={`Parties to ${r.local_id}`}
        defs={RELIEF_SIDES}
        sides={r.sides}
        onSave={(relation, body) => reliefApi.setSide(code, r.local_id, relation, body)}
        onSaved={refresh}
      />
      <PanelSection title="Order">
        <p className="case-missing" style={{ marginTop: 0 }}>
          Number {pos + 1} of {all.length} in the pleading. Its ID stays {r.local_id}.
        </p>
        <Space>
          <Button size="small" icon={<ArrowUpOutlined />} disabled={pos <= 0} loading={move.isPending} onClick={() => move.mutate(-1)}>
            Move up
          </Button>
          <Button
            size="small"
            icon={<ArrowDownOutlined />}
            disabled={pos < 0 || pos >= all.length - 1}
            loading={move.isPending}
            onClick={() => move.mutate(1)}
          >
            Move down
          </Button>
        </Space>
      </PanelSection>
      <PanelSection title="Delete">
        <p className="case-missing" style={{ marginTop: 0 }}>
          {r.answered
            ? "Another party has answered this item. Set its status to Abandoned instead."
            : "Removes the item from this list. Other items keep their R-numbers."}
        </p>
        <Popconfirm title={`Delete ${r.local_id}?`} okText="Delete" onConfirm={() => remove.mutate()} disabled={r.answered > 0}>
          <Button size="small" danger loading={remove.isPending} disabled={r.answered > 0}>
            Delete relief
          </Button>
        </Popconfirm>
      </PanelSection>
    </div>
  );
}
