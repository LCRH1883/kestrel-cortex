import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { Select } from "antd";
import type { RegisterVersion } from "./types";

/** The Source tab: the file of the chosen version, with a picker when more than one version has a file. */
export function DocumentSource({ code, fileVer, currentVer, versions, chosen, page, onPage, onVersion }: {
  code: string;
  fileVer?: RegisterVersion;
  currentVer?: RegisterVersion;
  /** The versions that have a file, newest first. */
  versions: RegisterVersion[];
  /** A version was picked, so the "current version is paper only" note is not needed. */
  chosen: boolean;
  page: number;
  onPage: (page: number) => void;
  onVersion: (id: number) => void;
}) {
  const evidence = fileVer?.evidence;
  if (!fileVer || !evidence?.label || !evidence.version) {
    return (
      <p className="court-note">
        No version of this document has a viewable digital file. Use <b>Add amended version</b>, or open a version’s menu and
        choose <b>Add a file</b> to attach a copy.
      </p>
    );
  }
  return (
    <div className="reg-source">
      {versions.length > 1 && (
        <div className="src-note" role="group" aria-label="Version to view">
          <span>Viewing</span>
          <Select size="small" className="reg-source-pick" aria-label="Version to view" value={fileVer.id} onChange={onVersion}
            options={versions.map((v) => ({
              value: v.id,
              label: `v${v.version_number} · ${v.role_label}${v.is_current ? " (current)" : ""}${
                v.meaningful_date ? ` · ${formatDate(v.meaningful_date)}` : ""}`,
            }))} />
        </div>
      )}
      {fileVer !== currentVer && !chosen && (
        <div className="src-note" role="note">
          <span>
            Showing v{fileVer.version_number} ({fileVer.role_label}
            {fileVer.meaningful_date ? `, ${formatDate(fileVer.meaningful_date)}` : ""}). The current version
            {currentVer ? ` v${currentVer.version_number}` : ""} is paper only.
          </span>
        </div>
      )}
      <div className="reg-source-view">
        <SourceViewer key={fileVer.id} code={code} label={evidence.label} version={evidence.version}
          kind={evidence.kind ?? "pdf"} page={page} onPageChange={onPage} />
      </div>
    </div>
  );
}
