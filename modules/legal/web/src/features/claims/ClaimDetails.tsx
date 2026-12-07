import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "antd";
import type { ParagraphRef } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { briefQuery } from "./ClaimWorksheet";
import { Dot } from "./ui";

const STATUS: Record<string, { label: string; dot: string }> = {
  open: { label: "Open (disputed)", dot: "warn" },
  agreed: { label: "Admitted", dot: "admits" },
  withdrawn: { label: "Withdrawn", dot: "context" },
  decided: { label: "Decided", dot: "alleges" },
};

/** Right panel "Details": the allegation's properties, pleading versions, paragraph sources and counts. */
export function ClaimDetails({ code, localId }: { code: string; localId?: string }) {
  const brief = useQuery({ ...briefQuery(code, localId ?? ""), enabled: !!localId });
  if (!localId) return <div className="cl-empty">Choose an allegation.</div>;
  if (brief.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (brief.isError) return <div className="cl-empty">Could not load {localId}.</div>;
  const b = brief.data;

  // Each pleading version once, in the order the paragraphs list them.
  const versions = new Map<number, ParagraphRef>();
  for (const p of [...b.pleaded, ...b.positions.flatMap((x) => (x.paragraph ? [x.paragraph] : []))]) {
    if (!versions.has(p.version_id)) versions.set(p.version_id, p);
  }
  const by = b.advanced_by.short_name || b.advanced_by.name;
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
  type RegVersion = { title: string; doc_type: string; filed_on: string | null; is_current: boolean };
  const registerVersions = new Map<number, RegVersion>();
  for (const p of b.register_pleaded ?? []) {
    if (registerVersions.has(p.version_id)) continue;
    registerVersions.set(p.version_id, {
      title: p.family_title,
      doc_type: p.doc_type,
      filed_on: p.filed_on,
      is_current: p.is_current,
    });
  }
  const dir = (d: string) => b.evidence_uses.filter((u) => u.direction === d).length;
  const side = (s: string) => b.arguments.filter((a) => a.side === s).length;
  const status = STATUS[b.status] ?? { label: b.status, dot: "context" };

  return (
    <div>
      <PanelSection title="Allegation">
        <PropertyList>
          <Prop label="ID">
            <span className="mono">
              {b.proceeding} · {b.local_id}
            </span>
          </Prop>
          <Prop label="Title">{b.title}</Prop>
          <Prop label="Advanced by">
            {b.advanced_by.name} <span className="muted">({b.advanced_by.role_label})</span>
          </Prop>
          <Prop label="Status">
            <span className="cl-stance" style={{ fontSize: 13, color: "inherit" }}>
              <Dot kind={status.dot} />
              {status.label}
            </span>
          </Prop>
        </PropertyList>
      </PanelSection>

      <PanelSection title="Pleading versions" count={versions.size + registerVersions.size}>
        <div className="cl-vlist">
          {[...registerVersions.entries()].map(([id, v]) => (
            <div key={`r${id}`} className="cl-vrow">
              <span>
                {v.title}
                {v.doc_type !== v.title && <span className="muted"> · {v.doc_type}</span>}
              </span>
              <span className="mono muted">{v.filed_on ?? "no date"}</span>
              <span className="cl-meta" style={{ width: 70, textAlign: "right" }}>
                {v.is_current ? "current" : "superseded"}
              </span>
            </div>
          ))}
          {[...versions.values()].map((p) => (
            <div key={p.version_id} className="cl-vrow">
              <span>
                {p.version_title}
                {p.doc_type !== p.version_title && <span className="muted"> · {p.doc_type}</span>}
              </span>
              <span className="mono muted">{p.filed_on ?? "not filed"}</span>
              <span className="cl-meta" style={{ width: 70, textAlign: "right" }}>
                {p.is_current ? "current" : "superseded"}
              </span>
            </div>
          ))}
        </div>
      </PanelSection>

      <PanelSection title="Paragraph sources" count={sources.length}>
        <div className="cl-vlist">
          {sources.map((r) => (
            <div key={r.key} className="cl-vrow" title={r.text}>
              <span>
                {r.title}
                {r.part && <span className="muted"> · {r.part}</span>}
              </span>
              <span className="mono">¶ {r.label}</span>
              <span className="cl-meta" style={{ width: 70, textAlign: "right" }}>
                {r.who}
              </span>
            </div>
          ))}
        </div>
      </PanelSection>

      <PanelSection title="Counts">
        <PropertyList>
          <Prop label="Evidence">
            <span className="num">
              {dir("supports")} supports · {dir("contradicts")} contradicts · {dir("context")} context
            </span>
          </Prop>
          <Prop label="Arguments">
            <span className="num">
              {side("ours")} ours · {side("opposing")} opposing
              {side("neutral") > 0 && ` · ${side("neutral")} neutral`}
            </span>
          </Prop>
          <Prop label="Events">
            <span className="num">{b.events.length}</span>
          </Prop>
          <Prop label="Authorities">
            <span className="num">{b.authorities.length}</span>
          </Prop>
          <Prop label="Gaps">
            <span className="num">{b.gaps.length}</span>
          </Prop>
        </PropertyList>
      </PanelSection>
    </div>
  );
}
