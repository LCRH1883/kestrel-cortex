import { CloudDownloadOutlined, ExclamationCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, InputNumber, Select, Skeleton, Switch } from "antd";
import { useEffect, useState } from "react";
import { ApiError, api } from "@caseorg/api-client/api";
import { copyText } from "@caseorg/ui/menus/copy";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { Block, Field, SectionHead, SettingRow, StatusBand } from "./SettingsParts";
import { BackupCheckDialog } from "./BackupCheckDialog";
import { useRestoreStatus } from "./restoreApi";
import { useRestore } from "./RestoreDialog";
import { RestoreResult } from "./RestoreResult";
import { backupMenuItems } from "./settingsMenus";
import type { BackupRecordItem, BackupsOverview } from "./settingsTypes";
import { formatBytes } from "./storage";

const KEY = ["settings-backups"];
const OFTEN = [
  { value: "6h" as const, label: "Every 6 hours" },
  { value: "daily" as const, label: "Every day" },
  { value: "weekly" as const, label: "Every week" },
];

const inside = (b: BackupRecordItem) => (b.include_vault ? "Database, evidence and files" : "Database only");
const files = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;

function ScheduleBlock({ data }: { data: BackupsOverview }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const saved = data.schedule;
  const [enabled, setEnabled] = useState(saved.enabled);
  const [often, setOften] = useState(saved.frequency);
  const [keep, setKeep] = useState(saved.retention_count);
  const [dir, setDir] = useState(saved.backup_dir || "");
  useEffect(() => {
    setEnabled(saved.enabled);
    setOften(saved.frequency);
    setKeep(saved.retention_count);
    setDir(saved.backup_dir || "");
  }, [saved]);

  const save = useMutation({
    mutationFn: () =>
      api<BackupsOverview>("settings/backups/schedule", {
        method: "PATCH",
        body: JSON.stringify({ enabled, frequency: often, retention_count: keep, backup_dir: dir.trim() }),
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(KEY, res);
      message.success(
        res.schedule.enabled
          ? `Backup settings saved (keeping last ${res.schedule.retention_count}).`
          : `Backup settings saved (automatic backups off, keeping last ${res.schedule.retention_count}).`,
      );
    },
    onError: (err: Error) => message.error(err.message || "Could not save backup settings."),
  });

  return (
    <Block title="Schedule" action={<Button loading={save.isPending} onClick={() => save.mutate()}>Save schedule</Button>}>
      <SettingRow
        htmlFor="backup-automatic"
        label="Automatic backups"
        hint={
          saved.enabled
            ? `On. ${OFTEN.find((o) => o.value === saved.frequency)?.label}, keeping the last ${saved.retention_count}.${saved.next_run ? ` Next: ${formatDateTime(saved.next_run)}.` : ""}`
            : "Off. A backup is made only when you press Back up now."
        }
      >
        <span className="set-switch-word">{enabled ? "On" : "Off"}</span>
        <Switch id="backup-automatic" checked={enabled} onChange={setEnabled} aria-label="Enable automatic backups" />
      </SettingRow>
      <div className="set-fields set-gap">
        <Field label="How often" htmlFor="backup-often">
          <Select id="backup-often" value={often} onChange={setOften} options={OFTEN} />
        </Field>
        <Field label="Backups to keep" htmlFor="backup-keep">
          <InputNumber id="backup-keep" min={1} max={2} precision={0} value={keep} onChange={(v) => setKeep(v === 2 ? 2 : 1)} />
        </Field>
        <Field label="Backup folder" htmlFor="backup-dir-input" wide>
          <Input id="backup-dir-input" value={dir} onChange={(e) => setDir(e.target.value)} placeholder={data.default_storage_dir} />
        </Field>
      </div>
      <p className="settings-note set-gap">
        Leave the folder blank for <code>{data.default_storage_dir}</code>.
        {data.free_gb !== null && <> {data.free_gb} GB free in <code>{data.storage_dir}</code>.</>}
      </p>
    </Block>
  );
}

const started = (b: BackupRecordItem) =>
  b.trigger === "before_restore" ? "Before a restore" : b.trigger === "scheduled" ? "By itself" : b.created_by ? `By ${b.created_by}` : "By hand";

function SavedBackups({ data, onRestore }: { data: BackupsOverview; onRestore?: (b: BackupRecordItem) => void }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const rowMenu = useContextMenuAt();
  const [checking, setChecking] = useState<BackupRecordItem | null>(null);
  const soleCopy = (err: unknown) => err instanceof ApiError && err.status === 409 && err.data?.code === "sole_drive_backup";
  const remove = useMutation({
    mutationFn: ({ id, force }: { id: number; force?: boolean }) =>
      api<BackupsOverview>(`settings/backups/${id}${force ? "?force=1" : ""}`, { method: "DELETE" }),
    onSuccess: (res) => {
      queryClient.setQueryData(KEY, res);
      message.success("Backup deleted.");
    },
    onError: (err: Error) => {
      if (!soleCopy(err)) message.error(err.message || "Could not delete backup.");
    },
  });

  function confirmDelete(rec: BackupRecordItem) {
    modal.confirm({
      title: "Delete this backup?",
      icon: <ExclamationCircleOutlined />,
      content: `${rec.filename} (${formatBytes(rec.size_bytes)}) is deleted from this computer for good.`,
      okText: "Delete backup",
      okType: "danger",
      cancelText: "Cancel",
      onOk: async () => {
        try {
          await remove.mutateAsync({ id: rec.id });
        } catch (err) {
          if (!soleCopy(err)) return;
          modal.confirm({
            title: "This is the only backup for files on a drive",
            icon: <ExclamationCircleOutlined />,
            content: (
              <>
                <p>{(err as Error).message}</p>
                <p>
                  Connect the drive and run a new backup first so another verified copy exists, or delete this backup
                  anyway.
                </p>
              </>
            ),
            okText: "Delete anyway",
            okType: "danger",
            cancelText: "Keep backup",
            onOk: () => remove.mutateAsync({ id: rec.id, force: true }),
          });
        }
      },
    });
  }

  const items = (b: BackupRecordItem) =>
    backupMenuItems(b, {
      check: () => setChecking(b),
      restore: onRestore && (() => onRestore(b)),
      remove: () => confirmDelete(b),
      copy: (text, what) => copyText(message, text, what),
      busy: remove.isPending,
    });

  if (data.backups.length === 0) return <Block title="Saved backups" hint="No backups created yet." />;
  return (
    <Block
      title="Saved backups"
      action={<span className="settings-proc-meta">{data.backups.length} {data.backups.length === 1 ? "backup" : "backups"}</span>}
    >
      <table className="set-table" aria-label="Saved backup snapshots">
        <thead>
          <tr>
            <th>Made</th>
            <th>Started</th>
            <th>What is inside</th>
            <th>Size</th>
            <th>State</th>
            <th className="set-table-more"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {data.backups.map((b) => (
            <tr key={b.id} {...rowMenu.bind(() => items(b))}>
              <td className="num" title={b.stamp}>{formatDateTime(b.created_at)}</td>
              <td>{started(b)}</td>
              <td>
                {inside(b)}
                {b.sha256 && <span className="settings-note" title={b.sha256}>SHA-256 {b.sha256.slice(0, 12)}…</span>}
                {b.detail && <span className="settings-note">{b.detail}</span>}
              </td>
              <td className="num">{b.size_bytes > 0 ? formatBytes(b.size_bytes) : "—"}</td>
              <td>
                <StatusChip tone={b.status !== "ok" ? "bad" : b.detail || !b.available ? "warn" : "ok"}>
                  {b.status !== "ok" ? "Failed" : !b.available ? "File missing" : "Complete"}
                </StatusChip>
              </td>
              <td className="set-table-more"><MoreMenu label={`More actions for the backup ${b.stamp}`} items={items(b)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {rowMenu.menu}
      <BackupCheckDialog backup={checking} onClose={() => setChecking(null)} />
    </Block>
  );
}

const how = (offered: boolean) => (
  <>
    <p>
      Every backup holds the database, the main evidence store and the files on all connected evidence drives, in one{" "}
      <code>.tar.gz</code> file: <code>db.dump</code> (PostgreSQL custom-format dump), <code>vault.tar</code> (all evidence
      and files) and <code>manifest.json</code> with SHA-256 checksums.
    </p>
    <p>
      Backups beyond the number you keep are removed by themselves, except one that is the only checked copy of files on a
      drive. Deleting that one asks you again. If a drive is disconnected during a backup, the backup says so.
    </p>
    <p>
      Your <code>.env</code> secrets file is never included. Keep downloaded backups on encrypted storage, with a copy away
      from this computer.
    </p>
    <p>
      Check this backup, in a backup’s menu, reads it to the end and says whether it is good.
    </p>
    {offered ? (
      <p>
        Restore…, in the same menu, goes back to it. It first shows what would change and asks you to type a word. A safety
        backup is made before anything is changed, and evidence files are only ever added.
      </p>
    ) : (
      <p>
        To go back to one, whoever runs the app uses <code>python manage.py restore &lt;file&gt; --yes --force</code>.
      </p>
    )}
    <p>
      In Docker, <code>/backups</code> is the folder named by <code>BACKUP_HOST_DIR</code> in <code>.env</code> (
      <code>./backups</code> if not set). Set <code>BACKUP_HOST_DIR=/Volumes/YourDisk/cortex-backups</code> to write straight
      to another disk.
    </p>
  </>
);

/** Settings › Backups: the last backup, the schedule, and the saved ones. */
export function BackupsCentre({ data, isPending }: { data?: BackupsOverview; isPending: boolean }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const status = useRestoreStatus().data;
  const restore = useRestore();
  const run = useMutation({
    mutationFn: () => api<{ backup: BackupRecordItem; overview: BackupsOverview }>("settings/backups/run", { method: "POST" }),
    onSuccess: ({ backup, overview }) => {
      queryClient.setQueryData(KEY, overview);
      const made = `Backup created (${formatBytes(backup.size_bytes)}).`;
      if (backup.detail) message.warning(`${made} ${backup.detail}`);
      else message.success(made);
    },
    onError: (err: Error) => message.error(err.message || "Backup failed."),
  });

  const last = data?.backups[0];
  const withFiles = data?.drives.filter((d) => d.blob_count > 0) ?? [];
  const away = withFiles.filter((d) => d.status === "offline");
  const connected = withFiles.filter((d) => d.status !== "offline");
  return (
    <>
      <SectionHead title="Backups" lead="Keep a second copy of everything." how={how(!!status?.offered)} />
      {isPending ? (
        <Skeleton active paragraph={{ rows: 4 }} />
      ) : !data ? (
        <StatusBand tone="warn" title="Could not load backup settings." role="alert" />
      ) : (
        <>
          <StatusBand
            tone={!last ? "warn" : last.status === "ok" ? "ok" : "bad"}
            title={last ? `${last.status === "ok" ? "Last backup" : "Last backup failed"}: ${formatDateTime(last.created_at)}` : "No backup yet"}
            actions={
              <Button type="primary" icon={<CloudDownloadOutlined />} loading={run.isPending} onClick={() => run.mutate()}>
                Back up now
              </Button>
            }
          >
            {last ? `${inside(last)}${last.size_bytes > 0 ? `, ${formatBytes(last.size_bytes)}` : ""}.` : "Make one now, then turn on a schedule."}
          </StatusBand>
          <RestoreResult status={status} backups={data.backups} onUndo={restore.open} />
          {away.length > 0 && (
            <StatusBand tone="warn" role="note" title={`Disconnected evidence ${away.length === 1 ? "drive" : "drives"} will not be copied`}>
              {away.map((d) => `${d.label} (${files(d.blob_count)})`).join(", ")}. Connect {away.length === 1 ? "it" : "them"}{" "}
              before backing up to include those files.
            </StatusBand>
          )}
          {connected.length > 0 && (
            <p className="settings-note set-gap">
              Also included: {connected.map((d) => `${d.label} (${files(d.blob_count)}, ${formatBytes(d.blob_bytes)})`).join(", ")}.
            </p>
          )}
          <ScheduleBlock data={data} />
          <SavedBackups data={data} onRestore={status?.offered ? restore.open : undefined} />
          {restore.dialog}
        </>
      )}
    </>
  );
}
