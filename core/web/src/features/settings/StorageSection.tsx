import { ExclamationCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Input, InputNumber, Progress, Select, Skeleton } from "antd";
import { useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  driveStateHelp,
  formatBytes,
  holdsLine,
  jobIsActive,
  jobLine,
  previewLine,
  spaceLine,
  type DriveDto,
  type MoveJobDto,
  type MovePreview,
  type StorageItem,
  type StorageOverview,
} from "./storage";
import { Block, Field, SectionHead, SettingRow } from "./SettingsParts";

const KEY = ["settings-storage"];
const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export function useStorageOverview(enabled: boolean) {
  return useQuery({
    queryKey: KEY,
    queryFn: () => api<StorageOverview>("settings/storage"),
    enabled,
    // While a move runs, keep its progress fresh.
    refetchInterval: (q) => (q.state.data?.jobs.some(jobIsActive) ? 3000 : false),
  });
}

function DriveState({ drive }: { drive: DriveDto }) {
  return <StatusChip tone={drive.status === "online" ? "ok" : "warn"}>{drive.status_label}</StatusChip>;
}

/** How full a drive is; nothing when its size is not known. */
function UsedBar({ free, total }: { free: number | null; total: number | null }) {
  if (free === null || !total) return null;
  const used = Math.min(100, Math.max(0, Math.round(100 * (1 - free / total))));
  return (
    <span className="set-used">
      <Progress percent={used} showInfo={false} size="small" aria-label={`${used}% used`} />
      <span className="settings-proc-meta num">{used}% used</span>
    </span>
  );
}

function Drives({ data }: { data: StorageOverview }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [label, setLabel] = useState("");
  const [path, setPath] = useState("");
  const [adding, setAdding] = useState(false);
  const done = (text: string) => (res: StorageOverview) => {
    queryClient.setQueryData(KEY, res);
    message.success(text);
  };
  const failed = (err: Error) => message.error(err.message || "That did not work.");
  const add = useMutation({
    mutationFn: () => post<StorageOverview>("settings/storage/drives", { label: label.trim(), path: path.trim() }),
    onSuccess: (res) => {
      done("Drive added.")(res);
      setLabel("");
      setPath("");
      setAdding(false);
    },
    onError: failed,
  });
  const find = useMutation({
    mutationFn: () => post<StorageOverview>("settings/storage/find"),
    onSuccess: done("Looked for every drive again."),
    onError: failed,
  });
  const forget = useMutation({
    mutationFn: (id: number) => api<StorageOverview>(`settings/storage/drives/${id}`, { method: "DELETE" }),
    onSuccess: done("Drive removed from the list."),
    onError: failed,
  });

  return (
    <Block
      title="Evidence drives"
      hint="Large evidence can live on an external drive. It is found again when its path or drive letter changes."
      action={
        <>
          <Button type="text" loading={find.isPending} disabled={data.drives.length === 0} onClick={() => find.mutate()}>
            Find drives again
          </Button>
          <Button aria-expanded={adding} onClick={() => setAdding(!adding)}>Add a drive</Button>
        </>
      }
    >
      {adding && (
        <div className="settings-backup-controls set-inset">
          <Field label="Name for the drive" htmlFor="drive-name">
            <Input id="drive-name" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Storage label" maxLength={80} />
          </Field>
          <Field label="Folder on the drive (absolute path)" htmlFor="drive-folder">
            <Input id="drive-folder" value={path} onChange={(e) => setPath(e.target.value)} placeholder="Absolute path to the storage folder" />
          </Field>
          <p className="settings-note">
            The folder is created if needed and a write test is made. In Docker, use the path inside the container.
          </p>
          <div className="settings-actions">
            <Button type="primary" loading={add.isPending} disabled={!label.trim() || !path.trim()} onClick={() => add.mutate()}>
              Add drive
            </Button>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
          </div>
        </div>
      )}
      {data.drives.length === 0 && <p className="settings-proc-meta">No drives added. All evidence is in the main store.</p>}
      {data.drives.map((d) => (
        <SettingRow
          key={d.id}
          label={<span className="set-name">{d.label} <DriveState drive={d} /></span>}
          hint={
            <>
              {holdsLine(d.blob_count, d.blob_bytes)} · {spaceLine(d.free_bytes, d.total_bytes, d.status !== "offline")} ·{" "}
              {d.last_verified_at
                ? `checked ${formatDateTime(d.last_verified_at)}: ${d.last_verified_ok ? "all files intact" : "problems found"}`
                : "not checked yet"}
              <br />
              {driveStateHelp(d)} <code>{d.mount_path}</code>
            </>
          }
        >
          {d.status !== "offline" && <UsedBar free={d.free_bytes} total={d.total_bytes} />}
          <MoreMenu
            label={`More actions for ${d.label}`}
            items={[
              {
                key: "forget",
                label: "Remove from list",
                disabled: d.blob_count > 0 || forget.isPending,
                reason: d.blob_count > 0 ? "Move its files back to the main vault first" : "Busy",
                onSelect: () =>
                  void modal.confirm({
                    title: `Remove drive “${d.label}” from the list?`,
                    content: "It holds no evidence. Nothing on the drive is deleted.",
                    okText: "Remove from list",
                    onOk: () => forget.mutateAsync(d.id),
                  }),
              },
            ]}
          />
        </SettingRow>
      ))}
    </Block>
  );
}

function MoveEvidence({ data }: { data: StorageOverview }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<number | "main" | undefined>();
  const [mode, setMode] = useState<"items" | "size">("items");
  const [code, setCode] = useState<string | undefined>();
  const [picked, setPicked] = useState<string[]>([]);
  const [minMb, setMinMb] = useState<number | null>(100);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const items = useQuery({
    queryKey: ["settings-storage-evidence", code],
    queryFn: () => api<{ total: number; items: StorageItem[] }>(`settings/storage/evidence?proceeding=${encodeURIComponent(code ?? "")}`),
    enabled: mode === "items" && !!code,
  });
  const ready = target !== undefined && (mode === "items" ? !!code && picked.length > 0 : !!minMb && minMb > 0);
  const body = () => ({
    target: target === "main" ? null : target,
    ...(mode === "items" ? { proceeding: code, labels: picked } : { min_size_mb: minMb }),
  });
  const start = useMutation({
    mutationFn: async () => {
      const preview = await post<MovePreview>("settings/storage/moves", { ...body(), dry_run: true });
      if (preview.selected === 0 || !preview.fits) throw new Error(previewLine(preview));
      const go = await modal.confirm({
        title: `Move to ${preview.target}?`,
        content: `${previewLine(preview)} Each file is copied, checked on ${preview.target}, and only then used from there. The old copy is removed only if a verified backup includes the file.`,
        okText: "Move",
      });
      return go ? post<{ job: MoveJobDto }>("settings/storage/moves", body()) : null;
    },
    onSuccess: (res) => {
      if (!res) return;
      message.success("Move started. Progress is shown below.");
      setPicked([]);
      void queryClient.invalidateQueries({ queryKey: KEY });
    },
    onError: (err: Error) => message.error(err.message || "The move could not start."),
  });
  const usable = data.drives.filter((d) => d.status === "online");

  return (
    <Block
      title="Move evidence"
      hint="Moving never changes a file: it is copied, checked where it lands, and every move is logged."
    >
      <div className="settings-backup-controls">
        <label className="settings-control-row">
          <span>Move to</span>
          <Select
            placeholder="Choose where"
            value={target}
            onChange={setTarget}
            options={[
              ...usable.map((d) => ({ value: d.id, label: `Drive ${d.label} (${spaceLine(d.free_bytes, d.total_bytes)})` })),
              { value: "main", label: `Main vault (${spaceLine(data.main.free_bytes, data.main.total_bytes)})` },
            ]}
          />
        </label>
        <label className="settings-control-row">
          <span>Choose by</span>
          <Select
            value={mode}
            onChange={setMode}
            options={[
              { value: "items", label: "Evidence items of a case" },
              { value: "size", label: "File size, across the whole vault" },
            ]}
          />
        </label>
        {mode === "size" ? (
          <label className="settings-control-row">
            <span>Every file of at least (MB)</span>
            <InputNumber min={1} value={minMb} onChange={setMinMb} />
          </label>
        ) : (
          <>
            <label className="settings-control-row">
              <span>Case</span>
              <Select
                placeholder="Choose a case"
                loading={proceedings.isPending}
                value={code}
                onChange={(v) => {
                  setCode(v);
                  setPicked([]);
                }}
                options={(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.label || p.title}` }))}
              />
            </label>
            {code && items.isPending ? <Skeleton active paragraph={{ rows: 3 }} /> : null}
            {items.data && items.data.items.length === 0 ? <p className="settings-proc-meta">This case has no evidence.</p> : null}
            {items.data && items.data.items.length > 0 ? (
              <Checkbox.Group value={picked} onChange={(v) => setPicked(v as string[])}>
                <ul className="settings-proc-list set-pick-list" aria-label="Evidence, largest first">
                  {items.data.items.map((it) => (
                    <li key={it.label}>
                      <Checkbox value={it.label}>
                        <strong>{it.label}</strong> {it.title}
                      </Checkbox>
                      <span className="settings-proc-meta set-end">
                        {formatBytes(it.size)} · Stored: {it.stored.join(", ")}
                      </span>
                    </li>
                  ))}
                </ul>
              </Checkbox.Group>
            ) : null}
          </>
        )}
        <div>
          <Button disabled={!ready} loading={start.isPending} onClick={() => start.mutate()}>
            Move…
          </Button>
        </div>
      </div>
    </Block>
  );
}

function MoveHistory({ data }: { data: StorageOverview }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const resume = useMutation({
    mutationFn: (id: number) => post<{ job: MoveJobDto }>(`settings/storage/moves/${id}/resume`),
    onSuccess: () => {
      message.success("Move continued where it stopped.");
      void queryClient.invalidateQueries({ queryKey: KEY });
    },
    onError: (err: Error) => message.error(err.message || "Could not continue the move."),
  });
  return (
    <Block title="Moves" hint={data.jobs.length === 0 ? "Nothing has been moved yet." : undefined}>
      <ul className="settings-proc-list">
        {data.jobs.map((j) => (
          <li key={j.id} className="settings-backup-row">
            <div className="settings-backup-main">
              <span>
                To {j.target} · {jobLine(j)}
              </span>
              <span className="settings-proc-meta">
                Started {formatDateTime(j.created_at)} by {j.requested_by}
                {j.detail ? ` · ${j.detail}` : ""}
              </span>
            </div>
            {j.can_resume ? (
              <Button size="small" loading={resume.isPending} onClick={() => resume.mutate(j.id)}>
                Continue
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
      {data.moves.length > 0 ? (
        <>
          <p className="settings-note">Log of the last {data.moves.length} file moves (kept permanently, never edited):</p>
          <ul className="settings-proc-list">
            {data.moves.map((m) => (
              <li key={m.id} className="settings-backup-main">
                <span>
                  {m.result === "failed" ? <ExclamationCircleOutlined aria-hidden /> : null} {m.result_label}: {m.from} → {m.to} ·{" "}
                  {formatBytes(m.size)} · <code title={m.sha256}>{m.sha256.slice(0, 12)}</code>
                  {m.old_copy !== "none" ? ` · Old copy: ${m.old_copy_label.toLowerCase()}` : ""}
                </span>
                <span className="settings-proc-meta">
                  {formatDateTime(m.at)}
                  {m.by ? ` by ${m.by}` : ""}
                  {m.detail ? ` · ${m.detail}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </Block>
  );
}

export function StorageCentre({ data, isPending }: { data: StorageOverview | undefined; isPending: boolean }) {
  const head = <SectionHead title="Storage" lead="Where your files are kept." how={<StorageHow />} />;
  if (isPending || !data) return <>{head}{isPending ? <Skeleton active /> : <p className="warn-line">Storage could not be loaded.</p>}</>;
  const b = data.latest_backup;
  return (
    <>
      {head}
      <Block>
        <SettingRow
          label="Main evidence store"
          hint={
            <>
              {holdsLine(data.main.blob_count, data.main.blob_bytes)} · {spaceLine(data.main.free_bytes, data.main.total_bytes)} ·{" "}
              <code>{data.main.path}</code>
              <br />
              {b
                ? `Newest backup that includes it: ${formatDateTime(b.created_at)}${b.available ? "" : " (its archive is no longer on disk)"}.`
                : "No backup includes it yet. Until one does, a moved file's old copy is kept and no space is freed."}
            </>
          }
        >
          <UsedBar free={data.main.free_bytes} total={data.main.total_bytes} />
        </SettingRow>
      </Block>
      <Drives data={data} />
      <MoveEvidence data={data} />
      <MoveHistory data={data} />
    </>
  );
}

function StorageHow() {
  return (
    <>
        <p>
          While a drive is not connected, the app keeps working: chat timelines, extracted text, notes and
          comparisons are in the database. Only opening the original file (or its media) needs the drive, and says
          “stored on drive …, not connected”.
        </p>
        <p>
          An old copy is removed only when a verified backup includes the file. Otherwise it is kept: make a backup
          that includes the vault, then move the same files again to free the space.
        </p>
        <p>
          Backups copy files from both the main vault and every connected drive. If a drive is disconnected during a
          backup, a warning is recorded and any earlier backup that is the only verified copy covering those files is
          protected from automatic pruning and accidental deletion.
        </p>
      </>
  );
}
