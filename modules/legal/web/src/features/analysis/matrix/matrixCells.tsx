import { shownWords } from "@caseorg/viewers/pdf/cite";
import { Tooltip } from "antd";
import { Link, useParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl, binderLocationUrl, documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import type { AuthorityUse } from "../../authorities/types";
import { paperLabel, type PaperPlace, type UseWithPaper } from "../../claims/legalApi";
import { pleadingHistoryUrl } from "../../register/historyText";
import type { Direction, EvidenceGroups, Gap, MatrixPosition, PropositionPosition, RegisterPleading, SourceCounts } from "../api";
import { countLine, rowGaps, says } from "./matrixWords";

/** The parts of a matrix row. Each says "none" as a quiet dash, never as an empty cell. */

export const None = ({ children = "—" }: { children?: string }) => <span className="an-none">{children}</span>;

export function PleadingRef({ code, paragraph }: { code: string; paragraph: RegisterPleading }) {
  const href = paragraph.evidence_label
    ? readerUrl(code, paragraph.evidence_label, paragraph.evidence_version, paragraph.page, { anchor: paragraph.anchor_id })
    : documentsUrl(code, paragraph.family_id);
  return (
    <RefLink to={href} title={[paragraph.version_title, paragraph.part, `¶ ${paragraph.label}`].filter(Boolean).join(" · ")}>
      {paragraph.version_title} ¶ {paragraph.label}
    </RefLink>
  );
}

/** "Northgate denies", with the stance's own mark. */
export function Says({ stance, party }: { stance: MatrixPosition["stance"]; party: string }) {
  return <span className={`status-chip mx-says stance--${stance}`}><span>{party} {says(stance)}</span></span>;
}

const partyName = (p: { name: string; short_name: string }) => p.short_name || p.name;

/** What each side says about the claim itself, and where it is pleaded. */
export function ClaimPositions({ code, pleaded, positions, brief }: {
  code: string; pleaded?: RegisterPleading[]; positions: MatrixPosition[];
  /** In the matrix: the pleaded words are on hover and for screen readers; the details show them. */
  brief?: boolean;
}) {
  return (
    <div className="an-stack">
      {positions.map((pos) => (
        <div key={`${pos.answers ? "register" : "legacy"}:${pos.id}`}>
          <Says stance={pos.stance} party={partyName(pos.party)} />
          {pos.paragraph?.kind === "register" && pos.stance !== "alleges" && (
            <div className="mx-ref"><PleadingRef code={code} paragraph={pos.paragraph} /></div>
          )}
          {pos.amended_since && pos.paragraph?.kind === "register" && (
            <div className="cl-meta mx-ref">
              Answered in an earlier version. In v{pos.amended_since.version_number}: {pos.amended_since.state_label.toLowerCase()}
              {pos.amended_since.labels.length > 0 && ` (¶ ${pos.amended_since.labels.join(", ¶ ")})`}.{" "}
              <RefLink to={pleadingHistoryUrl(code, pos.paragraph.family_id, { paragraph: pos.paragraph.id })}>
                See what changed
              </RefLink>
            </div>
          )}
          {pos.summary && !pleaded?.some((p) => p.text === pos.summary) && <div className={brief ? "sr-only" : "cl-meta mx-ref"}>{pos.summary}</div>}
          {pos.qualification_text && <div className={brief ? "cl-meta mx-ref mx-clamp" : "cl-meta mx-ref"} title={pos.qualification_text}>{pos.qualification_text}</div>}
        </div>
      ))}
      {pleaded?.map((paragraph) => (
        <div key={paragraph.id} className="mx-ref">
          <PleadingRef code={code} paragraph={paragraph} />
          <div className={brief ? "sr-only" : "cl-meta"}>{paragraph.text}</div>
        </div>
      ))}
      {!positions.length && !pleaded?.length && <None>No position recorded</None>}
    </div>
  );
}

export function PropositionPositions({ positions }: { positions: PropositionPosition[] }) {
  if (!positions.length) return <span className="status-chip mx-says stance--not_answered"><span>No position recorded</span></span>;
  return (
    <div className="an-stack">
      {positions.map((pos) => (
        <span key={pos.id} title={pos.paragraph ? `${pos.paragraph.version_title} ¶ ${pos.paragraph.label}` : undefined}>
          <Says stance={pos.stance} party={partyName(pos.party)} />
          {pos.paragraph && <span className="sr-only"> ¶ {pos.paragraph.label}</span>}
        </span>
      ))}
    </div>
  );
}

const COUNT_HELP = "Uses are counted apart from the originals they come from: a copy is not new corroboration. Origins count "
  + "identical bytes and reviewed origin groups once.";

/** One direction's passages: its mark and how many, then each one's label. A click opens the exact passage. */
export function UseList({ groups, counts, dir }: { groups: EvidenceGroups; counts: SourceCounts; dir: Direction }) {
  const src = useSourceParams();
  const uses: UseWithPaper[] = groups[dir];
  if (!uses.length) return <None />;
  const twice = (label: string) => uses.filter((u) => u.label === label).length > 1;
  const line = countLine(counts[dir] as SourceCounts[Direction] & { origins?: number });
  return (
    <>
      <div className={`an-count mx-count use--${dir}`} title={`${line}. ${COUNT_HELP}`}>
        <span className="mx-mark" aria-hidden />
        <span aria-hidden>{uses.length}</span>
        <span className="sr-only">{line}</span>
      </div>
      <ul className="an-uses">
        {uses.map((u) => {
          const open = src.label === u.label && src.anchor === u.anchor_id;
          const at = u.locator_label ?? (u.page_start ? `p. ${u.page_start}` : "");
          return (
            <li key={u.id}>
              <Tooltip
                title={
                  <span>
                    {at && <>{at}<br /></>}“{shownWords(u, 240)}”{u.explanation && <><br />{u.explanation}</>}
                  </span>
                }
              >
                <button
                  type="button"
                  className={`an-use mx-use ref-link${open ? " is-on" : ""}`}
                  aria-pressed={open}
                  onClick={(e) => {
                    e.stopPropagation();
                    src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id });
                  }}
                >
                  <span className="id">{u.label}</span>
                  <span className={twice(u.label) ? "mx-at" : "sr-only"}> {at.replace(/^PDF /, "")}</span>
                </button>
              </Tooltip>
              {u.review_status === "draft" && <span className="cl-meta"> draft</span>}
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** Short warnings under a row's text; the whole sentence is on hover and in the details. */
export function RowGaps({ gaps }: { gaps: Gap[] }) {
  return (
    <>
      {rowGaps(gaps).map((g) => (
        <span key={g.code} className="mx-gap" title={g.message}>
          <span className="dot m-warn" aria-hidden /> {g.word}
        </span>
      ))}
    </>
  );
}

export function Authorities({ code, uses }: { code: string; uses: AuthorityUse[] }) {
  return (
    <ul className="an-uses">
      {uses.map((u) => (
        <li key={u.id} title={`${u.role_label}: ${u.authority.style_of_cause}, ${u.pinpoint.label}. ${u.pinpoint.proposition}`}>
          <RefLink to={authorityUrl(code, u.authority.id)}>
            {/* The first party is how a case is spoken of; the full name is on hover and in the details. */}
            {u.authority.style_of_cause.split(" v. ")[0]}
          </RefLink>
          <span className="sr-only"> {u.role_label} {u.pinpoint.label}</span>
        </li>
      ))}
    </ul>
  );
}

export function Paper({ groups, hasBinders, missing }: { groups: EvidenceGroups; hasBinders: boolean; missing?: boolean }) {
  const { code = "" } = useParams();
  const places = new Map<string, PaperPlace & { source: string }>();
  for (const u of [...groups.supports, ...groups.contradicts, ...groups.context]) {
    for (const p of u.paper ?? []) places.set(`${u.label}|${paperLabel(p)}`, { ...p, source: `${u.label} p. ${p.source_page ?? "?"}` });
  }
  const total = groups.supports.length + groups.contradicts.length + groups.context.length;
  if (!places.size) {
    return !total ? <None /> : <span className="an-none" title={hasBinders ? "No binder placement" : "No binders in this proceeding"}>None</span>;
  }
  // The newest edition stands for a page that is under the same tab in several; the details list every edition.
  const rows = new Map<string, PaperPlace & { source: string }>();
  for (const p of [...places.values()].sort((a, b) => b.edition - a.edition)) {
    if (!rows.has(`${p.source}|${p.tab}`)) rows.set(`${p.source}|${p.tab}`, p);
  }
  return (
    <ul className="an-paper">
      {[...rows.values()].map((p) => (
        <li key={`${p.source}${paperLabel(p)}`}>
          <Link className="ref-link" to={binderLocationUrl(code, p)} onClick={(e) => e.stopPropagation()}
            title={`${p.source} is at ${paperLabel(p)} · ${p.binder}${p.frozen ? " (frozen)" : " (draft edition)"}`}>
            Tab {p.tab}
          </Link>
          {!p.frozen && <span className="cl-meta"> draft</span>}
          <span className="sr-only"> {p.source}, {paperLabel(p)}</span>
        </li>
      ))}
      {missing && <li className="an-none" title="A cited page has no binder placement in this proceeding">Some missing</li>}
    </ul>
  );
}
