import { CheckCircleFilled, ExclamationCircleOutlined, SearchOutlined, WarningFilled } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Input, InputNumber, Select, Skeleton } from "antd";
import { useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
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
  const ok = drive.status === "online";
  return (
    <span className={ok ? "settings-status-ok" : "settings-status-warn"}>
      {ok ? <CheckCircleFilled aria-hidden /> : <WarningFilled aria-hidden />} {drive.status_label}
    </span>
  );
}

function Drives({ data }: { data: StorageOverview }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [label, setLabel] = useState("");
  const [path, setPath] = useState("");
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
    <div className="settings-block">
      <h2>Evidence drives</h2>
      <p className="settings-lead">
        Large evidence can live on an external drive. A drive is recognised by a small id file written to its folder,
        so it is found again when its path or drive letter changes.
      </p>
      {data.drives.length > 0 ? (
        <ul className="settings-proc-list">
          {data.drives.map((d) => (
            <li key={d.id} className="settings-backup-row">
              <div className="settings-backup-main">
                <span>
                  <strong>{d.label}</strong> · <DriveState drive={d} />
                </span>
                <span className="settings-proc-meta">
                  {holdsLine(d.blob_count, d.blob_bytes)} · {spaceLine(d.free_bytes, d.total_bytes, d.status !== "offline")}
                </span>
                <span className="settings-proc-meta">
                  {driveStateHelp(d)} Folder: <code>{d.mount_path}</code>
                  {d.last_verified_at
                    ? ` · Last checked ${formatDateTime(d.last_verified_at)}: ${d.last_verified_ok ? "all files intact" : "problems found"}`
                    : " · Not checked yet"}
                </span>
              </div>
              <div className="settings-backup-actions">
                <Button
                  size="small"
                  disabled={d.blob_count > 0 || forget.isPending}
                  title={d.blob_count > 0 ? "Move its files back to the main vault first" : undefined}
                  onClick={() =>
                    modal.confirm({
                      title: `Remove drive “${d.label}” from the list?`,
                      content: "It holds no evidence. Nothing on the drive is deleted.",
                      okText: "Remove from list",
                      onOk: () => forget.mutateAsync(d.id),
                    })
                  }
                >
                  Remove from list
                </Button>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="settings-proc-meta">No drives added. All evidence is in the main vault.</p>
      )}
      <div className="settings-actions">
        <Button icon={<SearchOutlined />} loading={find.isPending} disabled={data.drives.length === 0} onClick={() => find.mutate()}>
          Find drives again
        </Button>
      </div>
      <div className="settings-backup-controls" style={{ marginTop: 16 }}>
        <label>
          <span className="settings-proc-meta">Name for the drive</span>
          <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Storage label" maxLength={80} />
        </label>
        <label>
          <span className="settings-proc-meta">Folder on the drive (absolute path)</span>
          <Input value={path} onChange={(e) => setPath(e.target.value)} placeholder="Absolute path to the storage folder" />
        </label>
        <p className="settings-note">
          The folder is created if needed and a write test is made. In Docker, the drive must first be mounted into
          the app and worker containers; use the path inside the container.
        </p>
        <div>
          <Button type="primary" loading={add.isPending} disabled={!label.trim() || !path.trim()} onClick={() => add.mutate()}>
            Add drive
          </Button>
        </div>
      </div>
    </div>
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
    <div className="settings-block">
      <h2>Move evidence</h2>
      <p className="settings-lead">
        Moving never changes a file: it is copied, its SHA-256 is checked where it lands, and every move is logged.
      </p>
      <div className="settings-backup-controls" style={{ maxWidth: 640 }}>
        <label className="settings-control-row">
          <span>Move to</span>
          <Select
            style={{ width: 320 }}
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
            style={{ width: 320 }}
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
            <InputNumber min={1} value={minMb} onChange={setMinMb} style={{ width: 120 }} />
          </label>
        ) : (
          <>
            <label className="settings-control-row">
              <span>Case</span>
              <Select
                style={{ width: 320 }}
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
              <Checkbox.Group value={picked} onChange={(v) => setPicked(v as string[])} style={{ display: "block" }}>
                <ul className="settings-proc-list" style={{ maxHeight: 320, overflow: "auto" }} aria-label="Evidence, largest first">
                  {items.data.items.map((it) => (
                    <li key={it.label}>
                      <Checkbox value={it.label}>
                        <strong>{it.label}</strong> {it.title}
                      </Checkbox>
                      <span className="settings-proc-meta" style={{ marginLeft: "auto", whiteSpace: "nowrap" }}>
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
          <Button type="primary" disabled={!ready} loading={start.isPending} onClick={() => start.mutate()}>
            Move…
          </Button>
        </div>
      </div>
    </div>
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
    <div className="settings-block">
      <h2>Moves</h2>
      {data.jobs.length === 0 ? <p className="settings-proc-meta">Nothing has been moved yet.</p> : null}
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
              <li key={m.id} className="settings-backup-main" style={{ alignItems: "flex-start" }}>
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
    </div>
  );
}

export function StorageCentre({ data, isPending }: { data: StorageOverview | undefined; isPending: boolean }) {
  if (isPending || !data) return <div className="settings-block">{isPending ? <Skeleton active /> : "Storage could not be loaded."}</div>;
  const b = data.latest_backup;
  return (
    <>
      <div className="settings-block">
        <h2>Main vault</h2>
        <p className="settings-lead">
          {holdsLine(data.main.blob_count, data.main.blob_bytes)} · {spaceLine(data.main.free_bytes, data.main.total_bytes)} ·{" "}
          <code>{data.main.path}</code>
        </p>
        <p className="settings-note">
          {b
            ? `Newest backup that includes the vault: ${formatDateTime(b.created_at)}${b.available ? "" : " (its archive is no longer on disk)"}.`
            : "No backup includes the vault yet. Until one does, a moved file's old copy is kept and no space is freed."}
        </p>
      </div>
      <Drives data={data} />
      <MoveEvidence data={data} />
      <MoveHistory data={data} />
    </>
  );
}

export function StorageRight() {
  return (
    <PanelSection title="How evidence drives work">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          While a drive is not connected, the app keeps working: chat timelines, extracted text, notes and
          comparisons are in the database. Only opening the original file (or its media) needs the drive, and says
          “stored on drive …, not connected”.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          An old copy is removed only when a verified backup includes the file. Otherwise it is kept: make a backup
          that includes the vault, then move the same files again to free the space.
        </p>
        <p className="settings-note">
          Backups copy files from both the main vault and every connected drive. If a drive is disconnected during a
          backup, a warning is recorded and any earlier backup that is the only verified copy covering those files is
          protected from automatic pruning and accidental deletion.
        </p>
      </div>
    </PanelSection>
  );
}
