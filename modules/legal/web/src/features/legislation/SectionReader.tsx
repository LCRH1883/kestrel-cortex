import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { ArrowLeftOutlined, ExportOutlined, LeftOutlined, PushpinOutlined, RightOutlined, SyncOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { openInNewTab } from "../authorities/authorityMenus";
import { jurisdictionInfo, refreshInstrument, sourceLabel, type InstrumentDetail, type InstrumentProvenance, type LegislationStatus, type SectionDetail, type TocEntry } from "./api";
import { sectionCount } from "./lawParts";
import type { SectionRef } from "./legislationMenus";
import { failureOutcome, OutcomeLine, useInvalidateLegislation, useResearchSwitch, type ImportOutcome } from "./provincialImport";
import { SectionText } from "./SectionText";
import { LicenceCredit } from "./StatusPanel";

/** Centre: the instrument's table of contents beside the open section's text. */
export function SectionReader({
  code, prov, instId, q, status, section, sectionState, instrument, instrumentPending,
  onOpen, onBack, onPin, hrefFor, bindSection, sectionMenu, pageItems,
}: {
  code: string;
  prov: InstrumentProvenance;
  instId?: number;
  hrefFor: (id: number) => string;
  q: string;
  status?: LegislationStatus;
  section?: SectionDetail;
  sectionState?: { isPending: boolean; isError: boolean; error: Error | null };
  instrument?: InstrumentDetail;
  instrumentPending: boolean;
  onOpen: (id: number, replace?: boolean) => void;
  onBack: () => void;
  onPin: () => void;
  bindSection: (ref: SectionRef) => object;
  /** The section's right-click entries, reused by the header's ⋯ menu. */
  sectionMenu: (ref: SectionRef) => ContextMenuItem[];
  /** The page's own ⋯ entries, after the section's. */
  pageItems: ContextMenuItem[];
}) {
  const title = section?.instrument.short_title ?? instrument?.short_title ?? "Legislation";
  const citation = section?.instrument.citation ?? instrument?.citation ?? "";
  const officialUrl = section?.instrument.official_url ?? instrument?.official_url;
  const textRef = useRef<HTMLDivElement>(null);
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);
  const invalidate = useInvalidateLegislation();
  const research = useResearchSwitch();
  const refresh = useMutation({
    mutationFn: () => refreshInstrument(instId!),
    onMutate: () => setOutcome(null),
    onSuccess: (i) => {
      setOutcome({ kind: "ok", instrument: i, refreshed: true });
      invalidate();
    },
    onError: (e) => setOutcome(failureOutcome(e)),
  });
  const canRefresh = !!instId && !!prov.source && prov.source !== "user_file" && prov.source !== "justice_xml";

  // A new section starts at its top.
  useLayoutEffect(() => {
    textRef.current?.scrollTo({ top: 0 });
  }, [section?.id]);
  // What a refresh said belongs to the law it was for.
  useEffect(() => setOutcome(null), [instId]);

  const lawItems: ContextMenuItem[] = [
    ...(officialUrl ? [{ key: "official", label: "Open the official version", icon: <ExportOutlined />, onSelect: () => openInNewTab(officialUrl) }] : []),
    ...(canRefresh ? [{ key: "refresh", label: "Refresh from source", icon: <SyncOutlined />, disabled: refresh.isPending, onSelect: () => refresh.mutate() }] : []),
  ];
  // Open is where you are and Pin is the main button; Previous and Next sit under the section's text.
  const sectionItems = section
    ? sectionMenu({ id: section.id, label: section.label, title, citation }).filter((i) => !("key" in i) || (i.key !== "open" && i.key !== "pin"))
    : [];
  const groups = [lawItems, sectionItems, pageItems].filter((g) => g.length);
  const items = groups.flatMap((g, i) => (i ? [{ type: "divider" as const }, ...g] : g));
  const at = (id: number | null) => (id ? instrument?.toc.find((t) => t.id === id)?.label : undefined);

  return (
    <>
      <PageHeader
        title={title}
        name={title}
        sub={<>
          <span className="mono">{citation}</span>
          {instrument && <>{citation && " · "}{sectionCount(instrument.toc.length)}</>}
        </>}
        actions={<>
          {q && <Button icon={<ArrowLeftOutlined />} onClick={onBack} title={`Back to the results for “${q}”`}>Results</Button>}
          {section && <Button type="primary" icon={<PushpinOutlined />} onClick={onPin}>Pin section {section.label}</Button>}
          <MoreMenu label={section ? `More actions for s. ${section.label}` : `More actions for ${title}`} items={items} />
        </>}
      />
      <div className="lg-reader">
        <nav className="lg-toc" aria-label="Table of contents">
          {instrumentPending ? (
            <div className="au-pad"><Skeleton active paragraph={{ rows: 8 }} /></div>
          ) : instrument ? (
            <Toc toc={instrument.toc} current={section?.id} hrefFor={hrefFor}
              bindRow={(t) => bindSection({ id: t.id, label: t.label, title, citation })} />
          ) : null}
        </nav>
        <div className="lg-body" ref={textRef}>
          {refresh.isPending && <p className="lg-outcome" role="status">Refreshing from {sourceLabel(prov.source!)}…</p>}
          {outcome && <OutcomeLine code={code} outcome={outcome} onTurnOn={research.turnOn} />}
          {status?.incomplete && prov.source === "justice_xml" && prov.source_sha &&
            prov.source_sha !== status.commit_sha && !section?.missing_from_source && (
              <div className="lg-outcome" role="note">
                <StatusChip tone="warn">Earlier download</StatusChip>
                <span>This law was kept from an earlier download. Check the official version.</span>
              </div>
            )}
          {prov.structured === false && (
            <div className="lg-outcome" role="note">
              <StatusChip tone="warn">Sections split automatically</StatusChip>
              <span>Check against the official text.</span>
            </div>
          )}
          {sectionState?.isPending ? (
            <div className="au-pad"><Skeleton active /></div>
          ) : sectionState?.isError ? (
            <div className="au-pad"><Alert type="error" title="Could not load this section" description={sectionState.error?.message} /></div>
          ) : section ? (
            <article className="lg-section" aria-labelledby="lg-section-head">
              {section.path && <div className="lg-path">{section.path}</div>}
              <h2 id="lg-section-head" className="lg-heading">
                <span className="num">{section.label}</span>
                {section.heading && <span>{section.heading}</span>}
                {section.repealed && <StatusChip>Repealed</StatusChip>}
                <RecordLinks code={code} source={`section:${section.id}`} />
              </h2>
              {section.missing_from_source && (
                <Alert type="warning" title="Earlier copy" showIcon
                  description="The latest import omitted this section. It was kept for a pin or note. Check the official source for its current status." />
              )}
              <SectionText text={section.text} />
              <div className="lg-stepper">
                <Button type="text" icon={<LeftOutlined />} aria-label="Previous section" disabled={!section.prev_id}
                  onClick={() => section.prev_id && onOpen(section.prev_id)}>
                  {at(section.prev_id) ? `Section ${at(section.prev_id)}` : "Previous section"}
                </Button>
                <Button type="text" icon={<RightOutlined />} iconPlacement="end" aria-label="Next section" disabled={!section.next_id}
                  onClick={() => section.next_id && onOpen(section.next_id)}>
                  {at(section.next_id) ? `Section ${at(section.next_id)}` : "Next section"}
                </Button>
              </div>
            </article>
          ) : instrument ? (
            <div className="lg-section">
              <h2 className="lg-heading">{instrument.long_title || instrument.short_title}</h2>
              <p className="muted">
                {[
                  instrument.in_force_start && `Consolidated to ${formatDate(instrument.in_force_start)}`,
                  !instrument.in_force_start && instrument.currency_date && `Current to ${formatDate(instrument.currency_date)}`,
                  instrument.last_amended && `last amended ${formatDate(instrument.last_amended)}`,
                ].filter(Boolean).join(" · ")}
              </p>
              <p className="muted">Choose a section in the contents.</p>
            </div>
          ) : null}
          <SourceFoot
            p={section?.missing_from_source ? { ...prov, currency_date: null, fetched_at: null, source_sha: undefined } : prov}
            officialUrl={officialUrl}
            status={status}
          />
        </div>
      </div>
    </>
  );
}

/** One line at the foot of the text: how current it is and that it is not official; the source and licence open below it. */
function SourceFoot({ p, officialUrl, status }: { p: InstrumentProvenance; officialUrl?: string; status?: LegislationStatus }) {
  const j = jurisdictionInfo(p.jurisdiction);
  const provincial = j.value !== "ca";
  return (
    <footer className="lg-footer">
      <details className="lg-more">
        <summary>
          {p.currency_date && <>Current to {formatDate(p.currency_date)}. </>}
          <span title="This copy is for reference; rely on the official version in court.">Not an official version.</span>{" "}
          <span className="lg-more-link">Source and licence</span>
        </summary>
        <p>
          {provincial
            ? p.licence_note || `Reproduced from the ${j.name} King's Printer text. This is not an official version.`
            : <LicenceCredit status={status} />}
        </p>
        <p>
          {j.name}{p.source && <> · {sourceLabel(p.source)}</>}{p.fetched_at && <> · fetched {formatDate(p.fetched_at)}</>}
          {!provincial && p.source_sha && (
            <> · version <span className="mono">{p.source_sha.slice(0, 10)}</span></>
          )}
          {officialUrl && <> · <a href={officialUrl} target="_blank" rel="noopener noreferrer">Official version <ExportOutlined aria-hidden /></a></>}
        </p>
      </details>
    </footer>
  );
}

/** Table of contents: part/division headings as they change, then each section as a link. */
function Toc({
  toc,
  current,
  hrefFor,
  bindRow,
}: {
  toc: TocEntry[];
  current?: number;
  hrefFor: (id: number) => string;
  /** Context-menu handlers for one section of the contents. */
  bindRow: (t: TocEntry) => object;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('[aria-current="true"]')?.scrollIntoView({ block: "center" });
  }, [current, toc]);
  // Headings are "PART 1 — … › Access › Right of Access". Only the levels that change are shown, each once,
  // indented by depth, instead of repeating the whole path above every group.
  let last: string[] = [];
  return (
    <div ref={ref}>
      {toc.map((t) => {
        const segs = t.path ? t.path.split(" › ") : last;
        let same = 0;
        while (same < segs.length && same < last.length && segs[same] === last[same]) same++;
        const heads = t.path ? segs.slice(same).map((text, i) => ({ text, depth: same + i })) : [];
        if (t.path) last = segs;
        return (
          <div key={t.id}>
            {heads.map((h) => (
              <div key={h.depth} className={`lg-toc-path${h.depth > 0 ? ` lg-toc-path--${Math.min(h.depth, 3)}` : ""}`}>{h.text}</div>
            ))}
            <div {...bindRow(t)}>
              <RefLink
                to={hrefFor(t.id)}
                className={`lg-toc-row${t.id === current ? " lg-toc-current" : ""}${t.repealed ? " lg-toc-repealed" : ""}`}
                title={t.heading ? `s. ${t.label} ${t.heading}` : `s. ${t.label}`}
              >
                <span className="lg-toc-inner" aria-current={t.id === current ? "true" : undefined}>
                  <span className="mono lg-toc-label">{t.label}</span>
                  <span className="lg-toc-heading">
                    {t.missing_from_source && <>Earlier copy{t.heading ? " · " : ""}</>}
                    {t.heading || (t.repealed ? "Repealed" : "")}
                  </span>
                </span>
              </RefLink>
            </div>
          </div>
        );
      })}
    </div>
  );
}
