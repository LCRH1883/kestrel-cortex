import { CheckCircleFilled, CopyOutlined, KeyOutlined, StopOutlined, WarningFilled } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Switch } from "antd";
import { useState } from "react";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  canCreatePairingCode,
  conflictLine,
  deviceLine,
  fieldValue,
  type ConflictChoice,
  type NewPairingCode,
  type SyncCase,
  type SyncConflict,
} from "./sync";
import {
  createPairingCode,
  getConflicts,
  getDevices,
  getSyncCases,
  resolveConflict,
  revokeDevice,
  setCasePolicy,
} from "./syncApi";

function PairedDevices() {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [trusted, setTrusted] = useState(false);
  const [issued, setIssued] = useState<NewPairingCode | null>(null);
  const devices = useQuery({ queryKey: ["sync-devices"], queryFn: getDevices, retry: false });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["sync-devices"] });

  const create = useMutation({
    mutationFn: () => createPairingCode(name.trim(), trusted),
    onSuccess: (code) => {
      setIssued(code);
      setTrusted(false);
      setName("");
      refresh();
    },
    onError: (err: Error) => {
      refresh();
      message.error(err.message || "Could not create a pairing code.");
    },
  });
  const revoke = useMutation({
    mutationFn: revokeDevice,
    onSuccess: (d) => {
      refresh();
      message.success(`${d.name} can no longer sync.`);
    },
  });

  if (devices.isError) return null; // staff only
  const list = devices.data?.devices ?? [];

  return (
    <div className="settings-block">
      <h2>Paired devices</h2>
      <p className="settings-lead">
        Each desktop syncs under the account that creates its code. Enter the code in Settings › Sync
        on that desktop within 15 minutes. Anyone with access to this site can open its cases.
        Use a separate site and desktop profile for people who need different case access.
      </p>
      {devices.data && devices.data.shared_site !== false && (
        <Checkbox checked={trusted} onChange={(event) => setTrusted(event.target.checked)} disabled={create.isPending}>
          Everyone using this desktop is authorized to access this site’s cases.
        </Checkbox>
      )}
      <div className="settings-control-row" style={{ marginBottom: 12 }}>
        <Input
          aria-label="Device name (optional)"
          placeholder="Device name (optional)"
          style={{ maxWidth: 260 }}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button
          type="primary"
          icon={<KeyOutlined />}
          loading={create.isPending}
          disabled={!devices.data || !canCreatePairingCode(devices.data.shared_site, trusted)}
          onClick={() => create.mutate()}
        >
          Create pairing code
        </Button>
      </div>
      {issued && (
        <Alert
          type="success"
          showIcon
          closable
          onClose={() => setIssued(null)}
          style={{ marginBottom: 12 }}
          message="Type this code on the desktop. It is shown once."
          description={
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
              <code style={{ fontSize: 16, letterSpacing: 1 }}>{issued.code}</code>
              <Button size="small" icon={<CopyOutlined />} onClick={() => sharedCopy(message, issued.code, "Pairing code")}>
                Copy
              </Button>
              <span className="settings-proc-meta">Expires {formatDateTime(issued.expires_at)}</span>
            </div>
          }
        />
      )}
      {list.length === 0 ? (
        <p className="settings-proc-meta">No desktops paired yet.</p>
      ) : (
        <ul className="settings-proc-list" aria-label="Paired devices">
          {list.map((d) => (
            <li key={d.id} className="settings-backup-row">
              <div className="settings-backup-main">
                <div>
                  <strong>{d.name}</strong>{" "}
                  <span className="settings-proc-meta">
                    <code>{d.token_prefix}…</code> · {d.user} · cursor {d.last_cursor}
                  </span>
                </div>
                <span className="settings-proc-meta">
                  {d.active ? (
                    <>
                      <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 4 }} />
                      Active
                    </>
                  ) : (
                    <>
                      <StopOutlined style={{ marginRight: 4 }} />
                      {d.revoked_at ? "Revoked" : "Account inactive"}
                    </>
                  )}
                  {" · "}
                  {deviceLine(d, (iso) => formatDateTime(iso))}
                </span>
              </div>
              <div className="settings-backup-actions">
                {!d.revoked_at && (
                  <Button
                    size="small"
                    danger
                    type="text"
                    icon={<StopOutlined />}
                    onClick={() =>
                      modal.confirm({
                        title: `Remove ${d.name}'s access?`,
                        content: "It can no longer sync. What it already downloaded stays on that computer.",
                        okText: "Revoke",
                        okType: "danger",
                        onOk: () => revoke.mutateAsync(d.id),
                      })
                    }
                  >
                    Revoke
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CaseRules() {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const cases = useQuery({ queryKey: ["sync-cases"], queryFn: getSyncCases, retry: false });
  const save = useMutation({
    mutationFn: ({ c, change }: { c: SyncCase; change: Partial<SyncCase> }) => setCasePolicy(c.uuid, change),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sync-cases"] }),
    onError: (err: Error) => message.error(err.message || "Could not save the rule."),
  });
  if (cases.isError) return null; // staff only
  const list = cases.data?.cases ?? [];

  return (
    <div className="settings-block">
      <h2>Per-case sync rules</h2>
      <p className="settings-lead">
        Privileged (“not for court”) items stay on this computer by default. Sealed items never sync, whatever these
        switches say.
      </p>
      {list.length === 0 ? (
        <p className="settings-proc-meta">No cases yet.</p>
      ) : (
        <ul className="settings-proc-list" aria-label="Per-case sync rules">
          {list.map((c) => (
            <li key={c.uuid} className="settings-backup-row">
              <div className="settings-backup-main">
                <strong>
                  {c.code} — {c.name}
                </strong>
              </div>
              <div className="settings-backup-actions" style={{ gap: 16 }}>
                <label>
                  <Switch
                    size="small"
                    checked={c.keep_local_only}
                    onChange={(v) => save.mutate({ c, change: { keep_local_only: v } })}
                  />{" "}
                  Keep on this computer only
                </label>
                <label>
                  <Switch
                    size="small"
                    checked={c.allow_privileged_sync}
                    onChange={(v) => save.mutate({ c, change: { allow_privileged_sync: v } })}
                  />{" "}
                  Allow privileged (“not for court”) items
                </label>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ConflictRow({ c, onChoose, busy }: { c: SyncConflict; onChoose: (choice: ConflictChoice) => void; busy: boolean }) {
  const fields = c.op === "D" ? [] : c.changed_fields;
  const deletedOnServer = c.op === "U" && Object.keys(c.server_fields || {}).length === 0;
  return (
    <li className="settings-backup-row" style={{ alignItems: "flex-start" }}>
      <div className="settings-backup-main">
        <div>
          <WarningFilled style={{ color: "var(--warning, #b35900)", marginRight: 6 }} aria-hidden />
          <strong>{c.model_name}</strong> <span className="settings-proc-meta">· {formatDateTime(c.created_at)}</span>
        </div>
        <span className="settings-proc-meta">{conflictLine(c)}</span>
        {fields.length > 0 && (
          <table className="settings-proc-meta" style={{ marginTop: 6, borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={{ textAlign: "left", paddingRight: 12 }}>Field</th>
                <th style={{ textAlign: "left", paddingRight: 12 }}>On the server</th>
                <th style={{ textAlign: "left" }}>On the desktop</th>
              </tr>
            </thead>
            <tbody>
              {fields.map((f) => (
                <tr key={f}>
                  <td style={{ paddingRight: 12 }}>{f.replace(/_/g, " ")}</td>
                  <td style={{ paddingRight: 12 }}>{deletedOnServer ? "(deleted on server)" : fieldValue(c.server_fields[f])}</td>
                  <td>{fieldValue(c.desktop_fields[f])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="settings-backup-actions" style={{ gap: 8 }}>
        <Button size="small" disabled={busy} onClick={() => onChoose("keep_server")}>
          Keep server version
        </Button>
        <Button size="small" disabled={busy} onClick={() => onChoose("apply_desktop")}>
          {c.op === "D" ? "Delete as on the desktop" : "Use desktop version"}
        </Button>
      </div>
    </li>
  );
}

function SyncConflicts() {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const conflicts = useQuery({ queryKey: ["sync-conflicts"], queryFn: getConflicts, retry: false });
  const resolve = useMutation({
    mutationFn: ({ id, choice }: { id: number; choice: ConflictChoice }) => resolveConflict(id, choice),
    onSuccess: (c) => {
      queryClient.invalidateQueries({ queryKey: ["sync-conflicts"] });
      message.success(c.status === "keep_server" ? "Kept the server version." : "Used the desktop version.");
    },
    onError: (err: Error) => message.error(err.message || "Could not resolve the conflict."),
  });
  const list = conflicts.data?.conflicts ?? [];
  if (conflicts.isError || list.length === 0) return null; // staff only; shown only when something waits

  return (
    <div className="settings-block">
      <h2>Sync conflicts</h2>
      <p className="settings-lead">
        A desktop sent changes to items that were also changed here since it last synced. This server kept its own
        version. Choose which version to keep; the choice reaches every desktop on its next sync.
      </p>
      <ul className="settings-proc-list" aria-label="Sync conflicts">
        {list.map((c) => (
          <ConflictRow key={c.id} c={c} busy={resolve.isPending} onChoose={(choice) => resolve.mutate({ id: c.id, choice })} />
        ))}
      </ul>
    </div>
  );
}

/** What this copy shares with paired desktops (shown when this copy is a hub). */
export function SyncHubBlocks() {
  return (
    <>
      <SyncConflicts />
      <PairedDevices />
      <CaseRules />
    </>
  );
}
