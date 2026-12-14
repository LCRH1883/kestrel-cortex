import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Form, Input, Modal, Select, Typography } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { attachPinpoint, PINPOINT_ROLES, type AuthorityDetail, type AuthorityRow, type PinpointRole } from "./types";

interface Props {
  code: string;
  open: boolean;
  onClose: () => void;
  /** Pin to an argument, or (without one) to the allegation itself. */
  target: { claim: string; argumentId?: number; argumentTitle?: string; elementId?: number; elementLabel?: string };
  /** Start from a known authority / pinpoint (Authorities page). */
  authorityId?: number;
  pinpointId?: number;
}

/** Pin one paragraph of an authority to an argument or allegation, without importing it again. */
export function CiteAuthorityModal({ code, open, onClose, target, authorityId, pinpointId }: Props) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [authority, setAuthority] = useState<number | undefined>(authorityId);
  const [pinpoint, setPinpoint] = useState<number | undefined>(pinpointId);
  const [role, setRole] = useState<PinpointRole>("supporting");
  const [note, setNote] = useState("");

  const list = useQuery({
    queryKey: ["authorities", code, ""],
    queryFn: () => api<AuthorityRow[]>(`proceedings/${code}/authorities`),
    enabled: open && !authorityId,
  });
  const detail = useQuery({
    queryKey: ["authority", code, authority],
    queryFn: () => api<AuthorityDetail>(`proceedings/${code}/authorities/${authority}`),
    enabled: open && !!authority,
  });

  const save = useMutation({
    mutationFn: () =>
      attachPinpoint(code, pinpoint!, {
        role,
        note,
        ...(target.argumentId
          ? { argument_id: target.argumentId }
          : target.elementId
            ? { element_id: target.elementId }
            : { claim: target.claim }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["brief", code] });
      qc.invalidateQueries({ queryKey: ["matrix", code] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["authority", code] });
      message.success("Authority cited");
      setNote("");
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <Modal
      title={
        target.argumentTitle
          ? `Cite authority · ${target.argumentTitle}`
          : target.elementLabel
            ? `Cite authority · ${target.elementLabel}`
            : `Cite authority on ${target.claim}`
      }
      open={open}
      onCancel={onClose}
      okText="Cite"
      okButtonProps={{ disabled: !pinpoint, loading: save.isPending }}
      onOk={() => save.mutate()}
      destroyOnHidden
    >
      <Form layout="vertical">
        {!authorityId && (
          <Form.Item label="Authority">
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="Search by name or citation"
              loading={list.isPending}
              value={authority}
              onChange={(v) => {
                setAuthority(v);
                setPinpoint(undefined);
              }}
              options={(list.data ?? []).map((a) => ({ value: a.id, label: a.citation }))}
            />
          </Form.Item>
        )}
        <Form.Item
          label="Pinpoint"
          extra={detail.data && detail.data.pinpoints.length === 0 ? "No pinpoints yet: add one on the Arguments & law page." : undefined}
        >
          <Select
            value={pinpoint}
            onChange={setPinpoint}
            disabled={!detail.data}
            options={(detail.data?.pinpoints ?? []).map((p) => ({
              value: p.id,
              label: `${p.label} — ${p.proposition.slice(0, 90)}`,
            }))}
          />
        </Form.Item>
        <Form.Item label="Role">
          <Select value={role} onChange={setRole} options={PINPOINT_ROLES} style={{ width: 200 }} />
        </Form.Item>
        <Form.Item label="Note (optional)">
          <Input.TextArea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
        </Form.Item>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          The pinpoint stays one record; citing it here adds a use in {code} only.
        </Typography.Text>
      </Form>
    </Modal>
  );
}
