import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Checkbox, Form, Input, InputNumber, Modal, Select } from "antd";
import { useEffect, useMemo, useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { BinderRow } from "@caseorg/legal-web/features/binders/types";

interface Props {
  code: string;
  label: string;
  version: number;
  attachmentCount: number;
  open: boolean;
  onClose: () => void;
}

interface PlaceResponse {
  placed: { label: string; leaf_start: number; leaf_end: number; pages: number; role: string }[];
  skipped: { label: string; reason: string; detail: string }[];
  next_leaf: number;
}

/** Place an email's fixed PDF and (optionally) its visible attachments consecutively in a draft binder edition. */
export function PlaceFamilyModal({ code, label, version, attachmentCount, open, onClose }: Props) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [editionId, setEditionId] = useState<number>();
  const [volume, setVolume] = useState<number>(1);
  const [tab, setTab] = useState("1");
  const [leafStart, setLeafStart] = useState<number>(1);
  const [printedLabel, setPrintedLabel] = useState("");
  const [includeAttachments, setIncludeAttachments] = useState(attachmentCount > 0);
  const [skipPrivileged, setSkipPrivileged] = useState(false);
  const [note, setNote] = useState("");

  const binders = useQuery({
    queryKey: ["binders", code],
    queryFn: () => api<BinderRow[]>(`proceedings/${code}/binders`),
    enabled: open,
  });

  const draftEditions = useMemo(() => {
    const out: { id: number; label: string; audience: string; leafCount: number }[] = [];
    for (const b of binders.data ?? []) {
      for (const e of b.editions) {
        if (!e.frozen) {
          out.push({
            id: e.id,
            label: `${b.title} — Ed ${e.number} (${b.audience === "shareable" ? "Court / shareable" : "Private"})`,
            audience: b.audience,
            leafCount: e.leaf_count,
          });
        }
      }
    }
    return out;
  }, [binders.data]);

  const selectedEdition = draftEditions.find((e) => e.id === editionId);

  useEffect(() => {
    if (open && !editionId && draftEditions.length > 0) {
      setEditionId(draftEditions[0].id);
      setLeafStart(draftEditions[0].leafCount + 1);
    }
  }, [open, editionId, draftEditions]);

  const place = useMutation({
    mutationFn: () =>
      api<PlaceResponse>(`proceedings/${code}/binder-editions/${editionId}/place-family`, {
        method: "POST",
        body: JSON.stringify({
          label,
          version,
          volume,
          tab,
          leaf_start: leafStart,
          include_attachments: includeAttachments,
          skip_privileged: skipPrivileged,
          printed_label: printedLabel,
          note,
        }),
      }),
    onSuccess: (res) => {
      const placedSummary = res.placed.map((p) => `${p.label} (leaves ${p.leaf_start}–${p.leaf_end})`).join(", ");
      if (res.skipped.length) {
        message.warning(`Placed ${placedSummary}. Skipped: ${res.skipped.map((s) => `${s.label} (${s.reason})`).join(", ")}`);
      } else {
        message.success(`Placed ${placedSummary}`);
      }
      qc.invalidateQueries({ queryKey: ["correspondence", code, label] });
      qc.invalidateQueries({ queryKey: ["binders", code] });
      onClose();
    },
  });

  return (
    <Modal
      open={open}
      title={`Place ${label} in binder`}
      okText="Place"
      onCancel={onClose}
      onOk={() => place.mutate()}
      okButtonProps={{ disabled: !editionId, loading: place.isPending }}
      destroyOnHidden
    >
      {draftEditions.length === 0 && !binders.isPending ? (
        <Alert
          type="info"
          showIcon
          title="No draft binder editions exist in this proceeding. Create a binder or a new edition on the Binders screen first."
        />
      ) : (
        <Form layout="vertical" size="small">
          {place.isError && (
            <Alert type="error" showIcon style={{ marginBottom: 12 }} title={place.error.message} />
          )}
          <Form.Item label="Draft binder edition" required>
            <Select
              value={editionId}
              onChange={(id) => {
                setEditionId(id);
                const ed = draftEditions.find((e) => e.id === id);
                if (ed) setLeafStart(ed.leafCount + 1);
              }}
              options={draftEditions.map((e) => ({ value: e.id, label: e.label }))}
              placeholder="Choose a draft edition"
            />
          </Form.Item>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
            <Form.Item label="Volume">
              <InputNumber min={1} value={volume} onChange={(v) => setVolume(v ?? 1)} style={{ width: "100%" }} />
            </Form.Item>
            <Form.Item label="Tab">
              <Input value={tab} onChange={(e) => setTab(e.target.value)} placeholder="e.g. 7 or A" />
            </Form.Item>
            <Form.Item label="First leaf">
              <InputNumber min={1} value={leafStart} onChange={(v) => setLeafStart(v ?? 1)} style={{ width: "100%" }} />
            </Form.Item>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr", gap: 8 }}>
            <Form.Item label="First printed label">
              <Input value={printedLabel} onChange={(e) => setPrintedLabel(e.target.value)} placeholder="Optional" />
            </Form.Item>
            <Form.Item label="Note">
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional" />
            </Form.Item>
          </div>
          {attachmentCount > 0 && (
            <Form.Item style={{ marginBottom: 6 }}>
              <Checkbox checked={includeAttachments} onChange={(e) => setIncludeAttachments(e.target.checked)}>
                Also place {attachmentCount} visible attachment{attachmentCount === 1 ? "" : "s"} consecutively (those with PDF pages)
              </Checkbox>
            </Form.Item>
          )}
          {includeAttachments && selectedEdition?.audience === "shareable" && (
            <Form.Item style={{ marginBottom: 0 }}>
              <Checkbox checked={skipPrivileged} onChange={(e) => setSkipPrivileged(e.target.checked)}>
                Skip privileged attachments instead of stopping (court binder)
              </Checkbox>
            </Form.Item>
          )}
        </Form>
      )}
    </Modal>
  );
}
