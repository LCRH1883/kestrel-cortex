import { CloudDownloadOutlined, SyncOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Progress } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { checkUpdate, isRunning, startImport, type ImportStatus, type LegislationStatus } from "./api";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

export const SOURCE_URL = "https://github.com/justicecanada/laws-lois-xml";
export const LICENCE_URL = "https://open.canada.ca/en/open-government-licence-canada";
const DEFAULT_LICENCE = "Contains information licensed under the Open Government Licence – Canada.";

const STATUS: Partial<Record<ImportStatus, { cls: string; label: string }>> = {
  queued: { cls: "m-pending", label: "Queued" },
  downloading: { cls: "u5-dot-running", label: "Downloading" },
  parsing: { cls: "u5-dot-running", label: "Reading the XML" },
  ready: { cls: "u5-dot-ok", label: "Ready" },
  failed: { cls: "u5-dot-error", label: "Failed" },
};

/** Status as a shaped mark plus a word (never colour alone). */
export function StatusFlag({ status }: { status: ImportStatus | null }) {
  const s = status ? STATUS[status] : undefined;
  if (!s) return <span className="muted">Not downloaded</span>; // null or "empty"
  return (
    <span className="u5-flag">
      <span className={`dot ${s.cls}`} aria-hidden />
      {s.label}
    </span>
  );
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

const shortSha = (s?: string | null) => (s ? s.slice(0, 10) : "—");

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
  if (!status.status || status.status === "ready" || status.status === "empty") return null;
  const running = isRunning(status.status);
  return (
    <div className="lg-progress" role="status" aria-live="polite">
      <div className="lg-progress-head">
        <StatusFlag status={status.status} />
        {running && <span className="num muted">{status.progress}%</span>}
      </div>
      {running && <Progress percent={status.progress} showInfo={false} size="small" aria-hidden />}
      {status.message && <div className="lg-small">{status.message}</div>}
    </div>
  );
}

/** Left panel when nothing is imported yet: what will be downloaded, and the Download button. */
export function DownloadPanel({ status }: { status?: LegislationStatus }) {
  const [regs, setRegs] = useState(false);
  const run = useImport();
  const running = isRunning(status?.status);
  return (
    <PanelSection title="Federal legislation">
      <div className="lg-download">
        <p>
          Download the consolidated federal Acts (about 135 MB) once, then search and read them offline. Regulations add about
          185 MB.
        </p>
        <p>
          Only the public XML is downloaded from Justice Canada's GitHub repository. Nothing about your case is sent.
        </p>
        <Checkbox checked={regs} disabled={running} onChange={(e) => setRegs(e.target.checked)}>
          Include regulations (+185 MB)
        </Checkbox>
        {status && <ImportProgress status={status} />}
        <div className="u5-form-actions">
          <Button
            type="primary"
            size="small"
            icon={<CloudDownloadOutlined />}
            disabled={running}
            loading={run.isPending}
            onClick={() => run.mutate(regs)}
          >
            {status?.status === "failed" ? "Try again" : "Download legislation"}
          </Button>
        </div>
        <p className="lg-small">
          <LicenceCredit status={status} />
        </p>
      </div>
    </PanelSection>
  );
}

/** Right panel "Update": what is installed, check GitHub for a newer version, re-import. */
export function UpdatePanel({ status }: { status?: LegislationStatus }) {
  const { message } = AntApp.useApp();
  const [regs, setRegs] = useState<boolean | null>(null);
  const includeRegs = regs ?? status?.include_regulations ?? false;
  const run = useImport(() => message.success("Update started"));
  const check = useMutation({ mutationFn: checkUpdate, onError: (e: Error) => message.error(e.message) });
  const running = isRunning(status?.status);
  const c = status?.counts ?? {};
  return (
    <>
      <PanelSection title="Installed legislation">
        <PropertyList>
          <Prop label="Status">
            <StatusFlag status={status?.status ?? null} />
          </Prop>
          <Prop label="Imported">{status?.imported_at ? <span className="num">{formatDateTime(status.imported_at)}</span> : null}</Prop>
          <Prop label="Version">{status?.commit_sha ? <span className="mono">{shortSha(status.commit_sha)}</span> : null}</Prop>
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
        <p className="lg-small" style={{ marginTop: 0 }}>
          Checking asks GitHub for the latest version (one request). Updating downloads the XML again; your notes and pins are
          kept and matched to the same sections.
        </p>
        <div className="u5-form-actions" style={{ paddingTop: 0 }}>
          <Button size="small" icon={<SyncOutlined />} loading={check.isPending} disabled={running} onClick={() => check.mutate()}>
            Check for updates
          </Button>
        </div>
        {check.data && (
          <div className="lg-check" role="status">
            {check.data.update_available ? (
              <span className="u5-flag">
                <span className="dot warn" aria-hidden />
                Newer version available: <span className="mono">{shortSha(check.data.latest_sha)}</span>
              </span>
            ) : (
              <span className="u5-flag">
                <span className="dot ok" aria-hidden />
                Up to date (<span className="mono">{shortSha(check.data.current_sha)}</span>)
              </span>
            )}
          </div>
        )}
        <div style={{ marginTop: 8 }}>
          <Checkbox checked={includeRegs} disabled={running} onChange={(e) => setRegs(e.target.checked)}>
            Include regulations (+185 MB)
          </Checkbox>
        </div>
        <div className="u5-form-actions">
          <Button
            size="small"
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
