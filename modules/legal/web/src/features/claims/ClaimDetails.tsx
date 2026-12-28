import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "antd";
import type { ParagraphRef } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, documentsUrl } from "@caseorg/ui/links/urls";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { directionWords } from "./claimWords";
import { briefQuery, claimSide } from "./ClaimWorksheet";
import { ClaimParties } from "./ClaimParties";
import { sideSummary } from "../case/parties/sides";
import { Dot } from "./ui";

const STATUS: Record<string, { label: string; dot: string }> = {
  open: { label: "Open (disputed)", dot: "warn" },
  agreed: { label: "Admitted", dot: "admits" },
  withdrawn: { label: "Withdrawn", dot: "context" },
  struck: { label: "Struck out (taken out by an amendment)", dot: "context" },
  decided: { label: "Decided", dot: "alleges" },
};

/** Right panel "Details": the claim's properties, pleading versions, paragraph sources and counts. */
export function ClaimDetails({ code, localId }: { code: string; localId?: string }) {
  const brief = useQuery({ ...briefQuery(code, localId ?? ""), enabled: !!localId });
  if (!localId) return <div className="cl-empty">Choose an allegation.</div>;
  if (brief.isPending || brief.isFetching) return <Skeleton active className="cl-wait" />;
  if (brief.isError) return <div className="cl-empty">Could not load {localId}.</div>;
  const b = brief.data;

  // Each pleading version once, in the order the paragraphs list them.
  const versions = new Map<number, ParagraphRef>();
  for (const p of [...b.pleaded, ...b.positions.flatMap((x) => (x.paragraph ? [x.paragraph] : []))]) {
    if (!versions.has(p.version_id)) versions.set(p.version_id, p);
  }
  const by = sideSummary(b.sides.advanced_by) || (b.advanced_by ? b.advanced_by.short_name || b.advanced_by.name : "—");
  type Row = { key: string; title: string; part: string; label: string; text: string; who: string };
  const row = (p: ParagraphRef, who: string): Row => ({
    key: `p${p.id}`,
    title: p.version_title,
    part: p.part,
    label: p.label,
    text: p.text,
    who,
  });
  const sources: Row[] = [
    ...b.pleaded.map((p) => row(p, by)),
    ...(b.register_pleaded ?? []).map((p) => ({
      key: `r${p.id}`,
      title: p.family_title,
      part: p.part,
      label: p.label,
      text: p.text,
      who: by,
    })),
    ...b.positions
      .filter((x) => x.paragraph && !b.pleaded.some((p) => p.id === x.paragraph!.id))
      .map((x) => row(x.paragraph!, x.party.short_name || x.party.name)),
  ];
  // Imported pleadings (document register) count as pleading versions too.
  type RegVersion = { family_id: number; title: string; doc_type: string; filed_on: string | null; is_current: boolean; standing: string };
  const registerVersions = new Map<number, RegVersion>();
  for (const p of b.register_pleaded ?? []) {
    if (registerVersions.has(p.version_id)) continue;
    registerVersions.set(p.version_id, {
      family_id: p.family_id,
      title: p.family_title,
      doc_type: p.doc_type,
      filed_on: p.filed_on,
      is_current: p.is_current,
      standing: p.is_current ? "current" : p.standing_label.toLowerCase(),
    });
  }
  const dir = (d: string) => b.evidence_uses.filter((u) => u.direction === d).length;
  const side = (s: string) => b.arguments.filter((a) => a.side === s).length;
  const words = directionWords(claimSide(b));
  const tabLink = (tab: string, n: number, word: string) =>
    n ? <RefLink to={`${claimUrl(code, localId)}?tab=${tab}`}>{n} {word}</RefLink> : "None";
  const status = STATUS[b.status] ?? { label: b.status, dot: "context" };

  return (
    <div className="cl-details">
      <PanelSection title="Claim">
        <PropertyList labelWidth={84}>
          <Prop label="ID"><span className="id">{b.proceeding} · {b.local_id}</span></Prop>
          <Prop label="Title">{b.title}</Prop>
          <Prop label="Status"><Dot kind={status.dot} /> {status.label}</Prop>
        </PropertyList>
      </PanelSection>

      <ClaimParties code={code} localId={b.local_id} sides={b.sides} />

      <PanelSection title="Pleading versions" count={versions.size + registerVersions.size}>
        <div className="cl-vlist">
          {[...registerVersions.entries()].map(([id, v]) => (
            <div key={`r${id}`}>
              <RefLink to={documentsUrl(code, v.family_id)} title="Open in court documents">{v.title}</RefLink>
              <div className="cl-meta">
                {[v.doc_type !== v.title && v.doc_type, v.filed_on ? `Filed ${formatDate(v.filed_on)}` : "No date", v.standing]
                  .filter(Boolean).join(" · ")}
              </div>
            </div>
          ))}
          {[...versions.values()].map((p) => (
            <div key={p.version_id}>
              {p.version_title}
              <div className="cl-meta">
                {[p.doc_type !== p.version_title && p.doc_type, p.filed_on ? `Filed ${formatDate(p.filed_on)}` : "Not filed",
                  p.is_current ? "current" : "replaced"].filter(Boolean).join(" · ")}
              </div>
            </div>
          ))}
        </div>
      </PanelSection>

      <PanelSection title="Paragraph sources" count={sources.length}>
        <div className="cl-vlist">
          {sources.map((r) => (
            <div key={r.key} title={r.text}>
              {r.title} ¶{r.label}
              <div className="cl-meta">{[r.part, r.who].filter(Boolean).join(" · ")}</div>
            </div>
          ))}
        </div>
      </PanelSection>

      <PanelSection title="Counts">
        <PropertyList labelWidth={84}>
          <Prop label="Evidence">
            <span className="cl-count-lines">
              <span><Dot kind="supports" /> {dir("supports")} {words.helps}</span>
              <span><Dot kind="contradicts" /> {dir("contradicts")} {words.hurts}</span>
              <span><Dot kind="context" /> {dir("context")} context</span>
            </span>
          </Prop>
          <Prop label="Arguments">
            {side("ours")} ours, {side("opposing")} theirs{side("neutral") > 0 && `, ${side("neutral")} neutral`}
          </Prop>
          <Prop label="Events">{tabLink("chronology", b.events.length, b.events.length === 1 ? "event" : "events")}</Prop>
          <Prop label="Authorities">{tabLink("authorities", b.authorities.length, "cited")}</Prop>
          <Prop label="Gaps">
            {b.gaps.length
              ? <RefLink to={`/c/${code}/analysis/gaps?claim=${encodeURIComponent(localId)}`}>{b.gaps.length} open</RefLink>
              : "None"}
          </Prop>
        </PropertyList>
      </PanelSection>
    </div>
  );
}
