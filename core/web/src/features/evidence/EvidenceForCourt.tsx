import { StarOutlined } from "@caseorg/ui/icons";
import { useState } from "react";
import type { EvidenceDetail } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useEvidenceCoding } from "./EvidenceCoding";
import { IMPORTANCE } from "./evidenceFlags";
import { FlagChips } from "./FlagBadges";
import { SetImportanceDialog } from "./SetImportanceDialog";
import { useEvidenceFlagBatch } from "./useEvidenceFlags";

/** The item's tags, as a row of its details; a click opens them in Review. */
export function TagsRow({ code, label, openReview }: { code: string; label: string; openReview?: () => void }) {
  const tags = useEvidenceCoding(code).data?.items[label]?.tags ?? [];
  const shown = tags.length ? <span className="ev-tags">{tags.map((t) => <span key={t} className="ev-tag-chip">{t}</span>)}</span> : null;
  return (
    <Prop label="Tags">
      {openReview ? (
        <button type="button" className={`edit-prop${tags.length ? "" : " is-empty"}`} title="Change tags in Review" onClick={openReview}>
          <span className="sr-only">Tags: </span>{shown ?? "Add a tag"}
        </button>
      ) : shown}
    </Prop>
  );
}

/** The item's importance in this case, changed in a dialog. */
export function ImportanceRow({ code, label }: { code: string; label: string }) {
  const flags = useEvidenceFlagBatch(code, { kind: "file", label });
  const flag = flags.data?.find((f) => f.label === label && f.anchor_id === null);
  const [rating, setRating] = useState(false);
  return (
    <Prop label="Importance">
      <button type="button" className={`edit-prop${flag ? "" : " is-empty"}`} title="Change importance" disabled={!flags.isSuccess}
        onClick={() => setRating(true)}>
        <span className="sr-only">Importance: </span>
        {flag ? <span className="ev-rating"><StarOutlined />{IMPORTANCE[flag.importance]}</span>
          : flags.isError ? "Could not be loaded" : "Not set"}
      </button>
      {rating && <SetImportanceDialog code={code} label={label} flag={flag} onClose={() => setRating(false)} />}
    </Prop>
  );
}

/** What decides whether the item may go to court: its privilege decision (made in Review) and its importance. */
export function ForCourt({ code, item, openReview }: { code: string; item: EvidenceDetail; openReview?: () => void }) {
  const privilege = item.flags?.filter((f) => f.code.startsWith("privilege"));
  const decided = privilege?.length ? <FlagChips flags={privilege} /> : "Not marked privileged";
  return (
    <PanelSection title="For court">
      <PropertyList>
        <Prop label="Privilege">
          {openReview ? <button type="button" className="edit-prop" title="Change privilege in Review" onClick={openReview}>
            <span className="sr-only">Privilege: </span>{decided}
          </button> : decided}
        </Prop>
        <ImportanceRow code={code} label={item.label} />
      </PropertyList>
    </PanelSection>
  );
}
