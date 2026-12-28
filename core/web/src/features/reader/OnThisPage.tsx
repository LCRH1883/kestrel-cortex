import { useMemo } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { targetHref, targetTitle, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { MediaKeys } from "@caseorg/viewers/source/MediaPlayer";
import { DirectionDot } from "../evidence/StatusDot";
import "../evidence/itemPanel.css";
import { pageOf, passageLine } from "./ReaderLists";

/** With no passage open: what the open page is already linked to (the whole source when it has no pages). */
export function OnThisPage({ code, uses, page, media, readOnly, onOpen, menu }: {
  code: string;
  uses: EvidenceUse[];
  page?: number;
  /** A recording: a moment is marked instead of text. */
  media?: boolean;
  readOnly: boolean;
  onOpen: (use: EvidenceUse) => void;
  menu: (group: EvidenceUse[], open?: () => void) => ContextMenuItem[];
}) {
  const here = useMemo(() => uses.filter((u) => page == null || (u.page_start != null
    && u.page_start <= page && page <= (u.page_end ?? u.page_start))), [uses, page]);
  return (
    <>
      <PanelSection title={page == null ? "Linked passages" : "On this page"} count={here.length}>
        {here.length === 0 ? (
          <span className="muted">
            {page == null || !uses.length ? "No passages linked in this version." : "Nothing on this page is linked."}
          </span>
        ) : (
          <div className="ev-uses rd-uses">
            {here.map((u) => (
              <ContextMenu key={u.id} className="ev-use" label={`Actions for passage linked to ${u.target}`} items={() => menu([u], () => onOpen(u))}>
                <div className="ev-use-line">
                  <span className={`ev-direction ev-direction--${u.direction}`}><DirectionDot direction={u.direction} />{u.direction_label}</span>
                  <RefLink className="id" to={targetHref(code, u)} title={`Open ${u.target}`}>{u.target}</RefLink>
                  <span className="ev-use-title">{targetTitle(u)}</span>
                </div>
                <button type="button" className="ev-use-quote" aria-label={`Open passage linked to ${u.target}`} onClick={() => onOpen(u)}>
                  {passageLine(u) || "Open the passage"}
                  <span className="ev-use-page">
                    {[pageOf(u), u.author && `linked by ${u.author}`, formatDate(u.created_at)].filter(Boolean).join(" · ")}
                  </span>
                </button>
              </ContextMenu>
            ))}
          </div>
        )}
      </PanelSection>
      {media ? (
        <>
          {!readOnly && (
            <PanelSection title="Mark a moment">
              <p className="note">Choose Start and End while it plays, or click the time of a line and Shift-click another.</p>
            </PanelSection>
          )}
          <PanelSection title="Keys"><MediaKeys /></PanelSection>
        </>
      ) : !readOnly && (
        <PanelSection title="Selected text">
          <p className="note">Select text in the document, then choose <b>Link to claim</b> or <b>New event</b>.</p>
        </PanelSection>
      )}
    </>
  );
}
