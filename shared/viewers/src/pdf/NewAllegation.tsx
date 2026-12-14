import { useQuery } from "@tanstack/react-query";
import { Input, Select } from "antd";
import { ApiError, api, type ClaimRow, type Proceeding, type ProceedingParty } from "@caseorg/api-client/api";

/** What the user filled in for a new allegation. `partyId` null means "add the party named below". */
export interface NewAllegationValue {
  title: string;
  partyId: number | null;
  newPartyName: string;
  newPartyRole: string;
  /** Whose side the new party is on: ours, opposing or neutral. Asked, never assumed. */
  newPartySide: string | null;
  /** The party isn't known yet; it is chosen later on the claim. */
  later?: boolean;
}

const ROLES = [
  { value: "plaintiff", label: "Plaintiff" },
  { value: "defendant", label: "Defendant" },
  { value: "plaintiff_cc", label: "Plaintiff by counterclaim" },
  { value: "defendant_cc", label: "Defendant by counterclaim" },
  { value: "third_party", label: "Third party" },
  { value: "petitioner", label: "Petitioner" },
  { value: "respondent", label: "Respondent" },
];

const SIDES = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing side" },
  { value: "neutral", label: "Neutral" },
];

export function emptyAllegation(title = "", partyId: number | null = null): NewAllegationValue {
  return { title, partyId, newPartyName: "", newPartyRole: "plaintiff", newPartySide: null };
}

/** A short allegation title from pleaded wording: first sentence, at most ~120 characters. */
export function titleFromText(text: string): string {
  const flat = text.replace(/\s+/g, " ").trim();
  // Stop at the first full stop or semicolon, not a colon: "the parties agreed that:" introduces the point.
  const sentence = flat.match(/^(.{20,}?[.;])(?:\s|$)/)?.[1] ?? flat;
  return sentence.length > 120 ? `${sentence.slice(0, 117).trimEnd()}…` : sentence;
}

export function useCaseParties(code: string, enabled = true): ProceedingParty[] | undefined {
  const q = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings"), enabled });
  return q.data?.find((p) => p.code === code)?.parties;
}

export function allegationReady(v: NewAllegationValue, needTitle = true): boolean {
  return (!needTitle || !!v.title.trim()) && (!!v.later || v.partyId != null || (!!v.newPartyName.trim() && !!v.newPartySide));
}

/** Resolve the advancing party, adding it to the case first when the user named a new one. */
export async function ensureParty(code: string, v: NewAllegationValue): Promise<number> {
  if (v.partyId != null) return v.partyId;
  try {
    const updated = await api<Proceeding & { added_id: number }>(`proceedings/${code}/parties`, {
      method: "POST",
      body: JSON.stringify({ name: v.newPartyName.trim(), kind: "person", role: v.newPartyRole, side: v.newPartySide }),
    });
    return updated.added_id;
  } catch (err) {
    // A close name is never reused or duplicated silently; the Case page's Parties section asks which it is.
    if (err instanceof ApiError && err.status === 409 && Array.isArray(err.data?.candidates)) {
      const names = (err.data.candidates as { name: string }[]).map((c) => c.name).join(", ");
      throw new ApiError(
        409,
        `Already recorded with a similar name: ${names}. Add the party on the Case page (Parties), then choose it here.`,
        err.data,
      );
    }
    throw err;
  }
}

/** The party for a new allegation: chosen, newly added, or none yet (when `later`). */
export async function partyForAllegation(code: string, v: NewAllegationValue): Promise<number | null> {
  return v.later ? null : ensureParty(code, v);
}

/** Create one allegation (next A-number). The party may be left for later. */
export function createAllegation(code: string, title: string, partyId: number | null) {
  return api<ClaimRow>(`proceedings/${code}/claims`, {
    method: "POST",
    body: JSON.stringify({ title: title.trim(), advanced_by_id: partyId }),
  });
}

/** Title and advancing party for a new allegation; offers to add the party when the case has none. */
export function NewAllegationFields({
  code,
  value,
  onChange,
  showTitle = true,
  size,
  allowLater = false,
}: {
  code: string;
  value: NewAllegationValue;
  onChange: (v: NewAllegationValue) => void;
  showTitle?: boolean;
  size?: "small" | "middle";
  /** Offer "Party not known yet" (the claim's parties are chosen later). */
  allowLater?: boolean;
}) {
  const parties = useCaseParties(code) ?? [];
  const later = allowLater && !!value.later;
  const adding = !later && value.partyId == null;
  const set = (patch: Partial<NewAllegationValue>) => onChange({ ...value, ...patch });
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {showTitle && (
        <Input.TextArea
          size={size}
          aria-label="Allegation title"
          autoSize={{ minRows: 1, maxRows: 3 }}
          value={value.title}
          onChange={(e) => set({ title: e.target.value })}
          placeholder="What is alleged, in a short sentence"
        />
      )}
      <Select
        size={size}
        aria-label="Advanced by"
        value={later ? "__later" : adding ? "__new" : value.partyId}
        onChange={(v) =>
          set(v === "__later" ? { later: true, partyId: null } : { later: false, partyId: v === "__new" ? null : (v as number) })
        }
        options={[
          ...(allowLater ? [{ value: "__later", label: "Party not known yet" }] : []),
          ...parties.map((p) => ({ value: p.id, label: `Advanced by ${p.name} (${p.role_label})` })),
          { value: "__new", label: parties.length ? "Another party…" : "Add the party advancing it…" },
        ]}
      />
      {adding && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 150px 130px", gap: 8 }}>
          <Input
            size={size}
            aria-label="Party name"
            value={value.newPartyName}
            onChange={(e) => set({ newPartyName: e.target.value })}
            placeholder="Party name as pleaded"
          />
          <Select
            size={size}
            aria-label="Party role"
            value={value.newPartyRole}
            onChange={(r) => set({ newPartyRole: r })}
            options={ROLES}
          />
          <Select
            size={size}
            aria-label="Whose side"
            placeholder="Whose side?"
            value={value.newPartySide ?? undefined}
            onChange={(sd) => set({ newPartySide: sd })}
            options={SIDES}
          />
        </div>
      )}
    </div>
  );
}
