import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Select, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ArrowLeftOutlined } from "@caseorg/ui/icons";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { getPleadingHistory } from "./api";
import { DateFilter } from "./HistoricalRegister";
import { countLine, pleadingHistoryUrl, stepLines, versionLine } from "./historyText";
import type { HistoryParagraph, HistoryPlace, HistoryWhere, PleadingHistory } from "./historyTypes";
import "./courtLists.css";
import "./pleadingHistory.css";

/** What a pleading said in an earlier version or on a date, beside what became of each paragraph. Read-only. */
export function PleadingHistoryPage({ code, familyId, where }: { code: string; familyId: number; where: HistoryWhere }) {
  const navigate = useNavigate();
  const [onlyChanges, setOnlyChanges] = useState(false);
  const history = useQuery({
    queryKey: ["register-detail", code, familyId, "history", where],
    queryFn: () => getPleadingHistory(code, familyId, where),
    placeholderData: keepPreviousData, // the date box must not lose focus while a date is typed
  });
  const data = history.data;
  const go = (at: HistoryWhere) => navigate(pleadingHistoryUrl(code, familyId, at));
  const at = data?.versions.findIndex((v) => v.version_id === data.shown?.version_id) ?? -1;
  const step = (by: number) => data?.versions[at + by];

  return (
    <Workspace id="pleading-history">
      <PageHeader title="Pleading history"
        lead={<Button type="text" icon={<ArrowLeftOutlined aria-hidden />} title="Back to the document"
          onClick={() => navigate(documentsUrl(code, familyId))}>Documents</Button>}
        sub={data && `${data.family.display_label} · ${data.family.branch_label}`} />
      <div className="court-page">
        {/* Stays in view, so a link to a paragraph far down still shows that a newer version exists. */}
        {data && (
          <div className="reg-hist-top">
            <div className="reg-hist-controls" role="group" aria-label="Version shown and date">
              <Button size="small" disabled={at < 1} onClick={() => go({ version: step(-1)?.version_id })}>Earlier</Button>
              <Select size="small" className="reg-hist-pick" aria-label="Version shown" placeholder="Choose a version"
                value={data.shown?.version_id} onChange={(version) => go({ version })}
                options={data.versions.map((v) => ({ value: v.version_id, label: versionLine(v) }))} />
              <Button size="small" disabled={at < 0 || at === data.versions.length - 1}
                onClick={() => go({ version: step(1)?.version_id })}>Later</Button>
              <DateFilter date={where.on ?? ""} onDate={(on) => go({ on })} />
              {data.compared_with && (
                <Checkbox checked={onlyChanges} onChange={(event) => setOnlyChanges(event.target.checked)}>
                  Only what changed
                </Checkbox>
              )}
            </div>
            {data.headline && (
              <Alert showIcon type={data.shown && ["in_force", "added"].includes(data.shown.standing) ? "success" : "warning"} title={data.headline}
                action={data.ended?.replaced_by ? (
                  <Button size="small" onClick={() => navigate(pleadingHistoryUrl(code, data.ended!.replaced_by!.id))}>
                    Open the new document
                  </Button>
                ) : data.operative && data.shown?.standing !== "in_force" && (
                  <Button size="small" onClick={() => go({ version: data.operative!.version_id })}>
                    Open v{data.operative.version_number}
                  </Button>
                )} />
            )}
          </div>
        )}
        <div className="court-list reg-hist">
          {history.isPending ? <Skeleton active /> : history.isError ? (
            <Alert type="error" showIcon title="Could not open the history" description={history.error.message} />
          ) : data && (
            <>
              {data.notes.length > 0 && <ul className="reg-hist-notes">{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
              {data.read_with.length > 0 && <p>Read together with {data.read_with.map((v) => (
                <RefLink key={v.version_id} className="reg-historical-ref"
                  to={pleadingHistoryUrl(code, familyId, { version: v.version_id })}>
                  v{v.version_number} · {v.title}{v.date && ` (${formatDate(v.date)})`}
                </RefLink>
              ))}</p>}
              {data.replaces.length > 0 && <p>This document replaced {data.replaces.map((d) => (
                <RefLink key={d.id} className="reg-historical-ref" to={pleadingHistoryUrl(code, d.id)}>
                  {d.label}{d.date && ` (${formatDate(d.date)})`}
                </RefLink>
              ))}</p>}
              {data.paragraphs.length > 0 && <Paragraphs code={code} data={data} onlyChanges={onlyChanges} />}
            </>
          )}
        </div>
      </div>
    </Workspace>
  );
}

function Paragraphs({ code, data, onlyChanges }: { code: string; data: PleadingHistory; onlyChanges: boolean }) {
  const newer = data.compared_with;
  const linked = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    linked.current?.scrollIntoView({ block: "center" });
  }, [data.paragraph_id]);
  const rows = onlyChanges && newer
    ? data.paragraphs.filter((p) => p.state !== "unchanged" || p.id === data.paragraph_id)
    : data.paragraphs;
  return (
    <>
      {newer && (
        <p className="muted">
          Since then: {countLine(data.counts)}.
          {data.unchecked && " Some steps are worked out from the wording because nobody has confirmed a comparison of those versions."}
        </p>
      )}
      <table className="reg-hist-table">
        <thead>
          <tr>
            <th scope="col">v{data.shown!.version_number} said</th>
            {newer && <th scope="col">What happened</th>}
            {newer && <th scope="col">v{newer.version_number}, {data.ended ? "the last version" : "in force now"}</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => {
            const target = p.id === data.paragraph_id;
            return (
              <tr key={p.id} ref={target ? linked : undefined} className={target ? "reg-hist-linked" : undefined}
                aria-current={target || undefined}>
                <td><Then code={code} data={data} paragraph={p} target={target} /></td>
                {newer && <td><Happened paragraph={p} /></td>}
                {newer && <td>{p.state === "unchanged" ? <span className="muted">The same</span> : <Places rows={p.now} />}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted">Every paragraph is unchanged.</p>}
      {data.added_since.length > 0 && (
        <section aria-label="Added since">
          <h3 className="reg-hist-head">Added since ({data.added_since.length})</h3>
          <ul className="reg-hist-added">
            {data.added_since.map((p) => (
              <li key={p.id}>
                <strong>{[p.part, p.locator].filter(Boolean).join(" ")}</strong> {p.text}
                <div className="muted">
                  First in v{p.first_version_number}{p.first_date && ` (${formatDate(p.first_date)})`}
                  {stepLines(p.steps).map((line) => <div key={line}>{line}</div>)}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function Then({ code, data, paragraph: p, target }: {
  code: string; data: PleadingHistory; paragraph: HistoryParagraph; target: boolean;
}) {
  // A copy without its own paragraphs shows another version's wording, so its pages may not match.
  const source = data.shown!.text_version_id === data.shown!.version_id ? data.shown!.evidence : null;
  const where = [p.part, p.kind === "heading" ? "" : p.locator].filter(Boolean).join(" ");
  const earlier = stepLines(p.earlier);
  return (
    <>
      {target && <div className="reg-hist-mark">Linked paragraph</div>}
      <div className="cl-meta">
        {source ? (
          <RefLink to={readerUrl(code, source.label, source.version, p.page, { anchor: p.anchor_id })}
            title="Open this version's file at this paragraph">{where || "Heading"}</RefLink>
        ) : <strong>{where || "Heading"}</strong>}
      </div>
      <div>{p.text}</div>
      {p.claims.length > 0 && (
        <div className="muted">Allegations: {p.claims.map((claim) => (
          <RefLink key={claim.id} className="reg-historical-ref" to={claimUrl(code, claim.local_id)} title={claim.title}>
            {claim.local_id}
          </RefLink>
        ))}</div>
      )}
      {earlier.length > 0 && (
        <details><summary>Before this version</summary>{earlier.map((line) => <div key={line}>{line}</div>)}</details>
      )}
    </>
  );
}

function Happened({ paragraph: p }: { paragraph: HistoryParagraph }) {
  return (
    <>
      <strong>{p.state_label}</strong>
      {stepLines(p.steps).map((line) => <div key={line} className="muted">{line}</div>)}
    </>
  );
}

function Places({ rows }: { rows: HistoryPlace[] }) {
  if (rows.length === 0) return <span className="muted">Not in this version</span>;
  return rows.map((p) => (
    <div key={p.id} className="reg-hist-now">
      <strong>{[p.part, p.locator].filter(Boolean).join(" ")}</strong>
      <div>{p.text}</div>
    </div>
  ));
}
