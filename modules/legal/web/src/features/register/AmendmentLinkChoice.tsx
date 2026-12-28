import { Alert, Button, Checkbox, Radio } from "antd";
import {
  linkChoices,
  needsLook,
  withAll,
  withTick,
  type EditableMapping,
  type LinkChoice,
  type LinkKind,
} from "./amendmentRows";
import { REMOVED_CHOICES } from "./amendmentSummary";

const HEADINGS: Record<LinkKind, string> = { claims: "Allegations", facts: "Facts", responses: "Responses" };

/** Ticks for allegations, facts and responses, grouped. Also used by the Relink window. */
export function LinkTicks({
  choices,
  picked,
  onTick,
}: {
  choices: Record<LinkKind, LinkChoice[]>;
  picked: Record<LinkKind, number[]>;
  onTick: (kind: LinkKind, id: number, on: boolean) => void;
}) {
  return (
    <>
      {(["claims", "facts", "responses"] as const)
        .filter((kind) => choices[kind].length > 0)
        .map((kind) => (
          <div key={kind} role="group" aria-label={HEADINGS[kind]}>
            <span className="muted" style={{ fontSize: 12 }}>
              {HEADINGS[kind]}
            </span>
            {choices[kind].map((c) => (
              <div key={c.id}>
                <Checkbox checked={picked[kind].includes(c.id)} onChange={(e) => onTick(kind, c.id, e.target.checked)}>
                  <span title={c.hint}>{c.name}</span>
                </Checkbox>
              </div>
            ))}
          </div>
        ))}
    </>
  );
}

/** Similar wording still in the new version: shown before a removed paragraph's claims are ended. */
export function StillThere({ row, onChange }: { row: EditableMapping; onChange: (next: EditableMapping) => void }) {
  if (row.kind !== "removed" || !row.similar.length) return null;
  return (
    <Alert
      type="warning"
      showIcon
      title="Similar wording is still in the new version"
      description={
        <>
          {row.similar.map((p) => (
            <div key={p.id} title={p.text}>
              <strong>{p.label}</strong> {p.text.length > 120 ? `${p.text.slice(0, 120).trimEnd()}…` : p.text}
            </div>
          ))}
          {(needsLook(row) || row.similar_checked) && (
            <Checkbox
              checked={row.similar_checked}
              onChange={(e) => onChange({ ...row, similar_checked: e.target.checked })}
            >
              I checked: the claim is no longer pleaded
            </Checkbox>
          )}
        </>
      }
    />
  );
}

/** The choices for one row of the comparison: what follows the paragraph into the new version. */
export function AmendmentLinkChoice({
  row,
  left,
  clash,
  onChange,
}: {
  row: EditableMapping;
  /** Links of the earlier paragraph that no row moves. */
  left: string[];
  clash: boolean;
  onChange: (next: EditableMapping) => void;
}) {
  if (row.kind === "added") return null;

  if (row.kind === "removed") {
    return (
      <Radio.Group
        aria-label="What happens to the removed paragraph's claims"
        className="reg-chg-radios"
        value={row.removed_disposition ?? "review"}
        onChange={(e) => onChange({ ...row, removed_disposition: e.target.value, similar_checked: false })}
      >
        {REMOVED_CHOICES.map((c) => (
          <Radio key={c.value} value={c.value}>
            {c.label}
            {c.value === "strike_orphaned_claims" && row.struck_in_pdf && <span className="muted"> (suggested)</span>}
            {c.hint && <span className="muted"> · {c.hint}</span>}
          </Radio>
        ))}
      </Radio.Group>
    );
  }

  if (!row.picked) {
    const c = linkChoices(row.old_paragraph);
    if (!c.claims.length && !c.facts.length && !c.responses.length) return null;
    return (
      <Checkbox checked={row.carry_links} onChange={(e) => onChange(withAll(row, e.target.checked))}>
        Carry its claims and answers over to the new version
      </Checkbox>
    );
  }

  return (
    <>
      {row.merged_from && row.merged_from.length > 1 && (
        <span className="muted">Joined from {row.merged_from.join(" and ")}</span>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <span className="muted">Move to this paragraph:</span>
        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => onChange(withAll(row, true))}>
          All
        </Button>
        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => onChange(withAll(row, false))}>
          None
        </Button>
      </div>
      <LinkTicks
        choices={linkChoices(row.old_paragraph)}
        picked={row.picked}
        onTick={(kind, id, on) => onChange(withTick(row, kind, id, on))}
      />
      {clash && (
        <Alert
          type="warning"
          showIcon
          title="A party answered these paragraphs differently, so no answer of theirs is copied. Record their answer to the joined paragraph."
        />
      )}
      {left.length > 0 && <span className="muted">Not moved: {left.join(", ")}</span>}
    </>
  );
}
