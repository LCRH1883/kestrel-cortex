import { EyeOutlined, StopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Popconfirm, Radio, Space } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { Prop, PropertyList, PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { productionApi, productionKeys } from "./api";
import { StatusText } from "./StatusText";
import type { EditionDetail, EntryRow, Format, Preflight, Problem } from "./types";
import { deliveryLine, entryStatus, markAsEvidencePath, problemFixes, problemsFor, sentWords, type FixKey } from "./words";

/** Change a document of a draft edition, or fix a problem the check found; the edition reloads afterwards. */
function useEntryFixes(code: string, edition: EditionDetail, onRemoved?: () => void) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const navigate = useNavigate();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: productionKeys.edition(code, edition.id) });
    void qc.invalidateQueries({ queryKey: productionKeys.preflight(code, edition.id) });
    void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
  };
  const fail = (err: Error) => message.error(err.message);
  const setFormat = useMutation({
    mutationFn: ({ id, format }: { id: number; format: Format }) => productionApi.setFormat(code, edition.id, id, format),
    onSuccess: refresh, onError: fail,
  });
  const makePdf = useMutation({
    mutationFn: (id: number) => productionApi.makePdf(code, edition.id, id),
    onSuccess: (res) => { message.info(res.detail); refresh(); }, onError: fail,
  });
  const remove = useMutation({
    mutationFn: (id: number) => productionApi.removeEntry(code, edition.id, id),
    onSuccess: () => { refresh(); onRemoved?.(); }, onError: fail,
  });
  const fix = (key: FixKey, entry: EntryRow) => {
    if (key === "make_pdf") makePdf.mutate(entry.id);
    else if (key === "use_original") setFormat.mutate({ id: entry.id, format: "native" });
    else navigate(markAsEvidencePath(code, entry.label));
  };
  const fixing = (key: FixKey, id: number) =>
    (key === "make_pdf" && makePdf.isPending && makePdf.variables === id)
    || (key === "use_original" && setFormat.isPending && setFormat.variables?.id === id);
  return { refresh, fail, setFormat, remove, fix, fixing };
}

type Fixes = ReturnType<typeof useEntryFixes>;

function ProblemItem({ code, problem, kind, entry, fixes, onOpen }: {
  code: string;
  problem: Problem;
  kind: "blocker" | "warning";
  /** The document it is about; none when it is about the whole edition. */
  entry?: EntryRow;
  /** Offered while the edition is a draft. */
  fixes?: Fixes;
  /** Show the document (in the list of every problem). */
  onOpen?: (id: number) => void;
}) {
  const offered = fixes && entry ? problemFixes(problem) : [];
  return (
    <li className="prd-problem">
      {kind === "blocker" ? <StopOutlined className="prd-stop" aria-hidden /> : <EyeOutlined className="cell2-warn" aria-hidden />}
      <div>
        <span className="sr-only">{kind === "blocker" ? "Must be fixed: " : "Check: "}</span>
        {onOpen && entry && (
          <div>
            <RefLink to={evidenceUrl(code, entry.label)}><span className="mono">{entry.label}</span></RefLink>{" "}
            <strong>{entry.title}</strong>
          </div>
        )}
        <p>{problem.message}</p>
        {entry && fixes && (offered.length > 0 || onOpen) && (
          <Space wrap size={4}>
            {offered.map((f) => (
              <Button key={f.key} size="small" onClick={() => fixes.fix(f.key, entry)} loading={fixes.fixing(f.key, entry.id)}>{f.label}</Button>
            ))}
            {onOpen && <Button size="small" type="text" onClick={() => onOpen(entry.id)}>Show document</Button>}
          </Space>
        )}
      </div>
    </li>
  );
}

/** The Problems tab: everything the check found in this edition, with the fixes. */
export function ProblemList({ code, edition, preflight, onOpen }: {
  code: string; edition: EditionDetail; preflight?: Preflight; onOpen: (entryId: number) => void;
}) {
  const fixes = useEntryFixes(code, edition);
  if (edition.frozen) return <p className="court-note">This edition is frozen. It was checked when it was frozen and never changes.</p>;
  if (!edition.entries.length) return <p className="court-note">Add documents, then problems that stop you giving them out appear here.</p>;
  if (!preflight) return <p className="court-note">Not checked yet. Choose Check in the ⋯ menu to look for problems.</p>;
  const group = (title: string, kind: "blocker" | "warning", problems: Problem[]) => problems.length > 0 && (
    <PanelSection title={title} count={problems.length}>
      <ul className="prd-problems">
        {problems.map((p, i) => (
          <ProblemItem key={`${p.code}-${p.entry_id}-${i}`} code={code} problem={p} kind={kind} fixes={fixes} onOpen={onOpen}
            entry={edition.entries.find((e) => e.id === p.entry_id)} />
        ))}
      </ul>
    </PanelSection>
  );
  return (
    <div className="court-panel">
      {preflight.blockers.length + preflight.warnings.length === 0 && (
        <p className="court-note">No problems found. Freezing gives the documents their numbers; a frozen edition never changes.</p>
      )}
      {group("Must be fixed", "blocker", preflight.blockers)}
      {group("Check by eye", "warning", preflight.warnings)}
    </div>
  );
}

/** The Document tab: the chosen document's number, format, Bates identifiers and problems. */
export function EntryPanel({ code, edition, preflight, entryId, onRemoved }: {
  code: string;
  edition: EditionDetail;
  preflight?: Preflight;
  entryId: number | null;
  onRemoved: () => void;
}) {
  const fixes = useEntryFixes(code, edition, onRemoved);
  const entry = edition.entries.find((e) => e.id === entryId);
  if (!entry) return <p className="court-note">Choose a document in the list to see its format and problems.</p>;
  const status = entryStatus(entry, edition, preflight);
  const { blockers, warnings } = problemsFor(preflight, entry.id);
  return (
    <div className="court-panel">
      <ItemHead
        label={<RefLink to={evidenceUrl(code, entry.label)}><span className="mono">{entry.label}</span></RefLink>}
        meta={`version ${entry.version}${entry.page_count ? ` · ${entry.page_count} ${entry.page_count === 1 ? "page" : "pages"}` : ""}`}
        title={entry.title}
        status={<StatusText state={status.state} text={status.text} />}
      />
      <PanelSection title="Details">
        <PropertyList>
          <Prop label="Number">
            {entry.production_number ? <span className="mono">{entry.production_number}</span> : <span className="muted">Given when the edition is frozen</span>}
          </Prop>
          <Prop label="Format">
            {edition.frozen ? (entry.format === "pdf" ? "PDF" : "Original file") : (
              <Radio.Group size="small" value={entry.format} aria-label={`Format of ${entry.label}`}
                onChange={(e) => fixes.setFormat.mutate({ id: entry.id, format: e.target.value })}
                options={[{ value: "pdf", label: "PDF" }, { value: "native", label: "Original file" }]} />
            )}
          </Prop>
        </PropertyList>
      </PanelSection>
      <PanelSection title="Problems" count={blockers.length + warnings.length}>
        {edition.frozen ? (
          <p>This edition is frozen. It was checked when it was frozen and never changes.</p>
        ) : !preflight ? (
          <p>Not checked yet. Choose Check in the ⋯ menu to look for problems.</p>
        ) : blockers.length + warnings.length === 0 ? (
          <p>No problems found. This document can be produced.</p>
        ) : (
          <ul className="prd-problems">
            {blockers.map((p, i) => <ProblemItem key={`b${i}`} code={code} problem={p} kind="blocker" entry={entry} fixes={fixes} />)}
            {warnings.map((p, i) => <ProblemItem key={`w${i}`} code={code} problem={p} kind="warning" entry={entry} fixes={fixes} />)}
          </ul>
        )}
      </PanelSection>
      {entry.available && (
        <BatesPages key={entry.id} entry={entry} frozen={edition.frozen} onSaved={fixes.refresh} onError={fixes.fail}
          save={(pages) => productionApi.setBatesPages(code, edition.id, entry.id, pages)} />
      )}
      {!edition.frozen && (
        <div className="prd-pad">
          <Popconfirm title={`Take ${entry.label} out of this edition?`} okText="Take out" cancelText="Keep"
            onConfirm={() => fixes.remove.mutate(entry.id)}>
            <Button size="small" danger loading={fixes.remove.isPending}>Take out of this edition…</Button>
          </Popconfirm>
        </div>
      )}
    </div>
  );
}

function BatesPages({ entry, frozen, save, onSaved, onError }: {
  entry: EditionDetail["entries"][number];
  frozen: boolean;
  save: (pages: NonNullable<EditionDetail["entries"][number]["bates_pages"]>) => Promise<unknown>;
  onSaved: () => void;
  onError: (error: Error) => void;
}) {
  const saved = (entry.bates_pages ?? []).map(({ page, identifier }) => `${page} ${identifier}`).join("\n");
  const [input, setInput] = useState<string | undefined>();
  const update = useMutation({
    mutationFn: () => {
      const rows = (input ?? saved).split("\n").map((row) => row.trim()).filter(Boolean);
      const pages = rows.map((row) => {
        const match = /^([1-9][0-9]*)\s+(\S+)$/.exec(row);
        if (!match) throw new Error("Enter one page number and its Bates identifier per line.");
        return { page: Number(match[1]), identifier: match[2] };
      });
      return save(pages);
    },
    onSuccess: onSaved,
    onError,
  });
  return (
    <PanelSection title="Bates identifiers">
      {frozen ? (saved ? <pre>{saved}</pre> : <p className="muted">None recorded</p>) : (
        <div className="prd-bates">
          <label htmlFor="production-bates-pages">Enter one page number and its Bates identifier per line.</label>
          <Input.TextArea id="production-bates-pages" rows={3} value={input ?? saved}
            onChange={(event) => setInput(event.target.value)} />
          <Button onClick={() => update.mutate()} loading={update.isPending} disabled={input === undefined || input === saved}>
            Save Bates identifiers
          </Button>
        </div>
      )}
    </PanelSection>
  );
}

/** The Edition tab: its state, when it was sent, and what it withdraws. */
export function EditionSummary({ edition, preflight }: { edition: EditionDetail; preflight?: Preflight }) {
  const general = preflight?.blockers.filter((p) => p.entry_id === null) ?? [];
  return (
    <div className="court-panel">
      <PanelSection title={`Edition ${edition.number}`}>
        <PropertyList>
          <Prop label="State">{edition.frozen ? `Frozen${edition.frozen_at ? ` on ${formatDate(edition.frozen_at)}` : ""}${edition.frozen_by ? ` by ${edition.frozen_by}` : ""}. It never changes.` : "Draft: you can still add, remove and change documents."}</Prop>
          <Prop label="Documents">{edition.entries.length}</Prop>
          {!edition.frozen && (
            <Prop label="Check">
              {!preflight ? "Not checked yet."
                : preflight.can_freeze ? (preflight.warnings.length ? `Ready to freeze; ${preflight.warnings.length} to check by eye.` : "Ready to freeze.")
                : `${preflight.blockers.length} ${preflight.blockers.length === 1 ? "problem" : "problems"} to fix before freezing.`}
            </Prop>
          )}
          {edition.frozen && <Prop label="Sent">{sentWords(edition)}.</Prop>}
        </PropertyList>
        {general.map((p) => <p key={p.code}><StopOutlined className="prd-stop" aria-hidden /> {p.message}</p>)}
      </PanelSection>
      {edition.frozen && (
        <PanelSection title="Sent" count={edition.deliveries.length}>
          {edition.deliveries.length === 0 ? (
            <p className="muted">Not recorded as sent. When you send it, use ⋯ › Record that I sent this.</p>
          ) : (
            <ul className="court-lines" aria-label={`When edition ${edition.number} was sent`}>
              {edition.deliveries.map((d) => (
                <li key={d.id}>
                  <p>{deliveryLine(d)}</p>
                  {d.note && <p className="muted">{d.note}</p>}
                  <p className="muted">Recorded by {d.recorded_by} on {formatDate(d.recorded_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </PanelSection>
      )}
      {edition.withdrawn.length > 0 && (
        <PanelSection title="Withdrawn in this edition" count={edition.withdrawn.length}>
          <ul className="court-lines">
            {edition.withdrawn.map((w) => (
              <li key={w.production_number}>{w.production_number} ({w.evidence_label}, version {w.version}) was produced in edition {w.since_edition} and is withdrawn here.</li>
            ))}
          </ul>
        </PanelSection>
      )}
    </div>
  );
}
