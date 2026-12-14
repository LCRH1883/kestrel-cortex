import {
  CheckCircleFilled,
  FileZipOutlined,
  SyncOutlined,
  WarningFilled,
} from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useState } from "react";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  createSupportBundle,
  getDesktopInfo,
  showUpdates,
  isDesktopApp,
  type SupportBundleResult,
} from "./desktopBridge";

import { ServerUpdates } from "./ServerUpdates";

const SOURCE_CODE_URL = "https://github.com/lcrh1883/kestrel-cortex";

export interface UpdatesAppMeta {
  version: string;
  edition: string;
  api_version: number;
  sync_protocol: number;
  commit: string;
  schema: { fingerprint: string | null; status: string };
}

export interface UpdatesHistoryItem {
  id: number;
  from_version: string;
  to_version: string;
  from_schema: string;
  to_schema: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  detail: string;
}

export interface UpdatesStatusData {
  version: string;
  edition: string;
  commit: string;
  schema: {
    fingerprint: string | null;
    status: string;
    pending_count: number;
    unknown_count: number;
  };
  history: UpdatesHistoryItem[];
}

export function UpdatesCentre({
  meta,
  metaPending,
  updates,
  updatesPending,
}: {
  meta?: UpdatesAppMeta;
  metaPending: boolean;
  updates?: UpdatesStatusData;
  updatesPending: boolean;
}) {
  const inDesktop = isDesktopApp();
  const [bundleResult, setBundleResult] = useState<SupportBundleResult | null>(null);
  const [bundleError, setBundleError] = useState<string | null>(null);

  const desktopInfo = useQuery({
    queryKey: ["desktop-info"],
    queryFn: () => getDesktopInfo(),
    enabled: inDesktop,
    staleTime: 60_000,
    retry: false,
  });


  const bundleMutation = useMutation({
    mutationFn: () => createSupportBundle(),
    onSuccess: (res) => {
      setBundleError(null);
      setBundleResult(res);
    },
    onError: (err) => {
      setBundleResult(null);
      setBundleError(err instanceof Error ? err.message : String(err));
    },
  });

  const mac = desktopInfo.data?.updater_configured && /Mac/.test(navigator.platform);
  const openPanel = useMutation({ mutationFn: () => showUpdates(undefined, !!mac) });
  const paired = !mac && desktopInfo.data?.paired_updater;
  const updaterConfigured = paired || desktopInfo.data?.updater_configured;

  return (
    <>
      <div className="settings-block">
        <h2>Application</h2>
        <p className="settings-lead">
          Local-first installation details, database schema status, and open-source licence information.
        </p>
        {metaPending ? (
          <Skeleton active paragraph={{ rows: 3 }} />
        ) : meta ? (
          <PropertyList labelWidth={170}>
            <Prop label="Version">{meta.version}</Prop>
            <Prop label="Edition">{inDesktop ? "desktop" : meta.edition}</Prop>
            <Prop label="API version">{meta.api_version}</Prop>
            <Prop label="Licence">
              AGPL-3.0-or-later ·{" "}
              <a href={SOURCE_CODE_URL} target="_blank" rel="noopener noreferrer">
                Source code
              </a>
            </Prop>
            <Prop label="Database schema">
              <span>
                {meta.schema.status === "up_to_date" ? (
                  <>
                    <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 6 }} />
                    Up to date
                  </>
                ) : (
                  <>
                    <WarningFilled style={{ color: "var(--warn, #9a6700)", marginRight: 6 }} />
                    {meta.schema.status}
                  </>
                )}
                {meta.schema.fingerprint ? ` (${meta.schema.fingerprint})` : ""}
              </span>
            </Prop>
            {inDesktop && desktopInfo.data?.data_dir && (
              <Prop label="Data folder">
                <code>{desktopInfo.data.data_dir}</code>
              </Prop>
            )}
          </PropertyList>
        ) : (
          <div className="warn-line">Could not load application metadata.</div>
        )}
      </div>

      {inDesktop ? (
        <>
          {desktopInfo.isPending ? <Skeleton active paragraph={{ rows: 2 }} /> : (
            <div className="settings-block">
              <h2>{paired ? "Desktop and server updates" : "Desktop updates"}</h2>
              <p className="settings-lead">
                {mac ? "Select a signed .cortexmac file. This Mac will back up and restart after you confirm." : paired
                  ? "Check both versions, create a backup or install the latest verified release on this Mac and the server."
                  : "Desktop updates apply to this computer only. Any shared server is updated separately."}
              </p>
              {updaterConfigured ? (
                <div className="settings-actions">
                  <Button type="primary" icon={<SyncOutlined />} loading={openPanel.isPending} onClick={() => openPanel.mutate()}>
                    {mac ? "Upload update" : "Check for updates"}
                  </Button>
                </div>
              ) : (
                <div className="warn-line" role="note">
                  {desktopInfo.isError ? (
                    "Could not read desktop update settings. Reopen the app to try again."
                  ) : (
                    <>This build has no configured desktop updater. For a self-built installation, check out the desired
                      release and run <code>scripts/cortex/release desktop-install</code> from the project folder.</>
                  )}
                </div>
              )}
              {openPanel.isError && <div className="warn-line" role="alert">{String(openPanel.error)}</div>}
            </div>
          )}

          <div className="settings-block">
            <h2>Support bundle</h2>
            <p className="settings-lead">
              Save a diagnostic zip file in your local logs folder. Logs and version info only — never evidence.
            </p>
            <div className="settings-actions" style={{ marginTop: 0 }}>
              <Button
                icon={<FileZipOutlined />}
                loading={bundleMutation.isPending}
                onClick={() => bundleMutation.mutate()}
              >
                Create support bundle
              </Button>
            </div>
            {bundleResult && (
              <div className="settings-status-line settings-status-ok" style={{ marginTop: 12 }}>
                <CheckCircleFilled />
                <span>
                  Saved to <code>{bundleResult.path}</code>
                </span>
              </div>
            )}
            {bundleError && (
              <div className="warn-line" role="alert" style={{ marginTop: 12 }}>
                {bundleError}
              </div>
            )}
          </div>
        </>
      ) : (
        <ServerUpdates current={meta?.version} />
      )}

      <div className="settings-block">
        <h2>Recent database upgrades</h2>
        {updatesPending ? (
          <Skeleton active paragraph={{ rows: 2 }} />
        ) : updates && updates.history.length > 0 ? (
          <ul className="settings-proc-list" aria-label="Database upgrade history">
            {updates.history.map((u) => (
              <li key={u.id}>
                <strong>
                  {u.from_version || "?"} → {u.to_version}
                </strong>
                <span className="settings-proc-meta">
                  {u.status} · {formatDateTime(u.started_at)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="settings-proc-meta">No database upgrades recorded yet.</p>
        )}
      </div>
    </>
  );
}

export function UpdatesRight() {
  return (
    <PanelSection title="Updates & support">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          Save your work and finish imports before restarting. If an update fails, contact your administrator before restoring any backup.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          Desktop updates require a valid release signature and never overwrite your local data folder.
        </p>
        <p className="settings-note">
          Support bundles include desktop logs and version metadata only — never evidence, vault files, database dumps,
          or secrets.
        </p>
      </div>
    </PanelSection>
  );
}
