import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { MentionJobSource } from "./mentionsModel";
import { SourceState } from "./StatementSources";

const many = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** The documents of one name and date scan: how much of each was read and what was found. */
export function MentionSources({ code, sources }: { code: string; sources: MentionJobSource[] }) {
  return <>{sources.map((s) => <PanelSection key={s.id} title={`${s.label} · v${s.version}`}
    extra={<RefLink to={readerUrl(code, s.label, s.version)}>Open source</RefLink>}>
    <PropertyList>
      <Prop label="Reading"><SourceState state={s.state} /></Prop>
      <Prop label="Read">{many(s.processed, s.kind === "pdf" ? "page" : "block")}</Prop>
      {s.review && <Prop label="Found">
        {many(s.review.names ?? 0, "name")} · {many(s.review.dates ?? 0, "date")}
        {(s.review.unread ?? 0) > 0 && ` · ${s.review.unread} not read`}
      </Prop>}
      {(s.names_changed || s.stale || s.reason) && <Prop label="Note">
        {s.names_changed && <div>Case names changed since scan</div>}
        {s.stale && <div>Newer reading available</div>}
        {s.reason && <div>{s.reason}</div>}
      </Prop>}
      {!!s.flags.length && <Prop label="Marks">{s.flags.map((f) => <StatusChip key={f.label}>{f.label}</StatusChip>)}</Prop>}
    </PropertyList>
  </PanelSection>)}</>;
}
