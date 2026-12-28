import { CheckOutlined, CloseOutlined, EditOutlined } from "@caseorg/ui/icons";
import { Button, Input } from "antd";
import { useId, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { chatUrl } from "@caseorg/ui/links/urls";
import { MarkedText } from "../../ai/MarkedText";
import type { ChatRef } from "../api";
import { translationLabel, useDecideTranscriptTranslation, useSetTranscriptTranslation, useTranscriptTranslations, useTranslationLayer } from "./api";
import "./translations.css";

/**
 * Under a checked transcript: its translation in the layer shown beside the messages (?tl=), labelled like a
 * message's translation ("Translation · Local AI · To review"), with approve / edit / reject, or a box to type one.
 * Nothing is shown when no translation layer is chosen. The transcript and the sound are never changed.
 */
export function TranscriptTranslation({ chat, transcript, name, seq }: {
  chat: ChatRef; transcript: { id: number; status: string }; name: string;
  /** The message that sent the file. */
  seq?: number | null;
}) {
  const fid = useId();
  const [params] = useSearchParams();
  const tl = params.get("tl");
  const layer = useTranslationLayer(chat, tl && /^\d+$/.test(tl) ? Number(tl) : undefined);
  const all = useTranscriptTranslations(chat, transcript.status === "checked" ? layer : undefined);
  const save = useSetTranscriptTranslation(chat, layer?.id ?? 0);
  const decide = useDecideTranscriptTranslation(chat, layer?.id ?? 0);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  if (!layer || transcript.status !== "checked" || !all.data) return null;
  const row = all.data.translations.find((r) => r.transcript === transcript.id);
  const busy = save.isPending || decide.isPending;
  const error = save.error ?? decide.error;
  const typing = editing || !row;

  return (
    <div className="chat-translation">
      {row ? (
        <>
          <span className="chat-translation-label">{translationLabel(layer, row)}</span>
          {row.stale && <span className="muted chat-small"> · made from an earlier text of this transcript</span>}
          {row.status === "rejected" && !editing ? (
            <span className="muted chat-small"> (not shown)</span>
          ) : (
            !editing && (
              <div className="chat-translation-text" lang={layer.target_language}>
                <MarkedText text={row.text} to={chatUrl(chat.code, chat.label, { v: chat.v, msg: seq })} />
              </div>
            )
          )}
        </>
      ) : (
        <span className="chat-translation-label">No translation into {layer.target_language} yet</span>
      )}
      {typing && (
        <div className="chat-form">
          <label htmlFor={`${fid}-text`}>
            {row ? "Corrected translation" : "Type or paste a translation"} of the transcript of {name}
          </label>
          <Input.TextArea id={`${fid}-text`} lang={layer.target_language} autoSize={{ minRows: 2, maxRows: 10 }} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      )}
      <div className="chat-transcript-actions">
        {typing && (
          <Button
            size="small"
            type="primary"
            loading={save.isPending}
            disabled={!text.trim() || text.trim() === row?.text}
            onClick={() => save.mutate({ transcript: transcript.id, text }, { onSuccess: () => setEditing(false) })}
          >
            Save translation
          </Button>
        )}
        {editing && (
          <Button size="small" onClick={() => setEditing(false)}>
            Cancel
          </Button>
        )}
        {row && !editing && (
          <>
            {(row.status === "candidate" || row.status === "rejected") && (
              <Button size="small" icon={<CheckOutlined />} disabled={busy} onClick={() => decide.mutate({ transcript: transcript.id, status: "approved" })}>
                Approve
              </Button>
            )}
            <Button
              size="small"
              icon={<EditOutlined />}
              disabled={busy}
              onClick={() => {
                setText(row.text);
                setEditing(true);
              }}
            >
              Edit
            </Button>
            {row.status !== "rejected" && (
              <Button size="small" icon={<CloseOutlined />} disabled={busy} onClick={() => decide.mutate({ transcript: transcript.id, status: "rejected" })}>
                Reject
              </Button>
            )}
          </>
        )}
      </div>
      {error && (
        <span role="alert" className="chat-media-error chat-small">
          Not done: {error.message}
        </span>
      )}
    </div>
  );
}
