import {
  CheckCircleFilled,
  CloseCircleFilled,
  DisconnectOutlined,
  ExclamationCircleFilled,
  LinkOutlined,
  MinusCircleOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Radio, Select, Skeleton, Tag } from "antd";
import { useState } from "react";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  casesLine,
  formatPairingCode,
  isPairingCodeComplete,
  lastSyncedLine,
  pullSummary,
  serverUrlProblem,
  serverUrlWarning,
  statusLabel,
  statusTone,
  toneColor,
  type PeerStatus,
  type SyncPeer,
} from "./sync";
import { disconnect, getSyncCases, pairWithServer, SYNC_STATUS_KEY, syncNow, updatePeer, useSyncStatus } from "./syncApi";
import { SyncHubBlocks } from "./SyncHubSection";

const TONE_ICON = {
  ok: <CheckCircleFilled />,
  busy: <SyncOutlined spin />,
  warning: <ExclamationCircleFilled />,
  error: <CloseCircleFilled />,
  neutral: <MinusCircleOutlined />,
};

/** A status word with an icon; colour is never the only signal. */
export function SyncStatusTag({ status }: { status: PeerStatus }) {
  const tone = statusTone(status);
  return (
    <Tag color={toneColor(tone)} icon={TONE_ICON[tone]} style={{ margin: 0 }}>
      {statusLabel(status)}
    </Tag>
  );
}

function ConnectForm() {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [serverUrl, setServerUrl] = useState("");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const urlProblem = serverUrl ? serverUrlProblem(serverUrl) : null;
  const urlWarning = serverUrl && !urlProblem ? serverUrlWarning(serverUrl) : null;
  const pair = useMutation({
    mutationFn: () => pairWithServer({ server_url: serverUrl.trim(), pairing_code: code, device_name: name.trim() }),
    onSuccess: (peer) => {
      queryClient.invalidateQueries({ queryKey: SYNC_STATUS_KEY });
      message.success(`Connected to ${peer.hub_name || peer.server_url}. The first sync has started and runs by itself from now on.`);
    },
  });

  return (
    <div className="settings-block">
      <h2>Connect to a server</h2>
      <p className="settings-lead">
        Connecting sends existing local cases and changes to the server and downloads cases for offline work.
        Disconnecting keeps downloaded data. Use a fresh desktop profile for each separate site. On the server, open
        Settings › Sync and choose <strong>Create pairing code</strong>, then enter it here.
      </p>
      {pair.error && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }} message="Could not connect" description={pair.error.message} />
      )}
      <div className="settings-backup-controls">
        <div>
          <label className="settings-field-label" htmlFor="sync-server-url">Server URL</label>
          <Input
            id="sync-server-url"
            placeholder="Server URL including https:// or http://"
            value={serverUrl}
            status={urlProblem ? "error" : undefined}
            onChange={(e) => setServerUrl(e.target.value)}
          />
          {urlProblem && <div className="settings-proc-meta" role="alert">{urlProblem}</div>}
          {urlWarning && (
            <Alert type="warning" showIcon style={{ marginTop: 8 }} message={urlWarning} />
          )}
        </div>
        <div>
          <label className="settings-field-label" htmlFor="sync-code">One-time pairing code</label>
          <Input
            id="sync-code"
            placeholder="XXXX-XXXX-XXXX"
            autoComplete="off"
            value={code}
            onChange={(e) => setCode(formatPairingCode(e.target.value))}
          />
        </div>
        <div>
          <label className="settings-field-label" htmlFor="sync-name">This computer's name (optional)</label>
          <Input id="sync-name" placeholder="Device name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="settings-actions" style={{ marginTop: 4 }}>
          <Button
            type="primary"
            icon={<LinkOutlined />}
            disabled={!serverUrl.trim() || !!urlProblem || !isPairingCodeComplete(code)}
            loading={pair.isPending}
            onClick={() => pair.mutate()}
          >
            Connect to server
          </Button>
        </div>
      </div>
    </div>
  );
}

function PairedView({ peer }: { peer: SyncPeer }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [lastResult, setLastResult] = useState<string | null>(null);
  const cases = useQuery({ queryKey: ["sync-cases"], queryFn: getSyncCases, retry: false });
  const refresh = () => queryClient.invalidateQueries({ queryKey: SYNC_STATUS_KEY });

  const pull = useMutation({
    mutationFn: syncNow,
    onSuccess: ({ result }) => {
      setLastResult(pullSummary(result));
      refresh();
      queryClient.invalidateQueries({ queryKey: ["proceedings"] });
    },
    onError: (err: Error) => message.error(err.message || "Could not sync."),
  });
  const save = useMutation({
    mutationFn: updatePeer,
    onSuccess: refresh,
    onError: (err: Error) => message.error(err.message || "Could not save the sync choices."),
  });
  const leave = useMutation({
    mutationFn: disconnect,
    onSuccess: () => {
      refresh();
      message.success("Disconnected. Everything already on this computer stays here.");
    },
  });

  function confirmDisconnect() {
    modal.confirm({
      title: "Disconnect from the server?",
      content:
        "This computer stops syncing with the server. Cases and files already downloaded stay on this computer. " +
        "To sync again you will need a new pairing code.",
      okText: "Disconnect",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => leave.mutateAsync(),
    });
  }

  const pairedWarning = serverUrlWarning(peer.server_url);

  return (
    <div className="settings-block">
      <h2>Connected to a server</h2>
      {pairedWarning && (
        <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={pairedWarning} />
      )}
      <PropertyList labelWidth={140}>
        <Prop label="Server">
          {peer.hub_name ? <strong>{peer.hub_name}</strong> : null} <code>{peer.server_url}</code>
        </Prop>
        <Prop label="Status">
          <SyncStatusTag status={peer.status} />
          {peer.status_detail && <div className="settings-proc-meta">{peer.status_detail}</div>}
        </Prop>
        <Prop label="Last synced">
          {lastSyncedLine(peer.last_synced_at, (iso) => formatDateTime(iso))}
          <div className="settings-proc-meta">
            Syncs by itself every 2 minutes. If the server is restarting or being updated, it waits and tries again;
            it stays connected.
          </div>
        </Prop>
        <Prop label="Files">
          <Radio.Group
            value={peer.file_mode}
            disabled={save.isPending}
            onChange={(e) => save.mutate({ file_mode: e.target.value })}
            options={[
              { value: "all", label: "Download all files" },
              { value: "on_demand", label: "Download files when opened" },
            ]}
          />
        </Prop>
        <Prop label="Cases on this computer">
          <Checkbox
            checked={peer.sync_all_cases}
            disabled={save.isPending}
            onChange={(e) => save.mutate({ sync_all_cases: e.target.checked })}
          >
            All cases
          </Checkbox>
          {!peer.sync_all_cases && (
            <Select
              mode="multiple"
              aria-label="Cases to sync"
              style={{ width: "100%", marginTop: 6 }}
              placeholder="Choose cases"
              value={peer.selected_proceeding_uuids}
              loading={cases.isPending}
              onChange={(uuids: string[]) => save.mutate({ selected_proceeding_uuids: uuids })}
              options={(cases.data?.cases ?? []).map((c) => ({ value: c.uuid, label: `${c.code} — ${c.name}` }))}
            />
          )}
          <div className="settings-proc-meta">{casesLine(peer)}</div>
        </Prop>
      </PropertyList>
      <div className="settings-actions">
        <Button type="primary" icon={<SyncOutlined />} loading={pull.isPending} onClick={() => pull.mutate()}>
          Sync now
        </Button>
        <Button danger icon={<DisconnectOutlined />} loading={leave.isPending} onClick={confirmDisconnect}>
          Disconnect
        </Button>
      </div>
      {lastResult && <p className="settings-status-line" role="status">{lastResult}</p>}
    </div>
  );
}

export function SyncCentre() {
  const status = useSyncStatus();
  if (status.isPending) return <Skeleton active paragraph={{ rows: 4 }} />;
  if (status.error || !status.data) {
    return <Alert type="warning" showIcon message="Could not load sync status" description={status.error?.message} />;
  }
  const { peer, replica, edition } = status.data;
  return (
    <>
      {peer ? <PairedView peer={peer} /> : edition !== "server" && <ConnectForm />}
      {replica.role === "hub" && <SyncHubBlocks />}
    </>
  );
}

export function SyncRight() {
  return (
    <PanelSection title="How sync works">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          A desktop connected to a server syncs both ways. It first sends what you changed on this computer (records and
          new files), then receives what changed on the server, so you can keep working offline. Every file is checked
          against its fingerprint (SHA-256) before it is stored.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          If an item was changed both here and on the server since the last sync, the server keeps its version and
          someone there chooses which one to keep. Evidence files are never overwritten.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          Privileged (“not for court”) items stay on the computer that holds them unless their case allows them to sync.
          Sealed items never sync, in either direction.
        </p>
        <p className="settings-note">
          Disconnecting never deletes anything from this computer. The server can remove a computer's access at any
          time.
        </p>
      </div>
    </PanelSection>
  );
}
