import { SoundOutlined, StopOutlined } from "@ant-design/icons";
import { Alert, Button, Checkbox, Input, Progress, Select } from "antd";
import { useId, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { ChatRef } from "../api";
import { plural } from "../format";
import { useChatTranscripts, useStartTranscripts, useStopTranscripts } from "./api";
import { blockedWords, byMedia, jobActive, jobWords } from "./words";
import "./transcripts.css";

/**
 * Media tab: "Transcribe voice notes" for the whole chat (only what has no transcript yet), or for chosen files,
 * with the run's progress, a Stop button and the files it skipped. Videos only when ticked. Every state in words.
 */
export function TranscriptsSection({ chat, files }: { chat: ChatRef; files: { id: number; name: string; kind: string }[] }) {
  const fid = useId();
  const all = useChatTranscripts(chat);
  const start = useStartTranscripts(chat);
  const stop = useStopTranscripts(chat);
  const [video, setVideo] = useState(false);
  const [language, setLanguage] = useState("");
  const [chosen, setChosen] = useState<number[]>([]);
  const data = all.data;
  const sound = files.filter((f) => f.kind === "audio" || f.kind === "video");
  if (all.error) return <Alert type="error" showIcon title={all.error.message} />;
  if (!data || !sound.length) return null;
  const c = data.counts;
  const job = data.job;
  const active = jobActive(job);
  const blocked = blockedWords(data);
  const have = byMedia(data);
  const missing = c.voice_missing + (video ? c.video_missing : 0);
  const lang = language.trim().toLowerCase() || undefined;
  const error = start.error ?? stop.error;

  return (
    <PanelSection title="Voice-note transcripts" count={data.transcripts.length}>
      <p>
        {plural(c.voice_notes, "voice note")}
        {c.videos ? ` and ${plural(c.videos, "video")}` : ""}: {c.voice_missing} without a transcript, {c.candidate} not checked,{" "}
        {c.checked} checked{c.rejected ? `, ${c.rejected} rejected` : ""}.
      </p>
      <p className="muted chat-small">
        The speech model on this computer writes down what is said{data.model ? ` (${data.model})` : ""}. The sound never leaves
        this computer. A transcript is a proposal until you check it; the sound stays the evidence.
      </p>
      {blocked && <Alert type="info" showIcon title={blocked} />}
      <div className="chat-transcript-options">
        {c.videos > 0 && (
          <Checkbox checked={video} onChange={(e) => setVideo(e.target.checked)}>
            Also the sound of {plural(c.videos, "video")}
          </Checkbox>
        )}
        <label htmlFor={`${fid}-lang`}>Language</label>
        <Input id={`${fid}-lang`} size="small" style={{ width: 110 }} maxLength={3} placeholder="detect" value={language} onChange={(e) => setLanguage(e.target.value)} aria-describedby={`${fid}-lang-help`} />
        <span id={`${fid}-lang-help`} className="muted chat-small">
          a code such as ko or en; empty = the model detects it
        </span>
      </div>
      <div className="chat-transcript-options">
        <Button type="primary" size="small" icon={<SoundOutlined />} disabled={!!blocked || active || !missing} loading={start.isPending} onClick={() => start.mutate({ include_video: video, language: lang })}>
          {missing ? `Transcribe ${plural(missing, "file")} without a transcript` : "Transcribe voice notes"}
        </Button>
        {active && (
          <Button size="small" icon={<StopOutlined />} disabled={job?.cancel_requested || stop.isPending} onClick={() => stop.mutate()}>
            Stop
          </Button>
        )}
        {!missing && !active && <span className="muted chat-small">Every voice note has a transcript.</span>}
      </div>
      <div className="chat-transcript-options">
        <Select
          mode="multiple"
          size="small"
          style={{ minWidth: 220, flex: 1 }}
          placeholder="Or choose files…"
          aria-label="Files to transcribe"
          value={chosen}
          onChange={setChosen}
          optionFilterProp="label"
          options={sound.map((f) => ({ value: f.id, label: have.has(f.id) ? `${f.name} (has a transcript)` : f.name }))}
        />
        <Button size="small" disabled={!!blocked || active || !chosen.length} onClick={() => start.mutate({ media_ids: chosen, language: lang, again: true }, { onSuccess: () => setChosen([]) })}>
          Transcribe the chosen
        </Button>
      </div>
      {job && (
        <>
          <p className="chat-status">
            <span className={`dot ${active ? "m-running" : job.status === "done" && !job.problems.length ? "m-ok" : "m-warn"}`} aria-hidden /> {jobWords(job)}
          </p>
          {active && <Progress percent={job.total ? Math.round((100 * job.done) / job.total) : 0} size="small" aria-label={`${job.done} of ${job.total} files transcribed`} />}
          {job.error && <Alert type="error" showIcon title={job.error} />}
          {job.problems.length > 0 && (
            <ul className="chat-media-list">
              {job.problems.map((p, i) => (
                <li key={i}>
                  Skipped {p.name}
                  <div className="muted chat-small">{p.reason}</div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {error && <Alert type="error" showIcon title={error.message} />}
    </PanelSection>
  );
}
