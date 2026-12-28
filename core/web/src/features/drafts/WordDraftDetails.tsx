import { ClearOutlined, DownloadOutlined, FilePdfOutlined, ShareAltOutlined } from "@caseorg/ui/icons";
import { Button, Tooltip } from "antd";
import { Prop } from "@caseorg/ui/shell/parts";
import { draftsApi, type DraftDetail } from "./draftsApi";
import { BlockedList } from "./RestrictionBanner";

type FrozenPdf = NonNullable<DraftDetail["revision"]["frozen_pdf"]>;

/** Details tab of a Word draft: PDF, clean copy and downloads of the saved revision. */
export function WordDraftActions({ code, draft, frozen, freezing, unsaved, onFreeze, onClean, onDownload }: {
  code: string;
  draft: DraftDetail;
  frozen: FrozenPdf | null | undefined;
  freezing: boolean;
  unsaved: boolean;
  onFreeze: () => void;
  onClean: () => void;
  onDownload: (title: string, href: string) => void;
}) {
  if (draft.read_only) return <span className="muted">Read-only while a source is not permitted here.</span>;
  const rev = draft.revision.number;
  const shared = draft.uses.export_shared;
  const own = draft.uses.export_private;
  return (
    <>
      <Tooltip title={unsaved ? "Save first: a PDF is frozen from a saved revision" : "Render this exact saved revision to PDF"}>
        <Button icon={<FilePdfOutlined />} onClick={onFreeze} loading={freezing} disabled={unsaved || !!frozen}>
          {frozen ? `PDF frozen (${frozen.page_count} p.)` : "Freeze PDF"}
        </Button>
      </Tooltip>
      <Button icon={<ClearOutlined />} onClick={onClean} disabled={unsaved}>
        Clean copy…
      </Button>
      <Button icon={<DownloadOutlined />} onClick={() => onDownload("Download .docx", draftsApi.downloadUrl(code, draft.id, rev))} disabled={own ? !own.allowed : false}>
        Download .docx
      </Button>
      {shared?.allowed ? (
        <Button icon={<ShareAltOutlined />} onClick={() => onDownload(".docx for sharing", draftsApi.downloadUrl(code, draft.id, rev, "export_shared"))}>
          .docx for sharing
        </Button>
      ) : (
        <Tooltip title={shared ? <BlockedList decision={shared} /> : null}>
          <Button icon={<ShareAltOutlined />} disabled>
            Not cleared for sharing
          </Button>
        </Tooltip>
      )}
      {frozen && (
        <Button icon={<FilePdfOutlined />} href={draftsApi.pdfUrl(code, draft.id, rev)} download>
          Frozen PDF (rev {rev})
        </Button>
      )}
    </>
  );
}

/** Details tab of a Word draft: tracked changes and comments, where a clean copy came from, the frozen PDF. */
export function WordDraftProps({ draft, frozen }: { draft: DraftDetail; frozen: FrozenPdf | null | undefined }) {
  const rev = draft.revision.number;
  const review = draft.review;
  const tracked = review
    ? review.tracked_insertions + review.tracked_deletions + review.tracked_moves + review.tracked_formatting
    : 0;
  return (
    <>
      {review && (tracked > 0 || review.comments > 0) && (
        <Prop label="Review">
          <span className="num">
            {tracked} tracked change{tracked === 1 ? "" : "s"}, {review.comments} comment{review.comments === 1 ? "" : "s"}
          </span>
          <div className="muted">Kept in revision {rev}; never accepted automatically.</div>
        </Prop>
      )}
      {draft.derivation && draft.derivation.tracked_changes === "accepted" && (
        <Prop label="Clean copy">
          Of revision <span className="num">{String(draft.derivation.source_revision)}</span>: tracked changes accepted,
          comments {String(draft.derivation.comments)} (chosen by {String(draft.derivation.chosen_by)}).
        </Prop>
      )}
      {frozen && (
        <Prop label="Frozen PDF">
          <span className="num">Rev {rev} · {frozen.page_count} p.</span>
          <div className="mono muted u4-hash" title={frozen.sha256}>{frozen.sha256}</div>
        </Prop>
      )}
    </>
  );
}
