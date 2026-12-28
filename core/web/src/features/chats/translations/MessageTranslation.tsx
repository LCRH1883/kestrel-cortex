import { CheckOutlined, CloseOutlined, EditOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Space } from "antd";
import { useEffect, useId, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { chatUrl } from "@caseorg/ui/links/urls";
import { MarkedText } from "../../ai/MarkedText";
import type { ChatRef } from "../api";
import type { ChatMessage } from "../types";
import {
  translationLabel,
  useDecideTranslations,
  useSetTranslation,
  useTranslations,
  type TranslationLayer,
  type TranslationRow,
} from "./api";
import "./translations.css";

/** A translated text under a message. Always labelled in words; the original is shown by the caller, unchanged. */
export function TranslationText({
  layer,
  row,
  original,
}: {
  /** Where the message itself is, for a part that was not translated. */
  original: string;
  layer: Pick<TranslationLayer, "method_label" | "target_language">;
  row: Pick<TranslationRow, "status" | "status_label" | "provider" | "text">;
}) {
  return (
    <div className="chat-translation">
      <span className="chat-translation-label">{translationLabel(layer, row)}</span>
      {row.status === "rejected" ? (
        <span className="muted chat-small"> (not shown)</span>
      ) : (
        <div className="chat-translation-text" lang={layer.target_language}>
          <MarkedText text={row.text} to={original} />
        </div>
      )}
    </div>
  );
}

/** Message tab: the translation of the selected message in the layer shown, with approve / edit / reject. */
export function MessageTranslation({ chat, layer, m }: { chat: ChatRef; layer: TranslationLayer; m: ChatMessage }) {
  const fid = useId();
  const row = useTranslations(chat, layer, [m.seq]).get(m.seq);
  const decide = useDecideTranslations(chat, layer.id);
  const save = useSetTranslation(chat, layer.id);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  useEffect(() => {
    setEditing(false);
    setText("");
  }, [m.seq, layer.id]);
  const one = { from_seq: m.seq, to_seq: m.seq };
  const busy = decide.isPending || save.isPending;
  const error = decide.error ?? save.error;
  const typing = editing || !row;

  return (
    <PanelSection title={`Translation (${layer.target_language})`}>
      {row && (
        <>
          <p className="chat-translation-label">{translationLabel(layer, row)}</p>
          {row.source_file && (
            <p className="muted chat-small">
              Imported from {row.source_file.name}, kept as evidence {row.source_file.evidence}
              {row.status === "edited" ? ", then corrected by hand" : ""}
            </p>
          )}
          {row.provider && !row.source_file && (
            <p className="muted chat-small">
              Written by {row.provider} ({row.model}){row.status === "edited" ? ", then corrected by hand" : ""}
            </p>
          )}
          {!editing && (
            <div className={`chat-translation-text${row.status === "rejected" ? " is-rejected" : ""}`} lang={layer.target_language}>
              <MarkedText text={row.text} to={chatUrl(chat.code, chat.label, { v: chat.v, msg: m.seq })} />
            </div>
          )}
        </>
      )}
      {!row && !m.body && <p className="muted">This message has no text to translate.</p>}
      {typing && (m.body || row) && (
        <div className="chat-form">
          <label htmlFor={`${fid}-text`}>{row ? "Corrected translation" : "Type or paste a translation"}</label>
          <Input.TextArea
            id={`${fid}-text`}
            lang={layer.target_language}
            autoSize={{ minRows: 2, maxRows: 10 }}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
      )}
      <Space wrap className="chat-translation-actions">
        {typing && (m.body || row) && (
          <Button
            type="primary"
            size="small"
            loading={save.isPending}
            disabled={!text.trim() || text.trim() === row?.text}
            onClick={() => save.mutate({ seq: m.seq, text }, { onSuccess: () => setEditing(false) })}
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
              <Button size="small" icon={<CheckOutlined />} disabled={busy} onClick={() => decide.mutate({ status: "approved", ...one })}>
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
              <Button size="small" icon={<CloseOutlined />} disabled={busy} onClick={() => decide.mutate({ status: "rejected", ...one })}>
                Reject
              </Button>
            )}
          </>
        )}
      </Space>
      {error && <Alert type="error" showIcon title={error.message} />}
      <p className="muted chat-small">The original message above is never changed; every decision and edit is logged.</p>
    </PanelSection>
  );
}
