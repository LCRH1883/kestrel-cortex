import { CheckCircleFilled, FileZipOutlined, SyncOutlined, WarningFilled } from "@caseorg/ui/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { App, Button, Modal, Skeleton } from "antd";
import { useState } from "react";
import { copyText } from "@caseorg/ui/menus/copy";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { AppearanceBlock } from "./AppearanceSection";
import { createSupportBundle, getDesktopInfo, isDesktopApp, showUpdates, type SupportBundleResult } from "./desktopBridge";
import { ServerUpdates } from "./ServerUpdates";
import { Block, SectionHead, StatusBand } from "./SettingsParts";
import { HOST_ONLY } from "./shareWords";
import { useSharedWindow } from "./useSharedWindow";
import type { AppMeta } from "./settingsTypes";
import { desktopUpdateLead, newerVersionLine, type NewerVersion } from "./updateWords";

const SOURCE_CODE_URL = "https://github.com/lcrh1883/kestrel-cortex";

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
  history: {
    id: number;
    from_version: string;
    to_version: string;
    from_schema: string;
    to_schema: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    detail: string;
  }[];
  newer: NewerVersion | null;
}

/** "needs_upgrade" as "Needs upgrade". */
const schemaWords = (status: string) => {
  const words = status.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const useDesktopInfo = () =>
  useQuery({
    queryKey: ["desktop-info"],
    queryFn: () => getDesktopInfo(),
    enabled: isDesktopApp(),
    staleTime: 60_000,
    retry: false,
  });

/** The desktop app's version and its one update button. */
function DesktopUpdates({ version }: { version?: string }) {
  const info = useDesktopInfo();
  const fromFile = info.data?.updater_configured ? info.data.installed_as : null;
  const openPanel = useMutation({ mutationFn: () => showUpdates(undefined, !!fromFile) });
  if (info.isPending) return <Skeleton active paragraph={{ rows: 2 }} />;
  const paired = !fromFile && !!info.data?.paired_updater;
  const configured = paired || info.data?.updater_configured;
  return (
    <>
      <StatusBand
        tone={configured ? "info" : "warn"}
        title={version ? `Version ${version}` : "This app"}
        actions={
          configured && (
            <Button type="primary" icon={<SyncOutlined />} loading={openPanel.isPending} onClick={() => openPanel.mutate()}>
              {fromFile ? "Upload update" : "Check for updates"}
            </Button>
          )
        }
      >
        {configured ? (
          desktopUpdateLead(fromFile, paired)
        ) : info.isError ? (
          "Could not read desktop update settings. Reopen the app to try again."
        ) : (
          <>
            This build has no configured desktop updater. For a self-built installation, check out the desired release and{" "}
            {/Mac/.test(navigator.platform) ? (
              <>run <code>scripts/cortex/release desktop-install</code> from the project folder.</>
            ) : (
              <>build it again as described in <code>docs/operations/updates.md</code>.</>
            )}
          </>
        )}
      </StatusBand>
      {openPanel.isError && <div className="warn-line" role="alert">{String(openPanel.error)}</div>}
    </>
  );
}

function RecentUpgrades({ updates, isPending, open, onClose }: {
  updates?: UpdatesStatusData;
  isPending: boolean;
  open: boolean;
  onClose: () => void;
}) {
  return (
    <Modal open={open} title="Recent database upgrades" onCancel={onClose} footer={<Button onClick={onClose}>Close</Button>}>
      {isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : updates && updates.history.length > 0 ? (
        <ul className="settings-proc-list" aria-label="Database upgrade history">
          {updates.history.map((u) => (
            <li key={u.id}>
              <strong>{u.from_version || "?"} → {u.to_version}</strong>
              <span className="settings-proc-meta">{u.status} · {formatDateTime(u.started_at)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p>No database upgrades recorded yet.</p>
      )}
    </Modal>
  );
}

function AboutBlock({ meta, isPending, updates, updatesPending }: {
  meta?: AppMeta;
  isPending: boolean;
  updates?: UpdatesStatusData;
  updatesPending: boolean;
}) {
  const { message } = App.useApp();
  const info = useDesktopInfo();
  const shared = useSharedWindow();
  const [upgrades, setUpgrades] = useState(false);
  const dataDir = isDesktopApp() ? info.data?.data_dir : undefined;
  if (isPending) return <Block title="About this app"><Skeleton active paragraph={{ rows: 3 }} /></Block>;
  if (!meta) return <Block title="About this app"><div className="warn-line">Could not load application metadata.</div></Block>;
  const current = meta.schema.status === "up_to_date";
  return (
    <Block title="About this app">
      <PropertyList labelWidth={140}>
        <Prop label="Edition">{isDesktopApp() ? "Desktop" : meta.edition === "server" ? "Server" : meta.edition}</Prop>
        <Prop label="Database">
          <span className="set-mark-line" title={meta.schema.fingerprint ? `Schema ${meta.schema.fingerprint}` : undefined}>
            <span className={current ? "settings-status-ok" : "settings-status-warn"}>
              {current ? <CheckCircleFilled aria-hidden /> : <WarningFilled aria-hidden />}
            </span>
            {current ? "Up to date" : schemaWords(meta.schema.status)}
            {!shared && <>
              {" · "}
              <button type="button" className="link-button" onClick={() => setUpgrades(true)}>Recent upgrades</button>
            </>}
          </span>
        </Prop>
        {dataDir && (
          <Prop label="Data folder">
            <code>{dataDir}</code>{" "}
            <button type="button" className="link-button" onClick={() => copyText(message, dataDir, "Data folder")}>Copy</button>
          </Prop>
        )}
        <Prop label="Licence">
          AGPL-3.0-or-later ·{" "}
          <a href={SOURCE_CODE_URL} target="_blank" rel="noopener noreferrer">Source code</a>
        </Prop>
        <Prop label="Technical">
          API version {meta.api_version}{meta.schema.fingerprint ? <> · database schema <code>{meta.schema.fingerprint}</code></> : null}
        </Prop>
      </PropertyList>
      <RecentUpgrades updates={updates} isPending={updatesPending} open={upgrades} onClose={() => setUpgrades(false)} />
    </Block>
  );
}

function SupportBlock() {
  const [result, setResult] = useState<SupportBundleResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bundle = useMutation({
    mutationFn: () => createSupportBundle(),
    onSuccess: (res) => {
      setError(null);
      setResult(res);
    },
    onError: (err) => {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    },
  });
  return (
    <Block
      title="Get help"
      hint="A support bundle holds logs and version details only. It never holds evidence."
      action={
        <Button icon={<FileZipOutlined />} loading={bundle.isPending} onClick={() => bundle.mutate()}>
          Create support bundle
        </Button>
      }
    >
      {result && <StatusBand tone="ok" title="Support bundle saved" role="status"><code>{result.path}</code></StatusBand>}
      {error && <StatusBand tone="bad" title="Could not create the support bundle" role="alert">{error}</StatusBand>}
    </Block>
  );
}

const HOW = (
  <>
    <p>
      Save your work and finish imports before restarting. If an update fails, contact your administrator before restoring any
      backup.
    </p>
    <p>Desktop updates require a valid release signature and never overwrite your local data folder.</p>
    <p>
      Support bundles include desktop logs and version metadata only: never evidence, vault files, database dumps, or secrets.
    </p>
  </>
);

/** Settings › General & updates: the version and its update, how the app looks here, and what this installation is. */
export function UpdatesCentre({ meta, metaPending, updates, updatesPending }: {
  meta?: AppMeta;
  metaPending: boolean;
  updates?: UpdatesStatusData;
  updatesPending: boolean;
}) {
  const shared = useSharedWindow();
  return (
    <>
      <SectionHead
        title="General & updates"
        lead="The app’s version, and how it looks on this computer."
        how={HOW}
        howLabel="How updates work"
      />
      {!shared && updates?.newer && (
        <p className="set-newer" role="note"><StatusChip tone="info">Update</StatusChip> {newerVersionLine(updates.newer)}</p>
      )}
      {shared ? <StatusBand title={meta ? `Version ${meta.version}` : "This app"}>{HOST_ONLY}</StatusBand>
        : isDesktopApp() ? <DesktopUpdates version={meta?.version} /> : <ServerUpdates current={meta?.version} />}
      <AppearanceBlock />
      <AboutBlock meta={meta} isPending={metaPending} updates={updates} updatesPending={updatesPending} />
      {isDesktopApp() && <SupportBlock />}
    </>
  );
}
