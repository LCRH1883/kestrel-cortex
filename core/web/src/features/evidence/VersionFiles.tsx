import { DownloadOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { fileUrl, type VersionSummary } from "@caseorg/api-client/api";
import { readingCopyName } from "./kinds";

/** The file controls for the version shown in either details panel. */
export function VersionFiles({ code, label, version }: { code: string; label: string; version: VersionSummary }) {
  const original = fileUrl(code, label, version.number);
  return (
    <div className="item-actions" role="group" aria-label="Version files">
      <Button href={original} target="_blank" rel="noreferrer">Original</Button>
      <Button icon={<DownloadOutlined />} aria-label="Download original" href={`${original}&download=1`} download>
        Download
      </Button>
      {version.extraction?.has_reading_copy && (
        <Button href={fileUrl(code, label, version.number, "reading")} target="_blank" rel="noreferrer">
          {readingCopyName(version)}
        </Button>
      )}
    </div>
  );
}
