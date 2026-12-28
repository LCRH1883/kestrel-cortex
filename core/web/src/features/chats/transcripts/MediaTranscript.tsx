import { CheckOutlined, CloseOutlined, EditOutlined, SoundOutlined } from "@caseorg/ui/icons";
import { Button, Input } from "antd";
import { useId, useRef, useState } from "react";
import type { ChatRef } from "../api";
import { TranscriptTranslation } from "../translations/TranscriptTranslation";
import { useChatTranscripts, useCorrectTranscript, useDecideTranscript, useStartTranscripts } from "./api";
import { blockedWords, byMedia, jobActive, languageWords, timeWords, transcriptLabel, type Segment } from "./words";
import "./transcripts.css";

/** The model's text in its timed pieces. Choosing a piece plays the sound from that moment. */
function Segments({ segments, lang, onPlay }: { segments: Segment[]; lang: string; onPlay: (at: number) => void }) {
  return (
    <div className="chat-transcript-text" lang={lang || undefined}>
      {segments.map(([start, , text], i) => (
        <span key={i}>
          <button type="button" className="chat-transcript-segment" onClick={() => onPlay(start)} title={`Play from ${timeWords(start)}`}>
            <span className="chat-transcript-time">{timeWords(start)}</span>
            {text}
          </button>{" "}
        </span>
      ))}
    </div>
  );
}

/**
 * Under a voice note (or a video): its transcript, labelled "Transcript · <model> · not checked", with the text in
 * timed pieces that play from their moment, and correct / checked / reject. Without one: "Transcribe". The sound is
 * only ever given to the speech model on this computer. Rendered inside the file's block, so it finds the player
 * there.
 */
export function MediaTranscript({ chat, file, seq }: { chat: ChatRef; file: { id: number; kind: string; name: string }; seq?: number | null }) {
  const fid = useId();
  const root = useRef<HTMLDivElement>(null);
  const all = useChatTranscripts(chat);
  const start = useStartTranscripts(chat);
  const correct = useCorrectTranscript(chat);
  const decide = useDecideTranscript(chat);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const t = byMedia(all.data).get(file.id);
  const blocked = blockedWords(all.data);
  const running = jobActive(all.data?.job);
  const busy = correct.isPending || decide.isPending;
  const error = start.error ?? correct.error ?? decide.error;

  const play = (at: number) => {
    const player = root.current?.closest(".chat-media-item")?.querySelector<HTMLMediaElement>("audio, video");
    if (!player) return;
    player.currentTime = at;
    void player.play();
  };
  const save = (checked: boolean) => t && correct.mutate({ id: t.id, text, checked }, { onSuccess: () => setEditing(false) });

  if (all.isPending) return <span className="muted chat-small">Loading transcript…</span>;
  if (all.isError) return <span role="alert" className="chat-media-error">{all.error.message}</span>;
  if (!t)
    return (
      <div ref={root} className="chat-transcript chat-small">
        <Button
          size="small"
          icon={<SoundOutlined />}
          disabled={!!blocked || running}
          loading={start.isPending}
          onClick={() => start.mutate({ media_ids: [file.id] })}
          title={blocked ?? "Write down what is said, with the speech model on this computer. The sound does not leave it."}
        >
          {file.kind === "video" ? "Transcribe the sound" : "Transcribe"}
        </Button>
        {running && <span className="muted"> A transcription run is going…</span>}
        {blocked && all.data && <span className="muted"> {blocked}</span>}
        {error && (
          <span role="alert" className="chat-media-error">
            {" "}
            Not done: {error.message}
          </span>
        )}
      </div>
    );

  return (
    <div ref={root} className="chat-transcript">
      <p className="chat-transcript-label">
        {transcriptLabel(t)} <span className="muted">· {languageWords(t)}</span>
      </p>
      {t.status === "rejected" ? (
        <span className="muted chat-small">(rejected, not shown)</span>
      ) : editing ? (
        <div className="chat-form">
          <label htmlFor={`${fid}-text`}>Corrected transcript of {file.name}</label>
          <Input.TextArea id={`${fid}-text`} lang={t.language || undefined} autoSize={{ minRows: 2, maxRows: 12 }} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      ) : t.corrected ? (
        <>
          <div className="chat-transcript-text" lang={t.language || undefined}>
            {t.text}
          </div>
          <details className="chat-small">
            <summary>What the model wrote ({t.segments.length} timed {t.segments.length === 1 ? "piece" : "pieces"})</summary>
            <Segments segments={t.segments} lang={t.language} onPlay={play} />
          </details>
        </>
      ) : t.segments.length ? (
        <Segments segments={t.segments} lang={t.language} onPlay={play} />
      ) : t.text.trim() ? (
        <div className="chat-transcript-text" lang={t.language || undefined}>{t.text}</div>
      ) : (
        <span className="muted chat-small">The model found no speech in this file.</span>
      )}
      <div className="chat-transcript-actions">
        {editing ? (
          <>
            <Button size="small" type="primary" loading={correct.isPending} disabled={!text.trim()} onClick={() => save(true)}>
              Save and mark checked
            </Button>
            <Button size="small" disabled={correct.isPending || !text.trim() || text.trim() === t.text} onClick={() => save(false)}>
              Save
            </Button>
            <Button size="small" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <>
            {t.status !== "checked" && (
              <Button size="small" icon={<CheckOutlined />} disabled={busy} onClick={() => decide.mutate({ id: t.id, status: "checked" })}>
                {t.status === "rejected" ? "Checked after all" : "Mark checked"}
              </Button>
            )}
            {t.status !== "rejected" && (
              <Button
                size="small"
                icon={<EditOutlined />}
                disabled={busy}
                onClick={() => {
                  setText(t.text);
                  setEditing(true);
                }}
              >
                Correct
              </Button>
            )}
            {t.status !== "rejected" && (
              <Button size="small" icon={<CloseOutlined />} disabled={busy} onClick={() => decide.mutate({ id: t.id, status: "rejected" })}>
                Reject
              </Button>
            )}
          </>
        )}
      </div>
      {t.status === "checked" && t.decided_by && <span className="muted chat-small">Checked by {t.decided_by}. </span>}
      {!editing && <TranscriptTranslation chat={chat} transcript={t} name={file.name} seq={seq} />}
      {error && (
        <span role="alert" className="chat-media-error chat-small">
          Not done: {error.message}
        </span>
      )}
    </div>
  );
}
