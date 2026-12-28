import { useQuery } from "@tanstack/react-query";
import { Form, Input, Select } from "antd";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import type { ArgumentRow } from "../claims/legalApi";
import { PINPOINT_ROLES, type PinpointRole } from "./types";

export interface UseValue { claim?: string; argument?: number; role: PinpointRole; note: string }
export const NO_USE: UseValue = { role: "supporting", note: "" };

/** Where a pinpoint is used: the allegation, its argument, the role and a note. */
export function UseFields({ code, value, onChange, optional = false }: {
  code: string;
  value: UseValue;
  onChange: (next: UseValue) => void;
  /** A pinpoint can be saved without a use: role and note show once an allegation is chosen. */
  optional?: boolean;
}) {
  const { claim, argument, role, note } = value;
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });
  const args = useQuery({
    queryKey: ["arguments", code, claim],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments?claim=${claim}`),
    enabled: !!claim,
  });
  return (
    <>
      <Form.Item label={optional ? "Allegation (optional)" : "Allegation"} required={!optional}>
        <Select
          showSearch
          allowClear={optional}
          aria-label="Allegation"
          optionFilterProp="label"
          value={claim}
          onChange={(v) => onChange({ ...value, claim: v, argument: undefined })}
          options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
        />
      </Form.Item>
      {(!optional || claim) && (
        <>
          <Form.Item label="Argument (optional: otherwise the allegation itself)">
            <Select
              allowClear
              aria-label="Argument"
              disabled={!claim}
              value={argument}
              onChange={(v) => onChange({ ...value, argument: v })}
              options={(args.data ?? []).map((a) => ({ value: a.id, label: `${a.side_label}: ${a.title}` }))}
            />
          </Form.Item>
          <Form.Item label="Role">
            <Select aria-label="Role" value={role} onChange={(v) => onChange({ ...value, role: v })} options={PINPOINT_ROLES} className="au-w-role" />
          </Form.Item>
          <Form.Item label="Note (optional)">
            <Input.TextArea aria-label="Note" rows={2} value={note} onChange={(e) => onChange({ ...value, note: e.target.value })} />
          </Form.Item>
        </>
      )}
    </>
  );
}
