import { CloseOutlined } from "@caseorg/ui/icons";
import { Button, Mentions } from "antd";
import { PersonHoverCard } from "@caseorg/ui/people/PersonHoverCard";
import { kindGlyph } from "../../things/thingWords";
import type { CasePerson } from "./api";
import { candidateOption, matchesQuery, mentionKey, type FoundName, type MentionOption } from "./mentions";

const KIND_WORD: Record<string, string> = {
  person: "Person", organization: "Organisation", place: "Place", object: "Object",
  document_not_held: "Document not held", other: "Thing",
};
const kindWord = (o: MentionOption) => KIND_WORD[o.thing_kind ?? o.kind] ?? o.kind;

export const personUrl = (code: string, id: number) => `/c/${code}/people?person=${id}`;
export const personChronologyUrl = (code: string, id: number) => `/c/${code}/chronology?view=person&party=${id}`;

/** The event wording with an `@` picker over everything that can be mentioned (each option has a kind). */
export function MentionWording({ value, onChange, options, onPick, id }: {
  value: string;
  onChange: (v: string) => void;
  options: MentionOption[];
  onPick: (o: MentionOption) => void;
  id?: string;
}) {
  const byName = new Map(options.map((o) => [o.name, o]));
  return (
    <Mentions
      id={id}
      aria-label="Wording"
      autoSize={{ minRows: 3, maxRows: 10 }}
      value={value}
      onChange={onChange}
      prefix="@"
      split=" "
      placement="bottom"
      notFoundContent="Nothing of that name in this case"
      filterOption={(input, option) => {
        const o = byName.get(String(option?.value ?? ""));
        return !!o && matchesQuery(o, input);
      }}
      onSelect={(option) => {
        const o = byName.get(String(option.value ?? ""));
        if (o) onPick(o);
      }}
      options={options.map((o) => ({
        key: mentionKey(o),
        value: o.name,
        label: (
          <span>
            {o.kind === "thing" && <span aria-hidden>{kindGlyph(o.thing_kind ?? "other")} </span>}
            {o.name} <span className="muted">· {kindWord(o)}</span>
          </span>
        ),
      }))}
    />
  );
}

/** Linked people and things as chips; a person's chip shows their hover panel, a thing's is outlined with its shape. */
export function LinkedChips({ code, linked, people, onUnlink }: {
  code: string;
  linked: MentionOption[];
  people: CasePerson[];
  onUnlink: (o: MentionOption) => void;
}) {
  if (!linked.length) return <span className="muted">Type @ in the wording to link a person, place or thing.</span>;
  return (
    <div className="capture-chips">
      {linked.map((o) => {
        const person = people.find((p) => mentionKey(p) === mentionKey(o));
        const chip = (
          <span className={`capture-chip${o.kind === "thing" ? " capture-chip--thing" : ""}`} tabIndex={0}
            title={o.kind === "thing" ? `${kindWord(o)} · mentioned` : undefined}>
            {o.kind === "thing" && <span className="capture-chip-glyph" aria-hidden>{kindGlyph(o.thing_kind ?? "other")}</span>}
            <span className="capture-chip-name">{o.name}</span>
            <Button type="text" size="small" icon={<CloseOutlined />} aria-label={`Unlink ${o.name}`}
              onClick={() => onUnlink(o)} />
          </span>
        );
        return person ? (
          <PersonHoverCard key={mentionKey(o)} person={person} caseCode={code}
            filterHref={personChronologyUrl(code, person.id)} profileHref={personUrl(code, person.id)}>
            {chip}
          </PersonHoverCard>
        ) : <span key={mentionKey(o)}>{chip}</span>;
      })}
    </div>
  );
}

/** "Link Calder Freight?" for each known name, place or thing in the passage that is not linked yet. */
export function LinkSuggestions({ found, options, onLink, onIgnore }: {
  found: FoundName[];
  options: MentionOption[];
  onLink: (o: MentionOption) => void;
  onIgnore: (written: string) => void;
}) {
  if (!found.length) return null;
  return (
    <div className="capture-suggestions">
      {found.map((f) => (
        <div key={f.written} className="capture-note">
          <span>Link “{f.written}”?</span>
          {f.candidates.map((c) => {
            const o = candidateOption(c, options);
            return o ? (
              <Button key={mentionKey(o)} size="small" onClick={() => onLink(o)}>
                {f.candidates.length > 1 ? `Link to ${c.name}` : "Link"}
              </Button>
            ) : null;
          })}
          <Button size="small" type="text" onClick={() => onIgnore(f.written)}>Ignore</Button>
        </div>
      ))}
    </div>
  );
}
