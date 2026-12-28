import { LinkOutlined, SyncOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Radio, Select, Skeleton } from "antd";
import { useState } from "react";
import { StatusChip } from "@caseorg/ui/shell/parts";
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
  type PeerStatus,
  type SyncPeer,
} from "./sync";
import {
  disconnect, getSyncCases, pairWithServer, rejoinServer, resumeSync, SYNC_STATUS_KEY, syncNow, updatePeer, useSyncStatus,
} from "./syncApi";
import { pauseLine, waitingKinds, waitingLine, type SyncWaiting } from "./syncPause";
import { SyncPauseDialog } from "./SyncPauseDialog";
import { SyncConflictsBlock } from "./SyncConflicts";
import { SyncHubBlocks } from "./SyncHubSection";
import { Block, SectionHead, SettingRow, StatusBand } from "./SettingsParts";

const BAND = { ok: "ok", busy: "info", warning: "warn", error: "bad", neutral: "info" } as const;

/** A status word with a mark; colour is never the only signal. */
export function SyncStatusTag({ status }: { status: PeerStatus }) {
  return <StatusChip tone={BAND[statusTone(status)]}>{statusLabel(status)}</StatusChip>;
}

/** `again`: this copy was restored or copied, so the server no longer knows it. */
function ConnectForm({ again }: { again?: SyncPeer }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [serverUrl, setServerUrl] = useState(again?.server_url ?? "");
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
    <Block
      title={again ? "Pair again" : "Connect to a server"}
      hint="On the server, open Settings › Sync and choose Create pairing code, then enter it here."
    >
      <p className="settings-note">
        {again
          ? "Sync then goes on from where this copy was, and brings back what changed on the server since. Afterwards, remove this computer’s earlier entry on the server."
          : "Connecting sends the cases and changes on this computer to the server, and downloads its cases for work offline. Use a fresh desktop profile for each separate site."}
      </p>
      {pair.error && (
        <Alert type="error" showIcon title="Could not connect" description={pair.error.message} />
      )}
      <div className="settings-backup-controls set-gap">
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
            <Alert type="warning" showIcon title={urlWarning} />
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
        <div className="settings-actions">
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
    </Block>
  );
}

/** Sync paused by a person: until when, what waits, and Resume. */
function PausedBand({ peer, waiting }: { peer: SyncPeer; waiting?: SyncWaiting | null }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const resume = useMutation({
    mutationFn: resumeSync,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: SYNC_STATUS_KEY });
      message.success("Sync has resumed. Your changes go to the server first.");
    },
    onError: (err: Error) => message.error(err.message || "Could not resume sync."),
  });
  if (!peer.pause) return null;
  const kinds = waitingKinds(waiting);
  return (
    <StatusBand
      tone="warn"
      role="status"
      title={pauseLine(peer.pause, (iso) => formatDateTime(iso))}
      actions={<Button type="primary" icon={<SyncOutlined />} loading={resume.isPending} onClick={() => resume.mutate()}>Resume</Button>}
    >
      {[waitingLine(waiting) + (kinds ? ` (${kinds})` : ""), lastSyncedLine(peer.last_synced_at, (iso) => formatDateTime(iso))]
        .filter(Boolean).map((line) => `${line}.`).join(" ")}
    </StatusBand>
  );
}

function PairedView({ peer, waiting }: { peer: SyncPeer; waiting?: SyncWaiting | null }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [lastResult, setLastResult] = useState<string | null>(null);
  const [pausing, setPausing] = useState(false);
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

  const rejoin = useMutation({
    mutationFn: rejoinServer,
    onSuccess: () => {
      refresh();
      message.success("Sync has started again. It sends back what the server is missing, then receives what is new.");
    },
    onError: (err: Error) => message.error(err.message || "Could not start. Nothing was changed."),
  });

  function confirmRejoin() {
    modal.confirm({
      title: "Compare with the restored server?",
      content: (
        <>
          <p>
            This computer sends the server what it is missing, then receives everything new. Nothing on this computer is
            deleted. It can take a while.
          </p>
          <p>
            What was changed on both sides is listed on the server under sync conflicts, for someone to choose. Something
            deleted since the backup may come back; delete it again if you do not need it.
          </p>
          <p>If the server was restored to remove something on purpose, ask its operator first: this can bring it back.</p>
        </>
      ),
      okText: "Compare and continue",
      cancelText: "Cancel",
      onOk: () => rejoin.mutateAsync().catch(() => undefined),
    });
  }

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
    <>
      {peer.pause ? <PausedBand peer={peer} waiting={waiting} /> : <StatusBand
        tone={BAND[statusTone(peer.status)]}
        title={`${statusLabel(peer.status)} · ${lastSyncedLine(peer.last_synced_at, (iso) => formatDateTime(iso))}`}
        actions={peer.status === "server_restored" ? (
          <Button type="primary" icon={<SyncOutlined />} loading={rejoin.isPending} onClick={confirmRejoin}>
            Compare and continue…
          </Button>
        ) : peer.token_prefix === "" ? undefined : (
          <>
            <Button onClick={() => setPausing(true)}>Pause sync…</Button>
            <Button type="primary" icon={<SyncOutlined />} loading={pull.isPending} onClick={() => pull.mutate()}>
              Sync now
            </Button>
          </>
        )}
      >
        {peer.status_detail || "Syncs by itself every 2 minutes. If the server is restarting, it waits and tries again."}
      </StatusBand>}
      {peer.token_prefix === "" && <ConnectForm again={peer} />}
      <SyncPauseDialog open={pausing} onClose={() => setPausing(false)} />
      {!peer.pause && lastResult && <p className="settings-note set-gap" role="status">{lastResult}</p>}
      {pairedWarning && <Alert type="warning" showIcon title={pairedWarning} />}
      <Block title="This computer">
        <SettingRow label="Files">
          <Radio.Group
            className="set-radios"
            aria-label="Files"
            value={peer.file_mode}
            disabled={save.isPending}
            onChange={(e) => save.mutate({ file_mode: e.target.value })}
            options={[
              { value: "all", label: "Download all files" },
              { value: "on_demand", label: "Download files when opened" },
            ]}
          />
        </SettingRow>
        <SettingRow label="Cases on this computer" hint={casesLine(peer)}>
          <Checkbox
            checked={peer.sync_all_cases}
            disabled={save.isPending}
            onChange={(e) => save.mutate({ sync_all_cases: e.target.checked })}
          >
            All cases
          </Checkbox>
        </SettingRow>
        {!peer.sync_all_cases && (
          <Select
            mode="multiple"
            aria-label="Cases to sync"
            className="set-languages"
            placeholder="Choose cases"
            value={peer.selected_proceeding_uuids}
            loading={cases.isPending}
            onChange={(uuids: string[]) => save.mutate({ selected_proceeding_uuids: uuids })}
            options={(cases.data?.cases ?? []).map((c) => ({ value: c.uuid, label: `${c.code} · ${c.name}` }))}
          />
        )}
      </Block>
      <Block
        title="Office server"
        hint={<>{peer.hub_name ? <strong>{peer.hub_name} </strong> : null}<code>{peer.server_url}</code></>}
        action={<Button danger loading={leave.isPending} onClick={confirmDisconnect}>Disconnect</Button>}
      />
    </>
  );
}

export function SyncCentre() {
  const status = useSyncStatus();
  const head = <SectionHead title="Sync" lead="Keeps this computer and the office server the same." how={<SyncHow />} />;
  if (status.isPending) return <>{head}<Skeleton active paragraph={{ rows: 4 }} /></>;
  if (status.error || !status.data) {
    return <>{head}<Alert type="warning" showIcon title="Could not load sync status" description={status.error?.message} /></>;
  }
  const { peer, replica, edition } = status.data;
  const hub = replica.role === "hub";
  return (
    <>
      {head}
      {/* A choice that waits for you comes before everything else. */}
      <SyncConflictsBlock />
      {peer ? <PairedView peer={peer} waiting={status.data.waiting} /> : edition !== "server" && <ConnectForm />}
      {hub && <SyncHubBlocks />}
    </>
  );
}

function SyncHow() {
  return (
    <>
        <p>
          A desktop connected to a server syncs both ways. It first sends what you changed on this computer (records and
          new files), then receives what changed on the server, so you can keep working offline. Every file is checked
          against its fingerprint (SHA-256) before it is stored.
        </p>
        <p>
          If an item was changed both here and on the server since the last sync, the server keeps its version and
          someone there chooses which one to keep. Evidence files are never overwritten.
        </p>
        <p>
          Privileged (“not for court”) items stay on the computer that holds them unless their case allows them to sync.
          Sealed items never sync, in either direction.
        </p>
        <p>
          Pausing keeps this computer connected and sends nothing until you resume or the pause ends. Updates can still be
          installed. New files use the numbers already reserved here; when those run out they get a longer number, and keep it.
        </p>
        <p>
          Disconnecting never deletes anything from this computer. The server can remove a computer's access at any
          time.
        </p>
      </>
  );
}
