import { shownWords } from "@caseorg/viewers/pdf/cite";
import { DirectionDot } from "@caseorg/core-web/features/evidence/StatusDot";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl, claimUrl, propositionUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { Cite, LineLink } from "./api";
import { rangeLabel } from "./transcriptView";

/** What relies on this transcript's lines: passages linked to claims, then events that cite it. */
export function CitesTab({ code, cites, links, failed, onGo }: {
  code: string; cites?: Cite[]; links?: LineLink[]; failed: boolean; onGo: (range: string) => void;
}) {
  return (
    <div className="tr-side">
      {failed && <p className="muted" role="alert">Could not load everything that cites this transcript.</p>}
      <PanelSection title="Linked to claims" count={links?.length}>
        {links?.length === 0 && <p className="muted">No lines are linked to a claim yet. Select lines and choose Link to claim.</p>}
        {links?.map((l) => {
          const to = l.claim ? claimUrl(code, l.claim, { use: l.use_id }) : propositionUrl(code, l.target);
          return (
            <div key={l.use_id} className="tr-item">
              <div className="tr-link">
                <span className="tr-dir"><DirectionDot direction={l.direction} /> {l.direction_label}</span>
                <RefLink className="id" to={to}>{l.target}</RefLink>
                <RefLink to={to}>{l.title}</RefLink>
              </div>
              <button type="button" className="tr-ref id" onClick={() => onGo(l.range)}>{l.range}</button>
              <div className="tr-quote">“{shownWords(l)}”</div>
            </div>
          );
        })}
      </PanelSection>
      <PanelSection title="Cited by events" count={cites?.length}>
        {cites?.length === 0 && <p className="muted">No events cite this transcript yet. Select lines and choose New event.</p>}
        {cites?.map((c) => (
          <div key={`${c.event_id}-${c.anchor_id}`} className="tr-item">
            <button type="button" className="tr-ref id" onClick={() => onGo(rangeLabel(c.from, c.to))}>{rangeLabel(c.from, c.to)}</button>
            <div>{c.description}</div>
            <div className="tr-note">{c.date_label} · <RefLink to={chronologyEventUrl(code, c.event_id)}>Open event</RefLink></div>
          </div>
        ))}
      </PanelSection>
    </div>
  );
}
