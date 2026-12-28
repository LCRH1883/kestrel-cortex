import { FileTextOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useNavigate } from "react-router-dom";
import { readingKeys, resumeReading } from "@caseorg/api-client/reading";
import { ReviewProgress } from "@caseorg/core-web/features/evidence/ReviewProgress";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";

/** Overview → Home: files this person started reading but has not finished, most recent first (up to 6). */
export function ResumeReview({ code }: { code: string }) {
  const navigate = useNavigate();
  const resume = useQuery({ queryKey: readingKeys.resume(code), queryFn: () => resumeReading(code, 6), staleTime: 30_000 });
  const rows = resume.data?.items ?? [];
  if (!rows.length) return null; // nothing part-read: the section stays out of the way
  return (
    <>
      <h2 className="case-h">Continue reading</h2>
      <ul className="home-resume">
        {rows.map((r) => (
          <li key={r.label} className="home-resume-row">
            <FileTextOutlined aria-hidden />
            <RefLink to={readerUrl(code, r.label, r.version, r.last_page ?? 1)}><span className="id">{r.label}</span></RefLink>
            <span className="home-resume-title" title={r.title}>{r.title}</span>
            <span className="muted num">{r.last_page ? `Page ${r.last_page}` : ""}{r.page_count ? ` of ${r.page_count}` : ""}</span>
            <ReviewProgress percent={r.percent ?? 0} seen={r.pages_seen} total={r.page_count} />
            <Button size="small" aria-label={`Resume ${r.label} at page ${r.last_page ?? 1}`}
              onClick={() => navigate(readerUrl(code, r.label, r.version, r.last_page ?? 1))}>
              Resume
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}
