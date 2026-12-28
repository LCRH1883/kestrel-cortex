import type { LegalBrief } from "./legalApi";
import { ClaimSection } from "./ClaimSection";
import { StanceChip } from "./ui";

/** What each party says about the claim, side by side: their answer in a word, their words, and where they say it. */
export function ClaimPositions({ positions, target }: { positions: LegalBrief["positions"]; target: number | null }) {
  const removed = !!target && !positions.some((p) => p.id === target);
  if (!positions.length && !removed) return null;
  return (
    <ClaimSection title="What each side says">
      <div className="cl-says">
        {positions.map((p) => (
          <div key={p.id} data-position-id={p.id} className={p.id === target ? "cl-target" : undefined}
            aria-current={p.id === target ? "true" : undefined}>
            <div className="cl-say-head" title={`${p.party.name} (${p.party.role_label})`}>
              <b>{p.party.short_name || p.party.name}</b>
              <StanceChip stance={p.stance} />
              <span className="cl-meta">{p.party.role_label}</span>
            </div>
            {p.stance !== "alleges" && (p.summary
              ? <div className="cl-say">{p.summary}</div>
              : <div className="cl-meta">No responding paragraph recorded.</div>)}
            {p.paragraph && <div className="cl-source">{p.paragraph.version_title} ¶{p.paragraph.label}</div>}
          </div>
        ))}
      </div>
      {removed && <p className="cl-meta">The position you opened has since been removed.</p>}
    </ClaimSection>
  );
}
