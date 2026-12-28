import { CloseOutlined, FileAddOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Select } from "antd";
import { useId, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { chatsUrl, chatUrl } from "@caseorg/ui/links/urls";
import { FormatCheck } from "../formatCheck/FormatCheck";
import { bytes } from "./format";
import { ChatImportModal } from "./import/ChatImportModal";
import { reviewsPath } from "./privateColumns";
import "./chatImportPage.css";

const ORDERS = [
  { value: "", label: "Work it out for me" },
  { value: "dmy", label: "Day / month / year" },
  { value: "mdy", label: "Month / day / year" },
  { value: "ymd", label: "Year / month / day" },
];

/** Import a chat for review: private to this person until they choose which messages become evidence. */
export function ChatImport({ code }: { code: string }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const given: File[] = useLocation().state?.reviewFiles ?? [];
  const [file, setFile] = useState<File | undefined>(given.length === 1 ? given[0] : undefined);
  const [several, setSeveral] = useState(given.length > 1);
  const [over, setOver] = useState(false);
  const [direct, setDirect] = useState(false);
  const [order, setOrder] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const upload = useMutation({
    mutationFn: (selection: { file: File; order: string }) => {
      const body = new FormData();
      body.append("file", selection.file);
      body.append("order", selection.order);
      return api<{ id: number }>(reviewsPath(code), { method: "POST", body });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: [reviewsPath(code)] }),
  });
  const pick = (files?: FileList | null) => {
    if (upload.isPending || !files?.length) return;
    upload.reset();
    setSeveral(files.length > 1);
    setFile(files.length === 1 ? files[0] : undefined);
  };
  const extension = /\.([a-z0-9]{1,5})$/i.exec(file?.name ?? "")?.[1]?.toUpperCase() ?? "FILE";
  return (
    <div className="chat-import">
      <section className="chat-import-page">
        <h2>Import a chat for review</h2>
        <p className="muted">Only you see it at first. Nothing becomes evidence until you choose the messages.</p>
        <label htmlFor={`${id}-file`}>Chat file</label>
        <div className="chat-import-drop" data-over={over || undefined}
          onDragOver={e => { e.preventDefault(); e.stopPropagation(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={e => { e.preventDefault(); e.stopPropagation(); setOver(false); pick(e.dataTransfer.files); }}>
          <FileAddOutlined />
          <strong>Drop the exported chat here</strong>
          <span className="muted">WhatsApp, SMS, KakaoTalk or Teams · text file or ZIP, up to 16 MB</span>
          <input ref={input} id={`${id}-file`} className="sr-only" type="file" tabIndex={-1} disabled={upload.isPending}
            onChange={e => { pick(e.target.files); e.target.value = ""; }} />
          <Button disabled={upload.isPending} onClick={() => input.current?.click()}>Choose a file</Button>
        </div>
        {several && <Alert type="warning" title="Choose one transcript at a time." />}
        {file && <div className="chat-import-file">
          <span className="file-tag">{extension}</span>
          <strong>{file.name}</strong><span className="muted num">{bytes(file.size)}</span>
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label={`Remove ${file.name}`}
            disabled={upload.isPending} onClick={() => { setFile(undefined); upload.reset(); }} />
        </div>}
        <label htmlFor={`${id}-order`}>Date order</label>
        <Select id={`${id}-order`} className="chat-import-order" value={order} onChange={setOrder} options={ORDERS} disabled={upload.isPending} />
        <span className="muted chat-small">Change this only if the days and months come out swapped.</span>
        {upload.error && <Alert type="error" title={upload.error.message} />}
        <div className="chat-import-actions">
          <Button type="primary" icon={<UploadOutlined />} disabled={!file} loading={upload.isPending}
            onClick={() => file && upload.mutate({ file, order }, {
              onSuccess: result => navigate(`${chatsUrl(code)}?review=${result.id}`, { replace: true }),
            })}>Import for review</Button>
          <FormatCheck size="middle" path="chats/check-format" accept=".txt,.zip,.html,.htm" what="a chat export (.txt, .zip or .html)" />
        </div>
        <details className="chat-import-direct">
          <summary>Add the whole original file straight to evidence <span className="muted">Skips the review</span></summary>
          <p>The entire original is added, also from a server folder. Nothing you ignored or marked confidential is left out.</p>
          <Button disabled={upload.isPending} onClick={() => setDirect(true)}>Add original chat files…</Button>
        </details>
        {direct && <ChatImportModal open proceeding={code} onClose={() => setDirect(false)}
          onImported={(label, proceeding) => navigate(chatUrl(proceeding, label))} />}
      </section>
    </div>
  );
}
