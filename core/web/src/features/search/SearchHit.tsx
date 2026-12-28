import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { claimUrl, correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Highlighted } from "./Highlighted";
import type { SearchResult } from "./searchApi";
import { SOURCE_STATE_HINT, isQuote, kindLabel, placeText, splitLabel } from "./searchWords";

/** One result: its label (a link), its title over the words found, and where or what it is. */
export function SearchHit({ code, r, index, active, onSelect, onFocus, onOpen, menu }: {
  code: string;
  r: SearchResult;
  index: number;
  active: boolean;
  onSelect: () => void;
  onFocus: () => void;
  onOpen: () => void;
  /** Right-click / Shift+F10 handlers from useContextMenuAt. */
  menu: ReturnType<ReturnType<typeof useContextMenuAt>["bind"]>;
}) {
  return (
    <div className="srch-hit" aria-current={active ? "true" : undefined} onContextMenu={menu.onContextMenu}>
      <span className="srch-ref"><ResultRef code={code} r={r} /></span>
      <button
        type="button"
        className="srch-hit-main"
        data-hit={index}
        aria-current={active ? "true" : undefined}
        tabIndex={active ? 0 : -1}
        onClick={onSelect}
        onDoubleClick={onOpen}
        onFocus={onFocus}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            onOpen();
          } else menu.onKeyDown(e);
        }}
      >
        <span className="srch-hit-title">{resultTitle(r)}</span>
        {r.excerpt && (
          <span className={isQuote(r) ? "srch-snippet quote-like" : "srch-snippet"}>
            <Highlighted text={r.excerpt} ranges={r.highlights} />
          </span>
        )}
        {r.filter_note && <span className="srch-note">{r.filter_note}</span>}
      </button>
      <span className="srch-where"><Where code={code} r={r} /></span>
    </div>
  );
}

/** The result's title without its label. */
export function resultTitle(r: SearchResult): string {
  if (r.kind === "pleading_paragraph") return r.doc_type || r.title || "Paragraph";
  if (r.kind === "binder_location" && r.interpretation) return `Matched as ${r.interpretation}`;
  return (r.label ? r.title : splitLabel(r.title ?? "")[1]) || kindLabel(r.kind);
}

/** The result's own label as a link to it; its record for evidence, the claim for a claim. */
export function ResultRef({ code, r }: { code: string; r: SearchResult }) {
  if (r.kind === "claim" && r.local_id) return <RefLink to={claimUrl(code, r.local_id)} title="Open the claim">{r.local_id}</RefLink>;
  if (!r.label) {
    const [label] = splitLabel(r.title ?? "");
    return label ? <RefLink to={r.url} title="Open">{label}</RefLink> : null;
  }
  const record = r.kind === "evidence_passage" || r.kind === "evidence_item";
  return (
    <RefLink to={!record ? r.url : r.area === "correspondence" ? correspondenceUrl(code, r.label) : evidenceUrl(code, r.label)}
      title={record ? "Open the details" : "Open"}>{r.label}</RefLink>
  );
}

/** The grey words at the end of a row: the page, else what kind of thing it is, with anything that needs saying. */
function Where({ code, r }: { code: string; r: SearchResult }): ReactNode {
  switch (r.kind) {
    case "evidence_passage":
    case "evidence_item":
    case "binder_location":
      return [placeText(r) ?? kindLabel(r.kind), r.origin_label].filter(Boolean).join(" · ");
    case "claim":
      return r.pleaded_at || kindLabel(r.kind);
    case "pleading_paragraph":
      return (
        <>
          {r.is_current === false && "Superseded"}
          {r.is_current === false && r.claim_local_id && " · "}
          {r.claim_local_id && (
            <>claim <RefLink to={claimUrl(code, r.claim_local_id)} title="Open the claim">{r.claim_local_id}</RefLink></>
          )}
        </>
      );
    case "draft":
      return (
        <span title={r.source_state ? SOURCE_STATE_HINT[r.source_state] : undefined}>
          {r.source_state === "source-linked, edited" ? (
            <><span className="dot warn" /> Quote edited</>
          ) : (
            `${r.format === "docx" ? "Word draft" : "Draft"} · private`
          )}
        </span>
      );
    default:
      return kindLabel(r.kind);
  }
}
