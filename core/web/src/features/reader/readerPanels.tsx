import { Alert, Button, Skeleton } from "antd";
import type { ReactNode } from "react";
import type { EvidenceDetail, VersionSummary } from "@caseorg/api-client/api";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import type { SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import type { Anchor, EvidenceUse } from "@caseorg/viewers/pdf/types";
import type { SectionBlock } from "@caseorg/viewers/source/types";
import { DocumentSummaryPanel } from "../ai/DocumentSummaryPanel";
import { DocumentTranslationsPanel } from "../ai/DocumentTranslationsPanel";
import { LinkedCasesTab } from "../evidence/LinkedCasesTab";
import { CommentsPanel } from "./CommentsPanel";
import { FindInPages } from "./FindInPages";
import { FromAnswerEvent } from "./FromAnswerEvent";
import { PassageWaiting } from "./PassageWaiting";
import { ReaderBookmarks } from "./ReaderBookmarks";
import { DetailsTab } from "./ReaderDetails";
import type { LeftPart } from "./readerLeft";
import { OutlineList, PagesList, PassagesList } from "./ReaderLists";
import type { usePassageMenu } from "./readerMenus";
import { LinkedClaimsTab, PassageTab } from "./ReaderSide";

interface Shared {
  code: string;
  label: string;
  /** The case this read-only copy was opened from. */
  from?: string;
  readOnly: boolean;
  version?: VersionSummary;
  page: number;
  paged: boolean;
  /** The opened passage. */
  anchor?: number;
  uses: EvidenceUse[];
  usesError: ReactNode;
  usesLoading: boolean;
  openPassage: (use: EvidenceUse) => void;
}

const isMedia = (version?: VersionSummary) => version?.kind === "audio" || version?.kind === "video";

/** What the left panel can list for this source: pages, passages, outline, find. */
export function readerLeftParts({ code, label, readOnly, version, page, paged, anchor, uses, usesError, usesLoading, openPassage,
  pageCount, ocrPages, seen, readingId, blocks, passageMenu, setPage, scrollToBlock, findAsked }: Shared & {
  pageCount: number;
  ocrPages: number[];
  seen?: number[];
  readingId?: number;
  blocks?: SectionBlock[];
  passageMenu: ReturnType<typeof usePassageMenu>;
  setPage: (page: number) => void;
  scrollToBlock: (block: SectionBlock) => void;
  findAsked: number;
}): LeftPart[] {
  const passages: LeftPart = {
    key: "passages",
    label: "Passages",
    children: usesError || (
      <PassagesList code={code} uses={uses} loading={usesLoading} anchor={anchor} onSelect={openPassage}
        menu={(group) => passageMenu(group, () => openPassage(group[0]))}
        empty={readOnly ? "No passages linked in this version." : isMedia(version) ? "Mark a moment to link it."
          : "Select text in the document to link a passage."} />
    ),
  };
  if (!paged) {
    return blocks?.some((b) => b.type === "heading")
      ? [passages, { key: "outline", label: "Outline", children: <OutlineList blocks={blocks} onSelect={scrollToBlock} /> }]
      : [passages];
  }
  if (!pageCount || !version) return [passages];
  return [
    {
      key: "pages",
      label: "Pages",
      children: <PagesList count={pageCount} page={page} ocrPages={ocrPages} uses={uses} seen={seen} onPage={setPage} />,
    },
    passages,
    {
      key: "outline",
      label: "Outline",
      children: <ReaderBookmarks code={code} label={label} version={version.number} page={page} onPage={setPage} readOnly={readOnly} />,
    },
    {
      key: "find",
      label: "Find",
      children: <FindInPages code={code} label={label} version={version.number} anchor={anchor} reading={readingId}
        count={pageCount} page={page} onPage={setPage} focusOn={findAsked} />,
    },
  ];
}

const count = (n: number) => (n ? <span className="muted num"> {n}</span> : null);

/** The parts of the right panel. */
export function readerRightTabs({ code, label, from, readOnly, version, page, paged, anchor, uses, usesError, usesLoading, openPassage,
  detail, passage, claim, fromAnswer, anchorState, eventTab, comments, onClearPassage, onCheckPassage, onPage, onVersion }: Shared & {
  detail: EvidenceDetail;
  passage?: Anchor;
  claim?: string;
  /** Opened from a quote in an AI answer. */
  fromAnswer: boolean;
  /** Why the passage in the address is not shown. */
  anchorState?: "pending" | "unavailable" | "elsewhere";
  /** The event being made from a passage, while there is one. */
  eventTab?: PanelTab | null;
  comments: { list: SourceComment[]; loading: boolean; selected?: number; onJump: (comment: SourceComment) => void };
  onClearPassage: () => void;
  onCheckPassage: (version: number) => void;
  onPage: (page: number) => void;
  onVersion: (version: number) => void;
}): PanelTab[] {
  return [
    ...(eventTab ? [eventTab] : []),
    {
      key: "passage",
      label: "Passages",
      children: usesError || (anchorState === "pending" ? <div className="pad"><Skeleton active /></div> : anchorState ? (
        <Alert type="warning" title={anchorState === "unavailable" ? "This passage is unavailable." : "This passage belongs to another file or version."}
          action={<Button size="small" onClick={onClearPassage}>Clear passage</Button>} />
      ) : (
        <>
          {passage && !from && <PassageWaiting passage={passage} onCheck={onCheckPassage} />}
          {fromAnswer && passage && !readOnly && <FromAnswerEvent code={code} passage={passage} claim={claim} />}
          <PassageTab code={code} passage={passage} uses={uses} defaultClaim={claim} from={from} readOnly={readOnly}
            page={paged ? page : undefined} media={isMedia(version)} onOpen={openPassage} onClose={onClearPassage} />
        </>
      )),
    },
    {
      key: "details",
      label: "Details",
      children: (
        <DetailsTab readOnly={readOnly} code={code} detail={detail} version={version} page={page} paged={paged} onVersion={onVersion}>
          <DocumentSummaryPanel code={code} label={label} readOnly={readOnly} />
          {version && <DocumentTranslationsPanel code={code} label={label} version={version.number} page={page} onPage={onPage} />}
        </DetailsTab>
      ),
    },
    // Comments can be added and changed, and "In linked cases" can approve items: neither belongs in a read-only copy.
    ...(readOnly ? [] : [{
      key: "comments",
      name: comments.list.length ? `Comments ${comments.list.length}` : "Comments",
      label: <span>Comments{count(comments.list.length)}</span>,
      children: version ? (
        <CommentsPanel code={code} label={label} version={version.number} comments={comments.list} loading={comments.loading}
          selectedCommentId={comments.selected} onJumpToComment={comments.onJump} />
      ) : null,
    }]),
    {
      key: "linked",
      name: uses.length ? `Uses ${uses.length}` : "Uses",
      label: <span>Uses{count(uses.length)}</span>,
      children: usesError || (
        <LinkedClaimsTab from={from} code={code} uses={uses} loading={usesLoading} anchorId={anchor} onSelect={openPassage} />
      ),
    },
    ...(readOnly ? [] : [{ key: "linked-cases", label: "Copies & links", children: <LinkedCasesTab code={code} label={label} /> }]),
  ];
}
