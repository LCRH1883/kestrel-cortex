import { UploadOutlined } from "@ant-design/icons";
import { Alert, Button, Checkbox, Input } from "antd";
import { useId, useRef, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { ChatRef } from "../api";
import { plural } from "../format";
import { useImportTranslation, type UnmatchedMessage } from "./api";

/** The messages of an imported file that were put on no message of the chat, each with the reason in words. */
export function UnmatchedList({ items, count }: { items: UnmatchedMessage[]; count: number }) {
  if (!count) return <p className="muted chat-small">Every message of the file was matched.</p>;
  return (
    <>
      <p className="chat-status">
        <span className="dot m-warn" aria-hidden />
        {plural(count, "message")} of the file {count === 1 ? "was" : "were"} not matched. Nothing was guessed for
        {count === 1 ? " it" : " them"}.
      </p>
      <ul className="chat-warnings" aria-label="Messages of the file that were not matched">
        {items.map((u) => (
          <li key={u.n}>
            <span>
              Message {u.n} of the file{u.sender ? `, ${u.sender}` : ""}
              {u.sent ? `, ${u.sent}` : ""}: {u.reason_label}
              {u.message_id ? ` (${u.message_id})` : ""}.
            </span>
          </li>
        ))}
      </ul>
      {count > items.length && <p className="muted chat-small">The first {items.length} are listed.</p>}
    </>
  );
}

/**
 * Translation tab, Teams chats: bring in an earlier translation file (a Purview "_trans.html" transcript). The file
 * is stored unchanged as evidence and becomes its own layer; the chat and its original are not touched.
 */
export function ImportTranslation({ chat, onImported }: { chat: ChatRef; onImported: (layerId: number) => void }) {
  const fid = useId();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [language, setLanguage] = useState("en");
  const [checked, setChecked] = useState(true);
  const bring = useImportTranslation(chat);
  const done = bring.data;

  return (
    <PanelSection title="Earlier translation file" defaultOpen={false}>
      <div className="chat-form">
        <p className="muted chat-small">
          For a translated transcript of this chat from a Purview export (a file ending in “_trans.html”). The file is
          stored unchanged as evidence in this case. Each translation is put on the message with the same Teams message
          id; a message that can't be matched that way is listed, not guessed.
        </p>
        <label htmlFor={`${fid}-file`}>Translated transcript (.html)</label>
        <input
          id={`${fid}-file`}
          ref={input}
          type="file"
          accept=".html,.htm,text/html"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            bring.reset();
          }}
        />
        <label htmlFor={`${fid}-lang`}>Language it is translated into (code such as en, ko, fr-CA)</label>
        <Input id={`${fid}-lang`} value={language} onChange={(e) => setLanguage(e.target.value)} maxLength={35} />
        <Checkbox checked={checked} onChange={(e) => setChecked(e.target.checked)}>
          This translation was already checked: bring it in as approved
        </Checkbox>
        {!checked && <p className="muted chat-small">It arrives as “to review”, to approve here like an AI's proposal.</p>}
        <div>
          <Button
            icon={<UploadOutlined />}
            loading={bring.isPending}
            disabled={!file || !language.trim()}
            onClick={() =>
              file &&
              bring.mutate(
                { file, target_language: language.trim(), checked },
                {
                  onSuccess: (out) => {
                    onImported(out.layer.id);
                    setFile(null);
                    if (input.current) input.current.value = "";
                  },
                },
              )
            }
          >
            Import translation
          </Button>
        </div>
        {bring.isError && <Alert type="error" showIcon title={bring.error.message} />}
        {done && (
          <div role="status">
            <p>
              {done.matched} of {plural(done.in_file, "message")} of {done.file.name} matched. The file is evidence{" "}
              {done.file.label} (version {done.file.version}).
            </p>
            <UnmatchedList items={done.unmatched} count={done.unmatched_count} />
          </div>
        )}
      </div>
    </PanelSection>
  );
}
