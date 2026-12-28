import { DownloadOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { errorText, exApi, exKeys, isActive, STATUS_MARK } from "./api";
import { Problem } from "./Problem";
import { fileBadges, isReportKind } from "./reportsApi";
import type { ExportSummary } from "./types";

/** Right: the reports already made, with their downloads. */
export function YourReports({
  code,
  selected,
  onSelect,
}: {
  code: string;
  selected: string | null;
  onSelect: (s: ExportSummary) => void;
}) {
  const list = useQuery({
    queryKey: exKeys.list(code),
    queryFn: () => exApi.list(code),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => ((q.state.data ?? []).some(isActive) ? 2000 : false),
  });
  const rows = (list.data ?? []).filter((s) => isReportKind(s.kind));
  return (
    <>
      {list.isPending ? (
        <div className="ex-pad"><Skeleton active /></div>
      ) : list.isError ? (
        <Alert type="error" showIcon banner title={errorText(list.error, "reports")} />
      ) : rows.length === 0 ? (
        <p className="ex-pad muted">No reports yet. Choose a report, then press Make report.</p>
      ) : (
        <ul className="rp-made" aria-label="Your reports">
          {rows.map((s) => (
            <li key={s.local_id} className={s.local_id === selected ? "on" : undefined}>
              <span className="ex-status">
                <span className={`dot ${STATUS_MARK[s.status]}`} aria-hidden /> {s.status === "building" || s.status === "queued" ? "Making…" : s.status_label}
              </span>{" "}
              {fileBadges(s.files).map((b) => (
                <span key={b} className="file-tag">{b}</span>
              ))}
              <button type="button" className="rp-made-title" onClick={() => onSelect(s)}>
                {s.kind_label}
              </button>
              <div className="rp-meta">
                {s.title} · {formatDateTime(s.frozen_at ?? s.created_at, { fallback: "—" })} ·{" "}
                {s.audience === "private" ? "Private" : "Shareable"}
                {s.omitted_count > 0 && ` · ${s.omitted_count} ${s.omitted_count === 1 ? "item" : "items"} left out`}
              </div>
              {s.status === "ready" && (
                <div className="rp-dl">
                  {s.files.map((f) => (
                    <a key={f.name} href={f.href} download className="ex-file">
                      <DownloadOutlined aria-hidden /> Download {f.name.split(".").pop()?.toUpperCase()}
                    </a>
                  ))}
                </div>
              )}
              {s.status === "failed" && s.error && <Problem>{s.error}</Problem>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
