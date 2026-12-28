import { CheckOutlined, CloseOutlined, DownloadOutlined, PaperClipOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { ChatRef } from "../api";
import { MediaTranscript } from "../transcripts/MediaTranscript";
import { mediaFileUrl, mediaPreviewUrl, useAddAsEvidence, useDecideLink } from "./api";
import { canAdd, linkWords, sizeWords, whereWords, type MediaFile, type MediaFlag, type MediaLink, type MessageMediaEntry } from "./words";
import { NEW_PLACE } from "../../settings/newWindow";
import "./media.css";

/** Review flags in words, each with its shape; never colour alone. */
export function FlagWords({ flags }: { flags: MediaFlag[] | null }) {
  if (!flags?.length) return null;
  return (
    <>
      {flags.map((f) => (
        <span key={f.code} className="chat-status chat-flag">
          <span className={`dot ${f.code.startsWith("privilege") || f.code === "message_marked" ? "m-privileged" : "m-warn"}`} aria-hidden /> {f.label}
        </span>
      ))}
    </>
  );
}

/** The file itself: a small picture, a player, or a link to save it. */
export function MediaView({ chat, file }: { chat: ChatRef; file: MediaFile }) {
  const [broken, setBroken] = useState(false);
  const href = mediaFileUrl(chat, file.id);
  if (file.kind === "photo" && !broken)
    return (
      <a href={href} target="_blank" rel="noreferrer" title={`Open the photo in a new ${NEW_PLACE}`}>
        <img className="chat-media-thumb" src={mediaPreviewUrl(chat, file.id)} alt={`Photo ${file.name}`} loading="lazy" onError={() => setBroken(true)} />
      </a>
    );
  if (file.kind === "audio") return <audio className="chat-media-audio" controls preload="none" src={href} aria-label={`Sound ${file.name}`} />;
  if (file.kind === "video") return <video className="chat-media-video" controls preload="none" src={href} aria-label={`Video ${file.name}`} />;
  return (
    <a href={mediaFileUrl(chat, file.id, true)} download className="chat-media-link">
      {file.kind === "photo" ? <PaperClipOutlined aria-hidden /> : <DownloadOutlined aria-hidden />} {file.kind === "photo" ? "No preview · open " : "Save "}
      {file.name}
    </a>
  );
}

/** "part of EV-0123 (chat), file NAME", or the file's own label once it is an evidence item. */
export function WhereLine({ code, file, partOf }: { code: string; file: MediaFile; partOf: { label: string } }) {
  if (file.added?.here && file.added.label)
    return (
      <span>
        <RefLink to={evidenceUrl(code, file.added.label)} title="Open this file's own evidence item">
          <span className="id">{file.added.label}</span>
        </RefLink>{" "}
        (its own evidence item), file {file.name}
      </span>
    );
  return <span>{whereWords(file, partOf)}</span>;
}

function One({ chat, file, link, partOf }: { chat: ChatRef; file: MediaFile; link: MediaLink; partOf: { label: string } }) {
  const add = useAddAsEvidence(chat);
  const decide = useDecideLink(chat);
  const how = linkWords(link);
  const error = add.error ?? decide.error;
  const failed = add.data?.results.find((r) => r.id === file.id && r.status === "error");
  return (
    <div className="chat-media-item">
      <MediaView chat={chat} file={file} />
      <div className="chat-media-caption chat-small">
        <span className="muted">
          {file.kind_label} · {sizeWords(file.size)} · <WhereLine code={chat.code} file={file} partOf={partOf} />
        </span>
        <FlagWords flags={file.flags} />
        {how && <span className="chat-media-how">{how}</span>}
        <span className="chat-media-actions">
          {link.status === "suggested" && (
            <>
              <Button size="small" icon={<CheckOutlined />} loading={decide.isPending} onClick={() => decide.mutate({ id: link.id, decision: "confirmed" })}>
                Confirm
              </Button>
              <Button size="small" icon={<CloseOutlined />} disabled={decide.isPending} onClick={() => decide.mutate({ id: link.id, decision: "rejected" })}>
                Not this message
              </Button>
            </>
          )}
          {canAdd(file) && (
            <Button size="small" loading={add.isPending} onClick={() => add.mutate([file.id])} title="Make this file an evidence item of its own, linked back to the chat">
              Save as separate evidence
            </Button>
          )}
        </span>
        {(error || failed) && (
          <span role="alert" className="chat-media-error">
            Not done: {failed?.detail ?? error?.message}
          </span>
        )}
      </div>
      {(file.kind === "audio" || file.kind === "video") && <MediaTranscript chat={chat} file={file} seq={link.seq} />}
    </div>
  );
}

/**
 * Under a message: the files it sent, what a media placeholder means, and names whose file the export lacks.
 * Clicks and keys inside do not select the message.
 */
export function MessageMedia({
  chat,
  entry,
  note,
  partOf,
}: {
  chat: ChatRef;
  entry?: MessageMediaEntry;
  /** What a placeholder such as "<Media omitted>" means, from the server. */
  note?: { code: string; text: string } | null;
  partOf?: { label: string };
}) {
  const lines: ReactNode[] = [];
  if (note) lines.push(note.text);
  for (const m of entry?.missing ?? []) lines.push(`${m.name}: ${m.text.toLowerCase()}`);
  if (!lines.length && !entry?.files.length) return null;
  return (
    <div className="chat-media" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      {partOf && entry?.files.map(({ file, link }) => <One key={link.id} chat={chat} file={file} link={link} partOf={partOf} />)}
      {lines.map((text, i) => (
        <span key={i} className="chat-media-note chat-small">
          <span className="dot m-warn" aria-hidden /> {text}
        </span>
      ))}
    </div>
  );
}
