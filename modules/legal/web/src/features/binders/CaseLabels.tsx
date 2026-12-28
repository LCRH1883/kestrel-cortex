import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, InputNumber, Select } from "antd";
import { FileTextOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, newTabItem, tidy, useMenuKit } from "../claims/menuKit";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { Field } from "./binderParts";
import { EXHIBIT_STATUS_LABEL, type AliasRow, type ExhibitRow, type ExhibitStatus } from "./types";

/** Right-click on a case label or exhibit: look it up, open its evidence, copy. */
function useLabelMenu(code: string, onQuery: (q: string) => void) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const itemsFor = (label: string, evidence: string | null | undefined, extra?: string) =>
    tidy([
      { key: "find", label: `Find ${label}`, icon: <SearchOutlined />, onSelect: () => onQuery(label) },
      !!evidence && {
        key: "evidence",
        label: `Open ${evidence}`,
        icon: <FileTextOutlined />,
        onSelect: () => navigate(evidenceUrl(code, evidence)),
      },
      !!evidence && newTabItem(kit, evidenceUrl(code, evidence)),
      { type: "divider" },
      copyItem(kit, "copy-label", `Copy ${label}`, label),
      !!extra && copyItem(kit, "copy-line", "Copy line", extra),
    ]);
  return { bind, menu, itemsFor };
}

/** Left panel: this proceeding's case labels; choosing one looks it up. */
export function AliasList({ code, rows, onQuery }: { code: string; rows: AliasRow[]; onQuery: (q: string) => void }) {
  const m = useLabelMenu(code, onQuery);
  if (!rows.length) return <p className="muted u4-p">No case labels yet. Add one in the right panel.</p>;
  return (
    <>
    {m.menu}
    <ul className="u4-plain" aria-label="Case labels">
      {rows.map((a) => (
        <li key={a.id} {...m.bind(() => m.itemsFor(a.label, a.evidence_label, `${a.label} = ${a.evidence_label}`))}>
          <ListRow
            title={<span className="mono">{a.label}</span>}
            meta={
              a.evidence_label ? (
                <RefLink to={evidenceUrl(code, a.evidence_label)} title="Open the evidence details">
                  <span className="mono">{a.evidence_label}</span>
                </RefLink>
              ) : (
                <span className="mono">{a.evidence_label}</span>
              )
            }
            withLinks={!!a.evidence_label}
            aria-label={`Find ${a.label} (${a.evidence_label}${a.evidence_title ? `, ${a.evidence_title}` : ""})`}
            onClick={() => onQuery(a.label)}
          />
        </li>
      ))}
    </ul>
    </>
  );
}

/** Left panel: court exhibits; choosing one looks it up. */
export function ExhibitList({ code, rows, onQuery }: { code: string; rows: ExhibitRow[]; onQuery: (q: string) => void }) {
  const m = useLabelMenu(code, onQuery);
  if (!rows.length) return <p className="muted u4-p">No court exhibits yet.</p>;
  return (
    <>
    {m.menu}
    <ul className="u4-plain" aria-label="Court exhibits">
      {rows.map((x) => (
        <li
          key={x.id}
          {...m.bind(() =>
            m.itemsFor(
              x.designation,
              x.evidence_label,
              `${x.designation}${x.hearing ? ` (${x.hearing})` : ""}: ${x.evidence_label}${x.version ? ` v${x.version}` : ""}`,
            ),
          )}
        >
          <ListRow
            title={x.designation}
            secondary={
              <RefLink to={evidenceUrl(code, x.evidence_label)} title="Open the evidence details">
                <span className="mono">
                  {x.evidence_label}
                  {x.version ? ` v${x.version}` : ""}
                </span>
              </RefLink>
            }
            withLinks
            trailing={
              <StatusChip tone={x.status === "marked" ? "ok" : "neutral"}>{EXHIBIT_STATUS_LABEL[x.status]}</StatusChip>
            }
            aria-label={`Find ${x.designation}${x.hearing ? `, ${x.hearing}` : ""}: ${x.evidence_label}, ${EXHIBIT_STATUS_LABEL[x.status]}`}
            onClick={() => onQuery(x.designation)}
          />
        </li>
      ))}
    </ul>
    </>
  );
}

function useDone(code: string, key: string, msg: string, reset: () => void) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  return () => {
    qc.invalidateQueries({ queryKey: [key, code] });
    qc.invalidateQueries({ queryKey: ["binder-resolve", code] });
    message.success(msg);
    reset();
  };
}

/** Right (Add tab): give a document this proceeding's own label (e.g. C1-D017). */
export function AliasForm({ code }: { code: string }) {
  const [label, setLabel] = useState("");
  const [evidence, setEvidence] = useState("");
  const [namespace, setNamespace] = useState("");
  const [issuer, setIssuer] = useState("");
  const [notes, setNotes] = useState("");
  const done = useDone(code, "binder-aliases", "Case label added.", () => {
    setLabel("");
    setEvidence("");
    setNotes("");
  });
  const add = useMutation({
    mutationFn: () =>
      api<AliasRow>(`proceedings/${code}/aliases`, {
        method: "POST",
        body: JSON.stringify({ label: label.trim(), evidence_label: evidence.trim(), namespace, issuer, notes }),
      }),
    onSuccess: done,
  });
  return (
    <form
      className="u4-form"
      aria-label="Add a case label"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <div className="u4-grid">
        <Field label={`${code} label`} htmlFor="al-label">
          <Input id="al-label" className="mono" value={label} onChange={(e) => setLabel(e.target.value)} placeholder={`${code}-D017`} maxLength={40} />
        </Field>
        <Field label="Evidence label" htmlFor="al-ev">
          <Input id="al-ev" className="mono" value={evidence} onChange={(e) => setEvidence(e.target.value)} placeholder="Evidence label" maxLength={30} />
        </Field>
        <Field label="Series" htmlFor="al-ns">
          <Input id="al-ns" className="mono" value={namespace} onChange={(e) => setNamespace(e.target.value)} placeholder="D" maxLength={40} />
        </Field>
        <Field label="Issued by" htmlFor="al-issuer">
          <Input id="al-issuer" value={issuer} onChange={(e) => setIssuer(e.target.value)} placeholder="Plaintiff's list" maxLength={120} />
        </Field>
        <Field label="Notes" htmlFor="al-notes" wide>
          <Input id="al-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      {add.isError && <Alert type="error" showIcon title={(add.error as Error).message} />}
      <div>
        <Button htmlType="submit" loading={add.isPending} disabled={!label.trim() || !evidence.trim()}>
          Add case label
        </Button>
      </div>
    </form>
  );
}

/** Right (Add tab): record a court exhibit number for a document. */
export function ExhibitForm({ code }: { code: string }) {
  const [designation, setDesignation] = useState("");
  const [evidence, setEvidence] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const [hearing, setHearing] = useState("");
  const [status, setStatus] = useState<ExhibitStatus>("proposed");
  const [date, setDate] = useState("");
  const done = useDone(code, "binder-exhibits", "Exhibit added.", () => {
    setDesignation("");
    setEvidence("");
    setVersion(null);
  });
  const add = useMutation({
    mutationFn: () =>
      api<ExhibitRow>(`proceedings/${code}/exhibits`, {
        method: "POST",
        body: JSON.stringify({
          designation: designation.trim(),
          evidence_label: evidence.trim(),
          version,
          hearing,
          status,
          date: date || null,
        }),
      }),
    onSuccess: done,
  });
  return (
    <form
      className="u4-form"
      aria-label="Add a court exhibit"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <div className="u4-grid">
        <Field label="Exhibit" htmlFor="ex-des">
          <Input id="ex-des" value={designation} onChange={(e) => setDesignation(e.target.value)} placeholder="Exhibit designation" maxLength={40} />
        </Field>
        <Field label="Evidence label" htmlFor="ex-ev">
          <Input id="ex-ev" className="mono" value={evidence} onChange={(e) => setEvidence(e.target.value)} placeholder="Evidence label" maxLength={30} />
        </Field>
        <Field label="Version" htmlFor="ex-ver">
          <InputNumber id="ex-ver" className="num" min={1} value={version} onChange={setVersion} placeholder="all" />
        </Field>
        <Field label="Status" htmlFor="ex-status">
          <Select
            id="ex-status"
            value={status}
            onChange={setStatus}
            options={(Object.keys(EXHIBIT_STATUS_LABEL) as ExhibitStatus[]).map((s) => ({ value: s, label: EXHIBIT_STATUS_LABEL[s] }))}
          />
        </Field>
        <Field label="Hearing" htmlFor="ex-hearing">
          <Input id="ex-hearing" value={hearing} onChange={(e) => setHearing(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Date" htmlFor="ex-date">
          <Input id="ex-date" type="date" className="num" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
      </div>
      {add.isError && <Alert type="error" showIcon title={(add.error as Error).message} />}
      <div>
        <Button htmlType="submit" loading={add.isPending} disabled={!designation.trim() || !evidence.trim()}>
          Add exhibit
        </Button>
      </div>
    </form>
  );
}
