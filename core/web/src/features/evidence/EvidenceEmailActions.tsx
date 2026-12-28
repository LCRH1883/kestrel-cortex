import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Form, Input, InputNumber, Modal, Select, Space, Flex } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { BulkCoding, useEvidenceCoding } from "./EvidenceCoding";
import type { EvidenceEmail } from "./evidenceEmail";

interface Props {
  code: string;
  rows: EvidenceEmail[];
  onClear: () => void;
}

export function EvidenceEmailActions({ code, rows, onClear }: Props) {
  const coding = useEvidenceCoding(code);
  const [placing, setPlacing] = useState(false);
  const labels = rows.map(row => row.label);
  const present = [...new Set(labels.flatMap(label => coding.data?.items[label]?.tags ?? []))];
  if (!rows.length) return null;
  return (
    <Flex gap={4} align="center" wrap>
      <span role="status">{rows.length} selected</span>
      <Button size="small" onClick={() => setPlacing(true)}>Add to binder…</Button>
      <Button size="small" type="link" onClick={onClear}>Clear</Button>
      <BulkCoding code={code} labels={labels} present={present} />
      {placing && <EmailBinder code={code} rows={rows} close={() => setPlacing(false)} />}
    </Flex>
  );
}

type Binder = {
  title: string;
  audience: string;
  editions: { id: number; number: number; frozen: boolean; leaf_count: number }[];
};

function EmailBinder({ code, rows, close }: Omit<Props, "onClear"> & { close: () => void }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [edition, setEdition] = useState<number>();
  const [volume, setVolume] = useState(1);
  const [tab, setTab] = useState("1");
  const [leaf, setLeaf] = useState(1);
  const root = `proceedings/${encodeURIComponent(code)}`;
  const binders = useQuery({
    queryKey: ["binders", code],
    queryFn: () => api<Binder[]>(`${root}/binders`),
  });
  const options = (binders.data ?? []).flatMap(b => b.editions.filter(e => !e.frozen).map(e => ({
    value: e.id, next: e.leaf_count + 1,
    label: `${b.title} · Edition ${e.number} · ${b.audience === "shareable" ? "Shareable" : "Private"}`,
  })));
  const place = useMutation({
    mutationFn: () => api<{ next_leaf: number }>(`${root}/binder-editions/${edition}/place-emails`, {
      method: "POST",
      body: JSON.stringify({
        emails: rows.map(({ label, version }) => ({ label, version })),
        volume, tab, leaf_start: leaf,
      }),
    }),
    onSuccess: result => {
      void qc.invalidateQueries({ queryKey: ["binders", code] });
      void qc.invalidateQueries({ queryKey: ["binder-edition", code, edition] });
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      message.success(`Added to volume ${volume}, leaves ${leaf}–${result.next_leaf - 1}.`);
      close();
    },
  });
  return (
    <Modal open title="Add emails to binder" okText="Add to binder" onCancel={() => { if (!place.isPending) close(); }}
      onOk={() => place.mutate()} confirmLoading={place.isPending}
      okButtonProps={{ disabled: !options.some(o => o.value === edition) }}>
      {binders.isError ? <Alert type="error" title={binders.error.message} /> :
        binders.isSuccess && !options.length ? <Alert type="info" title="Create a draft edition in Binders first." /> : (
          <Form layout="vertical" disabled={place.isPending}>
            <p>Only the selected emails will be added, in list order, without attachments. Each needs a fixed PDF.</p>
            <p className="mono" style={{ maxHeight: 90, overflow: "auto" }}>{rows.map(r => r.label).join(", ")}</p>
            <Form.Item label="Draft binder edition" required>
              <Select loading={binders.isPending} value={edition} options={options} placeholder="Choose a draft edition"
                onChange={id => { setEdition(id); setLeaf(options.find(o => o.value === id)!.next); }} />
            </Form.Item>
            <Space wrap>
              <Form.Item label="Volume"><InputNumber min={1} precision={0} value={volume} onChange={v => setVolume(v ?? 1)} /></Form.Item>
              <Form.Item label="Tab"><Input maxLength={20} value={tab} onChange={e => setTab(e.target.value)} /></Form.Item>
              <Form.Item label="First leaf"><InputNumber min={1} precision={0} value={leaf} onChange={v => setLeaf(v ?? 1)} /></Form.Item>
            </Space>
            {place.isError && <Alert type="error" title={place.error.message} />}
          </Form>
        )}
    </Modal>
  );
}
