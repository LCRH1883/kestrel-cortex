import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { CheckOutlined, MinusOutlined } from "@ant-design/icons";
import { Button } from "antd";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useImportDrawer } from "@caseorg/core-web/features/evidence/ImportDrawer";
import type { Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { OurPleading } from "./intake/OurPleading";
import { NextStepRow, useCaseProgress } from "./NextStep";
import { Pleadings } from "./intake/Pleadings";

type Section = "overview" | "parties" | "details" | "notes";

/** Overview: what the case is, the two ways to start work, and which details are still missing. */
export function CaseOverview({ proceeding: p, onSection }: { proceeding: Proceeding; onSection: (s: Section) => void }) {
  const navigate = useNavigate();
  const openImport = useImportDrawer();
  const started = p.claim_count > 0 || p.parties.length > 0;
  const court = [p.court, p.registry].filter(Boolean).join(" · ");
  const progress = useCaseProgress(p);
  const n = (count: number | undefined, one: string, many: string) =>
    count === undefined ? many : `${count} ${count === 1 ? one : many}`;

  return (
    <>
      <h1 className="case-title">{proceedingName(p)} <RecordLinks code={p.code} source={`case:${p.code}`} /></h1>
      <p className="case-sub">
        {p.court_file_number ? `Court file ${p.court_file_number}` : "Not filed · no court file number yet"}
        {court && ` · ${court}`}
        {p.title && p.title !== p.label && ` · ${p.title}`}
      </p>

      <h2 className="case-h">{started ? "Add to the case" : "How do you want to start?"}</h2>
      <div className="case-starts">
        <button type="button" className="case-start" onClick={() => openImport(p.code)}>
          <div className="case-start-title">Add evidence</div>
          <div className="case-start-text">
            Import documents, emails and chats. Sort them into claims, then draft your pleading.
          </div>
        </button>
        <button type="button" className="case-start" onClick={() => navigate(`/c/${p.code}/documents?add=1`)}>
          <div className="case-start-title">Add a pleading</div>
          <div className="case-start-text">
            A notice of civil claim, response or petition you filed or were served with. Then build your response or
            case from it.
          </div>
        </button>
      </div>

      <Pleadings proceeding={p} />
      <OurPleading proceeding={p} />

      <h2 className="case-h">In this case</h2>
      <PropertyList labelWidth={140}>
        <NextStepRow step={progress.next} />
        <Prop label="Claims">
          <Link to={`/c/${p.code}/claims`}>{p.claim_count === 1 ? "1 claim" : `${p.claim_count} claims`}</Link>
        </Prop>
        <Prop label="Parties">
          <Button type="link" size="small" style={{ padding: 0, height: "auto" }} onClick={() => onSection("parties")}>
            {p.parties.length === 1 ? "1 party" : `${p.parties.length} parties`}
          </Button>
        </Prop>
        <Prop label="Pleadings">
          <Link to={`/c/${p.code}/documents`}>{n(progress.pleadings, "pleading", "pleadings")}</Link>
          {!!progress.ours && <span className="case-missing"> · {progress.ours} of ours (below)</span>}
          <span className="case-missing"> · all case documents</span>
        </Prop>
        <Prop label="Evidence">
          <Link to={`/c/${p.code}/evidence`}>{n(progress.evidence, "item", "items")}</Link>
        </Prop>
      </PropertyList>

      <h2 className="case-h">Case details</h2>
      <PropertyList labelWidth={140}>
        <Have label="Court" value={p.court} />
        <Have label="Registry" value={p.registry} />
        <Have label="Court file number" value={p.court_file_number} />
        <Have
          label="Title"
          value={p.title ? `${p.title}${p.title_is_custom ? "" : " (from the parties)"}` : ""}
        />
        <Have label="Parties" value={p.parties.length ? `${p.parties.length} added` : ""} />
      </PropertyList>
      <Button size="small" style={{ marginTop: 8 }} onClick={() => onSection("details")}>
        Edit court details
      </Button>
      <h2 className="case-h">Case notes</h2>
      {p.notes ? (
        <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{p.notes}</p>
      ) : (
        <p className="case-missing" style={{ margin: 0 }}>No notes yet.</p>
      )}
      <Button size="small" style={{ marginTop: 8 }} onClick={() => onSection("notes")}>
        {p.notes ? "Edit notes" : "Add notes"}
      </Button>
    </>
  );
}

/** A detail row that says in words (and an icon) whether the value is there yet. */
function Have({ label, value }: { label: string; value: ReactNode }) {
  return (
    <Prop label={label}>
      {value ? (
        <span>
          <CheckOutlined aria-hidden style={{ marginRight: 6 }} />
          {value}
        </span>
      ) : (
        <span className="case-missing">
          <MinusOutlined aria-hidden style={{ marginRight: 6 }} />
          Not added yet
        </span>
      )}
    </Prop>
  );
}
