import type { EvidenceRelationship } from "@caseorg/api-client/api";

// Read in order: the open file, the relationship, then the other file.
export const relationships: Record<EvidenceRelationship, string> = {
  related: "is related to",
  supports: "supports",
  supported_by: "is supported by",
  contradicts: "contradicts",
  attachment: "is an attachment of",
  has_attachment: "has attachment",
  duplicate: "is a duplicate of",
};

export function Relationship({ source, target, value, onChange, disabled }: {
  source: string; target: string; value?: EvidenceRelationship; disabled: boolean;
  onChange: (value: EvidenceRelationship) => void;
}) {
  return (
    <select className="ev-relationship" aria-label={`Relationship from ${source} to ${target}`}
      value={value ?? "related"} disabled={disabled}
      onChange={(event) => onChange(event.target.value as EvidenceRelationship)}>
      {Object.entries(relationships).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
    </select>
  );
}
