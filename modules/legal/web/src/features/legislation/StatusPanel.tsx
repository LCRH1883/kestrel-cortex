import { BookOutlined, CloudDownloadOutlined, SafetyCertificateOutlined, ClaimsIcon, SyncOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Progress } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { EmptyState, PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { checkUpdate, isRunning, startImport, type ImportStatus, type LegislationStatus } from "./api";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

export const SOURCE_URL = "https://github.com/justicecanada/laws-lois-xml";
export const LICENCE_URL = "https://open.canada.ca/en/open-government-licence-canada";
const DEFAULT_LICENCE = "Contains information licensed under the Open Government Licence – Canada.";

const STATUS: Partial<Record<ImportStatus, { tone?: "ok" | "warn" | "bad" | "info"; label: string }>> = {
  queued: { label: "Queued" },
  downloading: { tone: "info", label: "Downloading" },
  parsing: { tone: "info", label: "Reading the XML" },
  ready: { tone: "ok", label: "Ready" },
  failed: { tone: "bad", label: "Failed" },
};

/** Status as a mark plus a word (never colour alone). */
export function StatusFlag({ status, incomplete }: { status: ImportStatus | null; incomplete?: boolean }) {
  if (status === "ready" && incomplete) return <StatusChip tone="warn">Incomplete</StatusChip>;
  const s = status ? STATUS[status] : undefined;
  return <StatusChip tone={s?.tone}>{s?.label ?? "Not downloaded"}</StatusChip>; // null or "empty"
}

/** Licence credit and source, shown wherever legislation text is. */
export function LicenceCredit({ status }: { status?: LegislationStatus }) {
  const note = status?.licence_note || DEFAULT_LICENCE;
  const namesSource = /laws-lois-xml/i.test(note);
  return (
    <span>
      {note}{" "}
      {!namesSource && (
        <>
          Source: Justice Canada,{" "}
          <a href={SOURCE_URL} target="_blank" rel="noopener noreferrer">
            laws-lois-xml
          </a>
          .{" "}
        </>
      )}
      <a href={LICENCE_URL} target="_blank" rel="noopener noreferrer">
        Licence
      </a>
      {namesSource && (
        <>
          {" · "}
          <a href={SOURCE_URL} target="_blank" rel="noopener noreferrer">
            Source repository
          </a>
        </>
      )}
      .
    </span>
  );
}

const shortSha = (s?: string | null) => (s ? s.slice(0, 10) : "unknown");

function useImport(onStarted?: () => void) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  return useMutation({
    mutationFn: startImport,
    onSuccess: (s) => {
      qc.setQueryData(["legislation-status"], s);
      onStarted?.();
    },
    onError: (e: Error) => {
      if (e instanceof ApiError && e.status === 409) {
        message.info("A download is already running.");
        qc.invalidateQueries({ queryKey: ["legislation-status"] });
      } else message.error(e.message);
    },
  });
}

/** Progress of a running import (or the failure message), polled by the page while it runs. */
export function ImportProgress({ status }: { status: LegislationStatus }) {
  if (!status.status || (status.status === "ready" && !status.incomplete) || status.status === "empty") return null;
  const running = isRunning(status.status);
  return (
    <div className="lg-progress" role="status" aria-live="polite">
      <div className="lg-progress-head">
        <StatusFlag status={status.status} incomplete={status.incomplete} />
        {running && <span className="num muted">{status.progress}%</span>}
      </div>
      {running && <Progress percent={status.progress} showInfo={false} size="small" aria-hidden />}
      {status.message && <div className="lg-small">{status.message}</div>}
    </div>
  );
}

/** Centre when no federal law is here yet: what will be downloaded, and the Download button. */
export function DownloadPage({ status }: { status?: LegislationStatus }) {
  const [regs, setRegs] = useState(false);
  const run = useImport();
  const running = isRunning(status?.status);
  return (
    <div className="lg-download">
      <EmptyState icon={<BookOutlined />} title="Read federal Acts without the internet">
        Download them once, then search and read them here at any time.
      </EmptyState>
      <ul className="lg-download-list">
        <li>
          <ClaimsIcon />
          <span>All current federal Acts</span>
          <span className="num muted">About 135 MB</span>
        </li>
        <li>
          <Checkbox checked={regs} disabled={running} onChange={(e) => setRegs(e.target.checked)}>Include regulations</Checkbox>
          <span className="num muted">+185 MB</span>
        </li>
        <li title="Only the public XML is downloaded, from Justice Canada's GitHub repository.">
          <SafetyCertificateOutlined />
          <span>Nothing about your case is sent</span>
        </li>
      </ul>
      {status && <ImportProgress status={status} />}
      {running && <p className="lg-small">You can keep working elsewhere; this screen updates itself.</p>}
      <Button type="primary" icon={<CloudDownloadOutlined />} disabled={running} loading={run.isPending} onClick={() => run.mutate(regs)}>
        {status?.status === "failed" ? "Try again" : "Download legislation"}
      </Button>
      <p className="lg-small">
        <LicenceCredit status={status} />
      </p>
    </div>
  );
}

/** Right panel "Update": what is installed, check GitHub for a newer version, re-import. */
export function UpdatePanel({ status }: { status?: LegislationStatus }) {
  const { message } = AntApp.useApp();
  const [regs, setRegs] = useState<boolean | null>(null);
  const includeRegs = regs ?? status?.include_regulations ?? false;
  const check = useMutation({ mutationFn: checkUpdate, onError: (e: Error) => message.error(e.message) });
  const run = useImport(() => {
    check.reset();
    message.success("Update started");
  });
  const running = isRunning(status?.status);
  const c = status?.counts ?? {};
  return (
    <>
      <PanelSection title="Installed legislation">
        <PropertyList>
          <Prop label="Status">
            <StatusFlag status={status?.status ?? null} incomplete={status?.incomplete} />
          </Prop>
          <Prop label="Imported">{status?.imported_at ? <span className="num">{formatDateTime(status.imported_at)}</span> : null}</Prop>
          <Prop label="Version">{status?.incomplete ? "Mixed" : status?.commit_sha ? <span className="mono">{shortSha(status.commit_sha)}</span> : null}</Prop>
          <Prop label="Acts">{c.acts != null ? <span className="num">{c.acts.toLocaleString()}</span> : null}</Prop>
          <Prop label="Regulations">
            {status?.include_regulations ? (
              <span className="num">{(c.regulations ?? 0).toLocaleString()}</span>
            ) : (
              <span className="muted">Not included</span>
            )}
          </Prop>
          <Prop label="Sections">{c.sections != null ? <span className="num">{c.sections.toLocaleString()}</span> : null}</Prop>
        </PropertyList>
        {status && <ImportProgress status={status} />}
      </PanelSection>
      <PanelSection title="Update legislation">
        <p className="lg-small">
          Updating downloads everything again. Your notes and pins stay with the same sections.
        </p>
        <div className="u5-form-actions">
          <Button icon={<SyncOutlined />} title="Asks GitHub for the latest version (one request)" loading={check.isPending} disabled={running} onClick={() => check.mutate()}>
            Check for updates
          </Button>
        </div>
        {check.data && !running && (
          <div className="lg-check" role="status">
            {check.data.incomplete || status?.incomplete ? (
              <StatusChip tone="warn">Download again to retry the incomplete import.</StatusChip>
            ) : check.data.update_available ? (
              <StatusChip tone="warn">Newer version available: <span className="mono">{shortSha(check.data.latest_sha)}</span></StatusChip>
            ) : (
              <StatusChip tone="ok">Up to date (<span className="mono">{shortSha(check.data.current_sha)}</span>)</StatusChip>
            )}
          </div>
        )}
        <Checkbox className="lg-regs" checked={includeRegs} disabled={running} onChange={(e) => setRegs(e.target.checked)}>
          Include regulations (+185 MB)
        </Checkbox>
        <div className="u5-form-actions">
          <Button
            type={check.data?.update_available ? "primary" : "default"}
            icon={<CloudDownloadOutlined />}
            disabled={running}
            loading={run.isPending}
            onClick={() => run.mutate(includeRegs)}
          >
            Download again
          </Button>
        </div>
        <p className="lg-small">
          <LicenceCredit status={status} />
        </p>
      </PanelSection>
    </>
  );
}
