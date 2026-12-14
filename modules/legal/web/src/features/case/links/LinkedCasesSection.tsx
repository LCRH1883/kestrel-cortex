import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Modal, Popconfirm, Select, Space } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { LINK_KINDS, linkedCasesApi, linkedCasesKey, type CaseLink } from "@caseorg/api-client/linkedCases";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";

/**
 * Case settings: Linked cases. Linked cases stay separate; the link lets the same evidence be used in each and
 * shows, read-only, how the other cases use an item. Unlinking ends that view; evidence already used stays.
 */
export function LinkedCasesSection({ proceeding: p }: { proceeding: Proceeding }) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const links = useQuery({ queryKey: linkedCasesKey(p.code), queryFn: () => linkedCasesApi.list(p.code) });
  const [editing, setEditing] = useState<CaseLink | "new" | null>(null);
  const refresh = async (other?: string) => {
    await qc.invalidateQueries({ queryKey: linkedCasesKey(p.code) });
    if (other) await qc.invalidateQueries({ queryKey: linkedCasesKey(other) });
    await qc.invalidateQueries({ queryKey: ["evidence-linked-cases"] });
  };
  const remove = useMutation({
    mutationFn: (link: CaseLink) => linkedCasesApi.remove(p.code, link.id),
    onSuccess: async (_, link) => {
      await refresh(link.case.code);
      message.success(`Unlinked from ${link.case.label || link.case.code}.`);
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't unlink."),
  });

  return (
    <>
      <h1 className="case-title">Linked cases</h1>
      <p className="case-sub">
        Each case stays separate: its claims, arguments, chronology, tags and notes stay its own. Linking lets you use
        the same evidence in both, and shows read-only how the other case uses an item, so different or conflicting
        uses are easy to see. Evidence appears in a linked case only after you use it there.
      </p>
      {links.isError && <Alert type="error" showIcon message="Couldn't load linked cases." />}
      {links.data?.length === 0 && <p className="case-missing">Not linked to any other case yet.</p>}
      {links.data?.map((link) => (
        <div key={link.id} className="case-pleading">
          <div>
            <Link to={`/c/${encodeURIComponent(link.case.code)}/case`}>
              <strong>{link.case.label || link.case.title || link.case.code}</strong>
            </Link>
            <span className="case-missing">
              {link.case.court_file_number ? ` · Court file ${link.case.court_file_number}` : " · not filed"}
              {link.kind_label && ` · ${link.kind_label}`}
            </span>
          </div>
          {link.note && <div style={{ whiteSpace: "pre-wrap", marginTop: 2 }}>{link.note}</div>}
          <Space style={{ marginTop: 6 }}>
            <Button size="small" onClick={() => setEditing(link)}>
              Edit
            </Button>
            <Popconfirm
              title={`Unlink ${link.case.label || link.case.code}?`}
              description="The read-only view ends. Evidence already used in either case stays there."
              okText="Unlink"
              onConfirm={() => remove.mutate(link)}
            >
              <Button size="small">Unlink</Button>
            </Popconfirm>
          </Space>
        </div>
      ))}
      <Button type="primary" size="small" style={{ marginTop: 12 }} onClick={() => setEditing("new")}>
        Link a case
      </Button>
      <LinkModal
        proceeding={p}
        link={editing}
        linked={new Set((links.data ?? []).map((l) => l.case.code))}
        onClose={() => setEditing(null)}
        onSaved={async (other) => {
          setEditing(null);
          await refresh(other);
        }}
      />
    </>
  );
}

function LinkModal({
  proceeding: p,
  link,
  linked,
  onClose,
  onSaved,
}: {
  proceeding: Proceeding;
  link: CaseLink | "new" | null;
  linked: Set<string>;
  onClose: () => void;
  onSaved: (otherCode: string) => void;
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
    onSuccess: (saved) => onSaved(saved.case.code),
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
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Space direction="vertical" style={{ width: "100%" }} size={12}>
        {isNew && (
          <label style={{ display: "block" }}>
            <div className="case-missing" style={{ marginBottom: 4 }}>Case</div>
            <Select
              showSearch
              style={{ width: "100%" }}
              aria-label="Case to link"
              placeholder={choices.length || cases.isPending ? "Choose a case" : "No other case to link"}
              value={other ?? undefined}
              onChange={setOther}
              optionFilterProp="label"
              options={choices.map((c) => ({ value: c.code, label: proceedingName(c) }))}
            />
          </label>
        )}
        <label style={{ display: "block" }}>
          <div className="case-missing" style={{ marginBottom: 4 }}>How they are related (optional)</div>
          <Select style={{ width: "100%" }} aria-label="How they are related" value={kind} onChange={setKind} options={LINK_KINDS} />
        </label>
        <label style={{ display: "block" }}>
          <div className="case-missing" style={{ marginBottom: 4 }}>Note (optional)</div>
          <Input.TextArea aria-label="Note" autoSize={{ minRows: 2, maxRows: 6 }} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
      </Space>
    </Modal>
  );
}
