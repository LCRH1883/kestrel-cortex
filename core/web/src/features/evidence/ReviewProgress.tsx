import { useQuery } from "@tanstack/react-query";
import type { ColumnType } from "antd/es/table";
import { useMemo } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { caseReading, readingKeys, type ReadingProgress } from "@caseorg/api-client/reading";
import { CheckOutlined } from "@caseorg/ui/icons";
import "./reviewProgress.css";

/** Kinds the reader shows page by page, so pages seen can be counted. */
const PAGED = new Set(["pdf", "docx"]);

/** This person's progress on every item they have started in the case, by label. */
export function useReviewProgress(code: string): Map<string, ReadingProgress> {
  const q = useQuery({ queryKey: readingKeys.case(code), queryFn: () => caseReading(code), enabled: !!code });
  return useMemo(() => new Map((q.data?.items ?? []).map((p) => [p.label, p])), [q.data]);
}

/** A thin bar with the percent beside it, and a tick at 100%. */
export function ReviewProgress({ percent, seen, total }: { percent: number; seen?: number; total?: number | null }) {
  const done = percent >= 100;
  const title = total ? `${seen ?? 0} of ${total} ${total === 1 ? "page" : "pages"} seen` : undefined;
  return (
    <span className={`rv-prog${done ? " is-done" : ""}`} title={title}
      aria-label={done ? "Reviewed: every page seen" : `Reviewed: ${percent}% of pages seen`}>
      <i aria-hidden><b style={{ width: `${Math.max(0, Math.min(100, percent))}%` }} /></i>
      <span className="num">{done && <CheckOutlined />}{percent}%</span>
    </span>
  );
}

/** The Evidence list's "Reviewed" column: nothing for files that are not read page by page. */
export function reviewedColumn(progress: Map<string, ReadingProgress>): ColumnType<EvidenceRow> {
  return {
    title: "Reviewed",
    width: 112,
    render: (_: unknown, r: EvidenceRow) => {
      const p = progress.get(r.label);
      if (p && p.percent != null) return <ReviewProgress percent={p.percent} seen={p.pages_seen} total={p.page_count} />;
      const pages = r.version?.extraction?.page_count;
      return r.kind && PAGED.has(r.kind) && pages ? <ReviewProgress percent={0} seen={0} total={pages} /> : null;
    },
  };
}
