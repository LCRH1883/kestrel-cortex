import { CopyOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input } from "antd";
import { useState } from "react";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  canCreatePairingCode,
  deviceLine,
  type NewPairingCode,
  type SyncCase,
} from "./sync";
import {
  createPairingCode,
  getDevices,
  getSyncCases,
  revokeDevice,
  setCasePolicy,
} from "./syncApi";
import { Block, SettingRow } from "./SettingsParts";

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
    <Block
      title="Paired computers"
      hint="Create a code here and enter it in Settings › Sync on the other computer within 15 minutes."
    >
      <p className="settings-note">
        Each computer syncs under the account that creates its code. Anyone with access to this site can open its cases: use a
        separate site and desktop profile for people who need different case access.
      </p>
      {devices.data && devices.data.shared_site !== false && (
        <Checkbox className="set-gap" checked={trusted} onChange={(event) => setTrusted(event.target.checked)} disabled={create.isPending}>
          Everyone using this desktop is authorized to access this site’s cases.
        </Checkbox>
      )}
      <div className="settings-actions">
        <Input
          aria-label="Device name (optional)"
          placeholder="Device name (optional)"
          className="set-device-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button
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
          title="Type this code on the desktop. It is shown once."
          description={
            <div className="set-inline">
              <code className="set-code">{issued.code}</code>
              <Button size="small" icon={<CopyOutlined />} onClick={() => sharedCopy(message, issued.code, "Pairing code")}>
                Copy
              </Button>
              <span className="settings-proc-meta">Expires {formatDateTime(issued.expires_at)}</span>
            </div>
          }
        />
      )}
      {list.length === 0 ? (
        <p className="settings-proc-meta set-gap">No computers paired yet.</p>
      ) : (
        <ul className="settings-proc-list" aria-label="Paired devices">
          {list.map((d) => (
            <li key={d.id} className="settings-backup-row">
              <div className="settings-backup-main">
                <span className="set-name">
                  <strong>{d.name}</strong>
                  <StatusChip tone={d.active ? "ok" : "neutral"}>
                    {d.active ? "Active" : d.revoked_at ? "Revoked" : "Account inactive"}
                  </StatusChip>
                </span>
                <span className="settings-proc-meta">
                  {deviceLine(d, (iso) => formatDateTime(iso))} · {d.user} · <code>{d.token_prefix}…</code> · cursor {d.last_cursor}
                </span>
              </div>
              {!d.revoked_at && (
                <MoreMenu
                  label={`More actions for ${d.name}`}
                  items={[
                    {
                      key: "revoke",
                      label: "Revoke…",
                      danger: true,
                      onSelect: () =>
                        void modal.confirm({
                          title: `Remove ${d.name}'s access?`,
                          content: "It can no longer sync. What it already downloaded stays on that computer.",
                          okText: "Revoke",
                          okType: "danger",
                          onOk: () => revoke.mutateAsync(d.id),
                        }),
                    },
                  ]}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </Block>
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
    <Block
      title="Rules for each case"
      hint="Items marked not for court stay on this computer unless you allow them. Sealed items never sync."
    >
      {list.length === 0 && <p className="settings-proc-meta">No cases yet.</p>}
      {list.map((c) => (
        <SettingRow key={c.uuid} label={`${c.code} · ${c.name}`}>
          <Checkbox checked={c.keep_local_only} onChange={(e) => save.mutate({ c, change: { keep_local_only: e.target.checked } })}>
            Keep on this computer only
          </Checkbox>
          <Checkbox
            checked={c.allow_privileged_sync}
            onChange={(e) => save.mutate({ c, change: { allow_privileged_sync: e.target.checked } })}
          >
            Allow items not for court
          </Checkbox>
        </SettingRow>
      ))}
    </Block>
  );
}

/** What this copy shares with paired desktops (shown when this copy is a hub). */
export function SyncHubBlocks() {
  return (
    <>
      <PairedDevices />
      <CaseRules />
    </>
  );
}
