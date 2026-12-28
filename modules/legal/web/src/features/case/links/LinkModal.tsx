import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Input, Modal, Select } from "antd";
import { useState } from "react";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { LINK_KINDS, linkedCasesApi, type CaseLink } from "@caseorg/api-client/linkedCases";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";

/** Link another case, or change how a linked one is related and its note. */
export function LinkModal({ proceeding: p, link, linked, onClose, onSaved }: {
  proceeding: Proceeding;
  link: CaseLink | "new" | null;
  linked: Set<string>;
  onClose: () => void;
  onSaved: (saved: CaseLink) => void;
}) {
  const isNew = link === "new";
  const [other, setOther] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const cases = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings"), enabled: isNew });
  const choices = (cases.data ?? []).filter((c) => c.code !== p.code && !linked.has(c.code));

  const save = useMutation({
    mutationFn: () =>
      isNew
        ? linkedCasesApi.create(p.code, { code: other!, kind, note })
        : linkedCasesApi.update(p.code, (link as CaseLink).id, { kind, note }),
    onSuccess: onSaved,
    onError: (err) => setError(err instanceof ApiError ? err.message : "Couldn't save the link."),
  });

  return (
    <Modal
      open={link !== null}
      title={isNew ? "Link a case" : `Link to ${(link as CaseLink | null)?.case.label ?? ""}`}
      okText={isNew ? "Link" : "Save"}
      okButtonProps={{ disabled: isNew && !other }}
      confirmLoading={save.isPending}
      onOk={() => save.mutate()}
      onCancel={onClose}
      destroyOnHidden
      afterOpenChange={(open) => {
        if (!open) return;
        setError(null);
        setOther(null);
        setKind(isNew || !link ? "" : link.kind);
        setNote(isNew || !link ? "" : link.note);
      }}
    >
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <div className="case-fields">
        {isNew && (
          <label>
            <span className="case-label">Case</span>
            <Select
              showSearch
              aria-label="Case to link"
              placeholder={choices.length || cases.isPending ? "Choose a case" : "No other case to link"}
              value={other ?? undefined}
              onChange={setOther}
              optionFilterProp="label"
              options={choices.map((c) => ({ value: c.code, label: proceedingName(c) }))}
            />
          </label>
        )}
        <label>
          <span className="case-label">How they are related (optional)</span>
          <Select aria-label="How they are related" value={kind} onChange={setKind} options={LINK_KINDS} />
        </label>
        <label>
          <span className="case-label">Note (optional)</span>
          <Input.TextArea aria-label="Note" autoSize={{ minRows: 2, maxRows: 6 }} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
      </div>
    </Modal>
  );
}
