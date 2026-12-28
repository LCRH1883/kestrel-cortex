import { UploadOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { ActivityLine } from "./ActivityLine";
import { correspondenceDownloadUrl, type CaseCorrespondenceEntry, type CorrespondenceVersion } from "./api";
import type { LetterRequestsData } from "./requestsApi";

const TONE = { draft: "neutral", for_signature: "warn", signed: "ok", sent_copy: "info", received_copy: "info" } as const;

/** Every draft, signed copy and sent copy, newest first. */
export function LetterVersionsTab({ code, entry, onUpload, onOpenExternal }: {
  code: string;
  entry: CaseCorrespondenceEntry;
  onUpload: () => void;
  onOpenExternal: (entry: CaseCorrespondenceEntry, version: CorrespondenceVersion, snapshot?: boolean) => void;
}) {
  return (
    <div className="letter-pane">
      <ul className="letter-list">
        {[...entry.versions].reverse().map((v) => {
          const restricted = !!v.evidence && "restricted" in v.evidence;
          const file = v.evidence && "label" in v.evidence ? v.evidence : null;
          return (
            <li key={v.id}>
              <div className="letter-line">
                <span className="letter-strong num">Version {v.version_number}</span>
                <StatusChip tone={TONE[v.stage]}>{v.stage_label}</StatusChip>
                {v.dated_on && <span className="letter-note num">{formatDate(v.dated_on)}</span>}
              </div>
              {file?.original_name && <span className="letter-note">{file.original_name}</span>}
              {v.summary && <span className="letter-note">{v.summary}</span>}
              <div className="letter-line">
                {restricted ? <span className="letter-note">File unavailable in this case</span>
                  : file ? <RefLink to={readerUrl(code, file.label, file.version)}>Read</RefLink>
                  : v.has_body_snapshot ? <a href={correspondenceDownloadUrl(code, entry.id, v.id)} download>Download as Word</a>
                  : <span className="letter-note">No saved text for this version</span>}
                {(file || (!v.evidence && v.has_body_snapshot)) && (
                  <Button size="small" onClick={() => onOpenExternal(entry, v, true)}>Open</Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      <Button icon={<UploadOutlined />} onClick={onUpload}>Upload file…</Button>
    </div>
  );
}

/** Copies sent, acknowledgments, replies and closed requests, newest first. */
export function LetterActivityTab({ code, data }: { code: string; data: LetterRequestsData }) {
  const about = (id: number | null) => data.requests.find((r) => r.id === id)?.subject;
  return (
    <div className="letter-pane">
      {data.activity.length
        ? <ul className="letter-list">{[...data.activity].reverse().map((a) => <ActivityLine key={a.id} code={code} item={a} about={about(a.request_id)} />)}</ul>
        : <p className="letter-note">Nothing recorded yet. Linked replies, sent copies and closed requests show here.</p>}
    </div>
  );
}
