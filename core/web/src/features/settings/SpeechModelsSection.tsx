import { CloudDownloadOutlined, DeleteOutlined, FolderOpenOutlined, StopOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Progress, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";

type ModelStatus = "none" | "queued" | "downloading" | "installed" | "failed" | "cancelled";

interface SpeechModel {
  name: string;
  recommended: boolean;
  note: string;
  approx_bytes: number;
  repo: string;
  status: ModelStatus;
  status_label: string;
  size: number;
  done_bytes: number;
  files: { name: string; size: number; sha256: string }[];
  sha256: string;
  revision: string;
  /** Installed from files copied into the folder by hand, not downloaded by the app. */
  copied_in: boolean;
  error: string;
  cancel_requested: boolean;
  installed_at: string | null;
}

export interface SpeechModelsOverview {
  folder: { path: string; ok: boolean; detail: string };
  engine: { name: string; available: boolean };
  /** The installed model a transcription run uses, or null. */
  default: string | null;
  models: SpeechModel[];
}

const KEY = ["settings", "speech-models"] as const;
const busy = (m: SpeechModel) => m.status === "queued" || m.status === "downloading";

function sizeWords(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} KB`;
}

/** The speech models offered and installed. Polls while one is downloading. */
export function useSpeechModels(enabled = true) {
  return useQuery({
    queryKey: KEY,
    queryFn: () => api<SpeechModelsOverview>("settings/speech-models"),
    enabled,
    refetchInterval: (q) => (q.state.data?.models.some(busy) ? 2000 : false),
  });
}

/** Centre of Settings › Local AI: speech. A model is only ever downloaded when its button is pressed. */
export function SpeechModelsCentre({ data, isPending, error }: { data: SpeechModelsOverview | undefined; isPending: boolean; error: Error | null }) {
  const { modal } = AntApp.useApp();
  const client = useQueryClient();
  const act = useMutation({
    mutationFn: (v: { name: string; action: "download" | "cancel" | "check" | "remove" }) =>
      api<SpeechModelsOverview>(`settings/speech-models/${v.name}/${v.action}`, { method: "POST", body: "{}" }),
    onSuccess: (next) => client.setQueryData(KEY, next),
  });
  if (error) return <Alert type="error" showIcon title={error.message} />;
  if (isPending || !data) return <Skeleton active paragraph={{ rows: 4 }} />;
  const doing = (m: SpeechModel, action: string) => act.isPending && act.variables?.name === m.name && act.variables.action === action;

  return (
    <>
      <div className="settings-block">
        <h2>Speech models (voice-note transcripts)</h2>
        <p className="settings-lead">
          A speech model writes down what is said in the voice notes of a chat. It runs on this computer: sound is never sent
          anywhere. Models are not part of the app; download one here when you want transcripts. After that, transcribing
          works without an internet connection.
        </p>
        {!data.engine.available && (
          <Alert type="warning" showIcon title="The speech-to-text engine (faster-whisper) is not installed on this installation. Models can be downloaded, but nothing can be transcribed until it is." />
        )}
        {!data.folder.ok && <Alert type="error" showIcon title={`Models folder ${data.folder.path}: ${data.folder.detail}`} />}
        <ul className="settings-proc-list" aria-label="Speech models">
          {data.models.map((m) => (
            <li key={m.name} className="settings-backup-row">
              <div className="settings-backup-main">
                <strong>
                  {m.name}
                  {m.recommended ? " (recommended)" : ""}
                </strong>
                <span className="settings-proc-meta">
                  {m.status_label}
                  {m.status === "installed" && data.default === m.name ? " · used for transcripts" : ""}
                  {m.copied_in ? " · copied in by hand" : ""} · {m.status === "installed" ? sizeWords(m.size) : `about ${sizeWords(m.approx_bytes)}`} · {m.note}
                </span>
                {busy(m) && (
                  <Progress
                    percent={m.size ? Math.floor((100 * m.done_bytes) / m.size) : 0}
                    size="small"
                    aria-label={`${m.name}: ${sizeWords(m.done_bytes)} of ${m.size ? sizeWords(m.size) : "the download"} downloaded`}
                  />
                )}
                {busy(m) && (
                  <span className="settings-proc-meta">
                    {m.cancel_requested ? "Stopping…" : `${sizeWords(m.done_bytes)} of ${m.size ? sizeWords(m.size) : "…"}`}
                  </span>
                )}
                {m.error && <span className="settings-proc-meta">{m.error}</span>}
                {m.status === "installed" && (
                  <details className="settings-proc-meta">
                    <summary>
                      {m.files.length} files · sha256 {m.sha256.slice(0, 16)}…
                    </summary>
                    <ul>
                      {m.files.map((f) => (
                        <li key={f.name}>
                          {f.name} · {sizeWords(f.size)} · <code>{f.sha256}</code>
                        </li>
                      ))}
                    </ul>
                    {m.revision && (
                      <span>
                        From {m.repo}, revision <code>{m.revision}</code>
                      </span>
                    )}
                  </details>
                )}
              </div>
              <div className="settings-backup-actions">
                {(m.status === "none" || m.status === "failed" || m.status === "cancelled") && (
                  <Button icon={<CloudDownloadOutlined />} disabled={!data.folder.ok} loading={doing(m, "download")} onClick={() => act.mutate({ name: m.name, action: "download" })}>
                    {m.status === "none" ? `Download (about ${sizeWords(m.approx_bytes)})` : "Go on with the download"}
                  </Button>
                )}
                {busy(m) && (
                  <Button icon={<StopOutlined />} disabled={m.cancel_requested} loading={doing(m, "cancel")} onClick={() => act.mutate({ name: m.name, action: "cancel" })}>
                    Stop
                  </Button>
                )}
                {m.status !== "installed" && !busy(m) && (
                  <Button icon={<FolderOpenOutlined />} loading={doing(m, "check")} onClick={() => act.mutate({ name: m.name, action: "check" })} title="Use a model you copied into the models folder yourself">
                    Check the folder
                  </Button>
                )}
                {(m.status === "installed" || m.status === "failed" || m.status === "cancelled") && (
                  <Button
                    danger
                    icon={<DeleteOutlined />}
                    loading={doing(m, "remove")}
                    onClick={() =>
                      modal.confirm({
                        title: `Remove the speech model ${m.name}?`,
                        content: "Its files are deleted from the models folder. Transcripts it wrote are kept, with its name and sha256.",
                        okText: "Remove",
                        okButtonProps: { danger: true },
                        onOk: () => act.mutateAsync({ name: m.name, action: "remove" }),
                      })
                    }
                  >
                    Remove
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {act.error && <Alert type="error" showIcon title={act.error.message} />}
      </div>
      <div className="settings-block">
        <h2>Models folder</h2>
        <p className="settings-lead">
          <code>{data.folder.path}</code>
          {data.folder.ok ? "" : ` (${data.folder.detail})`}
        </p>
        <p className="settings-note">
          Set <code>SPEECH_MODELS_DIR</code> to keep models somewhere else. The folder is never inside the evidence store. On a
          computer that is never online, copy a model into <code>faster-whisper/&lt;name&gt;</code> in this folder and choose
          “Check the folder”.
        </p>
      </div>
    </>
  );
}

export function SpeechModelsRight() {
  return (
    <PanelSection title="How transcripts work">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          In a chat, choose <strong>Transcribe</strong> under a voice note, or <strong>Transcribe voice notes</strong> in the
          Media tab for the whole chat.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          A transcript is a proposal, labelled with the model that wrote it and “not checked” until you check, correct or
          reject it. The recording stays the evidence.
        </p>
        <p style={{ margin: 0 }}>
          The app records the sha256 of every model file when it is installed and refuses a model whose files have changed.
          Nothing is downloaded unless you press Download.
        </p>
      </div>
    </PanelSection>
  );
}
