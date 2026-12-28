import { useQuery } from "@tanstack/react-query";
import { Input, Select } from "antd";
import { useId } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { listOrderDocuments } from "./api";
import type { PinpointDraft } from "./pinpoint";

/** Where the court said it: the order or reasons, the exact page or paragraph, and what the ruling covers. */
export function PinpointFields({ code, value, onChange }: { code: string; value: PinpointDraft; onChange: (v: PinpointDraft) => void }) {
  const id = useId();
  const docs = useQuery({ queryKey: ["order-documents", code], queryFn: () => listOrderDocuments(code) });
  const options = (docs.data ?? []).map((d) => ({ value: d.version_id, label: [d.label, d.type, d.date].filter(Boolean).join(" · ") }));
  const set = (patch: Partial<PinpointDraft>) => onChange({ ...value, ...patch });
  return (
    <>
      <div className="apps-field">
        <label className="apps-field-label" htmlFor={`${id}-doc`}>Order or reasons</label>
        <Select
          id={`${id}-doc`}
          size="small"
          allowClear
          showSearch
          optionFilterProp="label"
          loading={docs.isPending}
          placeholder="Choose the court's document…"
          value={value.source_version_id ?? undefined}
          onChange={(v?: number) => set({ source_version_id: v ?? null })}
          options={options}
          popupMatchSelectWidth={false}
        />
        {docs.isSuccess && options.length === 0 && (
          <span className="muted">
            No made order or reasons in this case yet. Add it in <RefLink to={documentsUrl(code)}>court documents</RefLink> first.
          </span>
        )}
        {docs.isError && <span role="alert">The case's orders and reasons could not be listed.</span>}
      </div>
      <div className="apps-form-grid">
        <div className="apps-field">
          <label className="apps-field-label" htmlFor={`${id}-page`}>Page</label>
          <Input id={`${id}-page`} size="small" inputMode="numeric" placeholder="e.g. 12" value={value.source_page}
            onChange={(e) => set({ source_page: e.target.value })} />
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor={`${id}-para`}>Paragraph</label>
          <Input id={`${id}-para`} size="small" maxLength={30} placeholder="e.g. 42" value={value.source_paragraph}
            onChange={(e) => set({ source_paragraph: e.target.value })} />
        </div>
      </div>
      <div className="apps-field">
        <label className="apps-field-label" htmlFor={`${id}-scope`}>What the ruling covers (its scope)</label>
        <Input.TextArea id={`${id}-scope`} size="small" autoSize={{ minRows: 1, maxRows: 5 }} value={value.scope}
          placeholder="e.g. Liability only, for this application" onChange={(e) => set({ scope: e.target.value })} />
      </div>
    </>
  );
}
