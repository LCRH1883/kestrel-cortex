import { Button, Radio, Space } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { CitationPagePicture } from "./CitationPagePicture";
import { PageReplacement, SectionReplacement } from "./CitationReplacement";
import { formatUsageCounts, movedPageNotice, reviewReason } from "./ocrCitationReviewLogic";
import type { ReviewChoice, ReviewCitation } from "./ocrCitationTypes";

const pages = (start: number | null, end: number | null) =>
  start == null ? "" : ` · page ${start}${end != null && end !== start ? `–${end}` : ""}`;

/** One passage: its old words, where it may be now, the page, and the three choices. */
export function CitationReviewItem({ code, label, version, versionKind, run, pageCount, item, disabled, startOpen, decide, reload }: {
  code: string;
  label: string;
  version: number;
  versionKind: string;
  run: { id: number; generation: number };
  pageCount: number | null;
  item: ReviewCitation;
  disabled: boolean;
  /** Show the page picture straight away. */
  startOpen: boolean;
  decide: (choice: ReviewChoice) => void;
  reload: () => void;
}) {
  const [manual, setManual] = useState(false);
  const [picture, setPicture] = useState(startOpen);
  const [picked, setPicked] = useState<number>();
  const { candidates } = item;
  const chosen = candidates.length === 1 ? candidates[0] : picked == null ? undefined : candidates[picked];
  const area = item.kind === "region";
  const movable = !item.reviewed && Object.keys(item.usage_counts).length > 0;
  const canReplace = movable && item.kind === "text";
  const candidatePages = chosen?.marks.map((m) => m.page) ?? [];
  const currentPage = candidatePages[0] ?? item.page_start;
  const moved = item.old_version === version ? movedPageNotice(item.page_start, item.page_end, candidatePages) : null;
  const mutable = formatUsageCounts(item.usage_counts);
  const immutable = formatUsageCounts(item.immutable_usage_counts);
  const tools = { code, label, version, runId: run.id, disabled, cancel: () => setManual(false),
    reload: () => { setManual(false); reload(); } };
  const decision = item.reviewed ? item.review_decision : null;
  return <section className="reader-citation-review-item">
    <h3><RefLink newTab to={readerUrl(code, label, item.old_version, item.page_start, { anchor: item.anchor_id })}>
      Original citation{pages(item.page_start, item.page_end)}
    </RefLink>{item.old_version !== version ? ` · version ${item.old_version}` : item.old_run ? ` · reading ${item.old_run.generation}` : ""}</h3>
    {item.old_quote && <blockquote>{item.old_quote}</blockquote>}
    {!decision && <p>{reviewReason(item)}</p>}

    <h4>Current reading {run.generation}{currentPage != null && <>
      {" · "}<RefLink newTab to={readerUrl(code, label, version, currentPage)}>
        {candidatePages.length > 1 ? `pages ${candidatePages.join(", ")}` : `page ${currentPage}`}
      </RefLink>
    </>}</h4>
    {moved && <p className="reader-citation-meta">{moved}</p>}
    {candidates.length > 1 ? (
      <Radio.Group className="reader-citation-candidates" aria-label="Which one is the passage?" value={picked}
        disabled={disabled || !!decision} onChange={(e) => setPicked(e.target.value)}
        options={candidates.map((c, i) => ({
          value: i,
          label: `${i + 1}. ${c.marks[0] ? `Page ${c.marks[0].page}, ${ordinalOnPage(candidates, i)}` : "Section"}: “${c.text}”`,
        }))} />
    ) : chosen ? <blockquote>{chosen.text}</blockquote>
      : item.new_page_text_excerpt && <p className="reader-citation-excerpt">{item.new_page_text_excerpt}</p>}

    {item.old_marks.length > 0 && <>
      <Button type="link" size="small" style={{ paddingLeft: 0 }} aria-expanded={picture} onClick={() => setPicture(!picture)}>
        {picture ? "Hide page" : "Show page"}
      </Button>
      {picture && <CitationPagePicture code={code} label={label} image={versionKind === "image"}
        before={{ version: item.old_version, marks: item.old_marks, anchor: item.anchor_id }}
        after={{ version, run: run.id, marks: chosen?.marks ?? (area && item.same_area ? item.old_marks : []) }} />}
    </>}

    {mutable && <p className="reader-citation-meta">Uses in this case: {mutable}.</p>}
    {immutable && <>
      <p>Read-only uses keep the original citation.</p>
      <p className="reader-citation-meta">Read-only: {immutable}.</p>
    </>}
    {decision ? <p className="reader-citation-meta">
      {decision.automatic ? "Checked by the app: " : "Reviewed: "}
      {decision.action === "reanchor" ? <>
        {decision.automatic ? "same words, followed to the new reading" : "uses the new passage"}
        {decision.new_anchor_id != null && <>
          {" · "}<RefLink newTab to={readerUrl(code, label, version, currentPage, { anchor: decision.new_anchor_id })}>
            View new passage
          </RefLink>
        </>}
      </> : "kept original"}
      {decision.actor && !decision.automatic ? ` · ${decision.actor}` : ""}
    </p> : <Space wrap>
      <Button disabled={disabled} onClick={() => decide({ action: "keep_original" })}>Keep original</Button>
      {canReplace && !manual && candidates.length > 0 && <Button disabled={disabled || !chosen}
        onClick={() => { if (chosen) decide({ action: "reanchor", segments: chosen.segments }); }}>Use new passage</Button>}
      {movable && area && item.same_area && <Button disabled={disabled}
        onClick={() => decide({ action: "reanchor" })}>Use the same area</Button>}
      {canReplace && !manual && <Button disabled={disabled} onClick={() => setManual(true)}>Select replacement text</Button>}
    </Space>}
    {canReplace && manual && (item.page_start != null
      ? <PageReplacement {...tools} initialPage={currentPage ?? 1} pageCount={pageCount}
          save={(segment) => decide({ action: "reanchor", segments: [segment], units: "utf16" })} />
      : <SectionReplacement {...tools} initialBlock={chosen?.segments[0]?.block}
          save={(segment) => decide({ action: "reanchor", segments: [segment], units: "utf16" })} />)}
  </section>;
}

function ordinalOnPage(candidates: ReviewCitation["candidates"], index: number) {
  const page = candidates[index].marks[0]?.page;
  const nth = candidates.slice(0, index + 1).filter((c) => c.marks[0]?.page === page).length;
  return `place ${nth}`;
}
