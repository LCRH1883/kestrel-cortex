import { FilePdfOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useState } from "react";
import { CompareCopy } from "./decision/CompareCopy";
import { pinpointHeading, pinpointNumbers, RoleChip } from "./caseLawParts";
import type { AuthorityDetail } from "./types";

type Pin = AuthorityDetail["pinpoints"][number];

/** The open decision, read like a page: each saved passage with your words, the court's words, then where you use it. */
export function AuthorityReading({ code, a, currentPin, pinMissing, onCite }: {
  code: string;
  a: AuthorityDetail;
  /** The pinpoint being cited or linked to. */
  currentPin?: number;
  /** A link asked for a pinpoint this authority no longer has. */
  pinMissing: boolean;
  onCite: (p: Pin) => void;
}) {
  return (
    <article className="au-read">
      <header>
        <h2 className="au-read-title"><i>{a.style_of_cause}</i></h2>
        <p className="au-read-sub">
          {[a.neutral_citation, a.reporter_citation].filter(Boolean).map((c) => <span key={c} className="mono">{c}</span>)}
          {a.court && <span>{a.court}</span>}
          <span>{a.pinpoints.length} {a.pinpoints.length === 1 ? "pinpoint" : "pinpoints"} <RecordLinks code={code} source={`authority:${a.id}`} /></span>
        </p>
      </header>
      {a.pinpoints.length === 0 && <p className="muted">No pinpoints yet. Add one with “Add pinpoint”.</p>}
      {pinMissing && <p className="muted">The linked pinpoint is no longer on this authority.</p>}
      {a.pinpoints.map((p) => <Passage key={p.id} code={code} p={p} current={p.id === currentPin} onCite={() => onCite(p)} />)}
    </article>
  );
}

function Passage({ code, p, current, onCite }: { code: string; p: Pin; current: boolean; onCite: () => void }) {
  const [comparing, setComparing] = useState(false);
  return (
    <section id={`au-pin-${p.id}`} className="au-pin" aria-current={current ? "true" : undefined} aria-label={p.label}>
      <div className="au-pin-head">
        <h3 title={p.label}>{pinpointHeading(p)}</h3>
        {p.verified_on
          ? <StatusChip tone="ok" title="Checked against the text">Checked {formatDate(p.verified_on)}</StatusChip>
          : <span className="au-pin-fact">Not checked against the text</span>}
        {p.treatment_checked_on && <span className="au-pin-fact">Treatment checked {formatDate(p.treatment_checked_on)}</span>}
        <Button className="au-pin-cite" size="small" onClick={onCite}>Cite in {code}…</Button>
      </div>
      <div className="au-own-words">
        <div className="au-own-words-label">What it stands for, in your words</div>
        {p.proposition}
      </div>
      {p.quote && (
        <div className="au-quote-row">
          <button type="button" className="au-para" title={`Cite this ${p.kind === "page" ? "page" : "paragraph"}`}
            aria-label={`Cite ${p.label} in ${code}`} onClick={onCite}>{pinpointNumbers(p)}</button>
          <blockquote className="au-quote">{p.quote}</blockquote>
        </div>
      )}
      {(p.source || p.source_hidden) && (
        <div className="au-pin-source">
          {p.source && (
            <RefLink to={readerUrl(code, p.source.label, p.source.version, p.source.page_start, { anchor: p.source.anchor_id })}
              title={p.source.page_start ? `Open ${p.source.label} at page ${p.source.page_start}` : `Open ${p.source.label} at this passage`}>
              <FilePdfOutlined aria-hidden /> <span className="id">{p.source.label}</span>{p.source.page_start ? ` p. ${p.source.page_start}` : ""}
            </RefLink>
          )}
          {p.copy_state === "older_copy" && <span className="au-pin-fact">Version {p.source?.version}; the newest copy is version {p.copy_version}</span>}
          {p.copy_ask && <Button type="link" size="small" className="au-inline-btn" onClick={() => setComparing(true)}>Compare the copies</Button>}
          {p.copy_state === "number_differs" && <span className="au-pin-fact"><WarningOutlined aria-hidden /> The copy has another number at this passage. Check it.</span>}
          {p.source_hidden && <span className="muted">Passage not available in {code}</span>}
        </div>
      )}
      {p.copy_state === "by_hand" && <div className="au-pin-source"><span className="au-pin-fact">Entered by hand, not linked to a passage</span></div>}
      {comparing && <CompareCopy code={code} pin={p} onClose={() => setComparing(false)} />}
      <h4 className="au-used-head">Where used in {code} <span className="view-tab-count">{p.uses.length}</span></h4>
      {p.uses.length === 0 ? <p className="au-used-none">Not used yet.</p> : (
        <ul className="au-used">
          {p.uses.map((u) => {
            const what = u.argument ? u.argument.title : `The allegation itself${u.claim_title ? `: ${u.claim_title}` : ""}`;
            const to = u.claim ? `${claimUrl(code, u.claim)}?tab=${u.argument ? "arguments" : "authorities"}` : "";
            return (
              <li key={u.id}>
                <span><RoleChip role={u.role}>{u.role_label}</RoleChip></span>
                <span>{u.claim && <RefLink className="id" to={to} title={`Open ${u.claim}`}>{u.claim}</RefLink>}</span>
                <span className="au-used-what" title={what}>{to ? <RefLink to={to}>{what}</RefLink> : what}</span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
