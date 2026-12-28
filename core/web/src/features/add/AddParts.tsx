import {
  BookOutlined,
  FileTextOutlined,
  MailOutlined,
  MessageOutlined,
  PictureOutlined,
  CloseOutlined,
  ExportOutlined,
  RightOutlined,
  UploadOutlined,
} from "@caseorg/ui/icons";
import { Button, Form, Input, Select, Upload } from "antd";
import type { RcFile, UploadFile } from "antd/es/upload";
import { useState, type ReactNode } from "react";
import { ArchiveButton } from "../evidence/ArchiveButton";
import type { ImportResponse } from "@caseorg/api-client/api";
import { StatusDot } from "../evidence/StatusDot";
import { METHODS } from "../evidence/importUpload";
import { resultArea, type FileState } from "../evidence/importQueue";
import { formatBytes } from "../settings/storage";
import { destOptions, isMailFile, type AddDest } from "./addRouting";

/** Takes the files of one pick or drop once (antd calls beforeUpload for each file with the whole list). */
export function picker(onFiles: (files: File[]) => void) {
  return (file: RcFile, list: RcFile[]) => {
    if (file === list[0]) onFiles(list);
    return Upload.LIST_IGNORE;
  };
}

/** Where files are dropped or chosen; the full list of file types waits behind a link under it. */
export function DropZone({ onFiles, compact }: { onFiles: (files: File[]) => void; compact?: boolean }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <Upload.Dragger className={`import-drop add-drop${compact ? " add-drop--slim" : ""}`} multiple showUploadList={false} beforeUpload={picker(onFiles)}>
        <UploadOutlined className="add-drop-mark" aria-hidden />
        <span className="add-drop-line">
          {compact ? "Drop more files here, or" : "Drop files here, or"} <span className="add-choose">Choose files</span>
        </span>
      </Upload.Dragger>
      {!compact && (
        <p className="add-types">
          PDF, Word, photos, saved email and chat exports.{" "}
          <button type="button" className="add-link" aria-expanded={all} onClick={() => setAll(!all)}>All file types</button>
          {all && (
            <span className="add-types-all">
              Documents include PDF, Word, Excel (.xlsx), CSV, OpenDocument (.odt, .ods), Rich Text (.rtf), HTML, Markdown and pictures. Saved email: .eml, .msg, .mbox and Maildir
              snapshots (.maildir.zip). Chats: WhatsApp, SMS and KakaoTalk exports. Originals are stored read-only.
            </span>
          )}
        </p>
      )}
    </>
  );
}

interface Tile {
  key: string;
  icon: ReactNode;
  title: string;
  hint: string;
  /** Opens the file picker with this first guess for every file. */
  pick?: AddDest;
  onClick?: () => void;
  disabled?: boolean;
}

/** "Or pick what you are adding": each choice opens the file picker or the screen that adds that thing. */
export function StartTiles({
  inCase,
  onFiles,
  onChat,
  onCourt,
  onCaseLaw,
}: {
  inCase: boolean;
  onFiles: (files: File[], dest?: AddDest) => void;
  onChat: () => void;
  onCourt: () => void;
  onCaseLaw: () => void;
}) {
  const caseOnly = inCase ? undefined : "Choose a case first";
  const tiles: Tile[] = [
    { key: "docs", icon: <PictureOutlined />, title: "Documents and photos", hint: "Become evidence", pick: "evidence" },
    { key: "mail", icon: <MailOutlined />, title: "Emails and letters", hint: "Go to Correspondence", pick: "correspondence" },
    { key: "chat", icon: <MessageOutlined />, title: "Chat export", hint: "WhatsApp, SMS, KakaoTalk or Teams", onClick: onChat },
    { key: "court", icon: <FileTextOutlined />, title: "Court document", hint: caseOnly ?? "Pleading, order or affidavit", onClick: onCourt, disabled: !inCase },
    { key: "law", icon: <BookOutlined />, title: "Case law", hint: caseOnly ?? "Find a decision and save it to Law", onClick: onCaseLaw, disabled: !inCase },
  ];
  const body = (t: Tile) => (
    <>
      <span className="add-tile-icon" aria-hidden>{t.icon}</span>
      <span>{t.title}</span>
      <span className="add-tile-hint">{t.hint}</span>
      <RightOutlined className="add-tile-go" aria-hidden />
    </>
  );
  return (
    <div className="add-tiles" role="group" aria-label="What are you adding?">
      {tiles.map((t) =>
        t.pick ? (
          <Upload key={t.key} multiple showUploadList={false} beforeUpload={picker((f) => onFiles(f, t.pick))}>
            <button type="button" className="add-tile">{body(t)}</button>
          </Upload>
        ) : (
          <button key={t.key} type="button" className="add-tile" onClick={t.onClick} disabled={t.disabled}>
            {body(t)}
          </button>
        ),
      )}
      <div className="add-web">
        <span className="add-tile-icon" aria-hidden><ExportOutlined /></span>
        <ArchiveButton />
      </div>
    </div>
  );
}

/**
 * The optional provenance fields, folded away: most files need none of them. With saved email among the files it
 * also asks whose mailbox they came from (the custodian), which tells sent mail from received.
 */
export function WhereFrom({ single, mail }: { single: boolean; mail?: boolean }) {
  return (
    <details className="add-where">
      <summary>
        Where did these come from?{" "}
        <span className="add-quiet">
          Optional: {mail ? "whose mailbox, " : ""}who gave them to you, when, any conditions
        </span>
      </summary>
      {mail && (
        <Form.Item
          name="custodian"
          label="Whose mailbox (custodian)"
          extra="For the emails only. Give an email address to tell the mail they sent from the mail they received."
        >
          <Input maxLength={200} placeholder="Mailbox owner or email address" />
        </Form.Item>
      )}
      <Form.Item name="method" label="How was it obtained?">
        <Select options={METHODS} />
      </Form.Item>
      <Form.Item name="received_from" label="Received from">
        <Input maxLength={200} placeholder="Who provided it" />
      </Form.Item>
      <Form.Item name="received_on" label="Date received">
        <Input type="date" />
      </Form.Item>
      <Form.Item name="conditions" label="Restrictions or conditions">
        <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} placeholder="Restrictions on use or disclosure" />
      </Form.Item>
      {single && (
        <Form.Item name="title" label="Title" tooltip="Defaults to the file name" preserve={false}>
          <Input maxLength={300} />
        </Form.Item>
      )}
    </details>
  );
}

const AREA_WORD: Record<AddDest, string> = {
  evidence: "Evidence",
  correspondence: "Correspondence",
  chats: "Chats",
  court: "Court documents",
};

/** What happens to a file that is not simply saved. */
const NEXT: Partial<Record<AddDest, string>> = {
  chats: "Opens the chat review next",
  court: "Opens Court documents next",
};

function fileIcon(name: string, dest: AddDest): ReactNode {
  if (dest === "chats") return <MessageOutlined />;
  if (isMailFile(name)) return <MailOutlined />;
  return /\.(jpe?g|png|gif|webp|heic|tiff?|bmp)$/i.test(name) ? <PictureOutlined /> : <FileTextOutlined />;
}

/** One line per file: its name, where it goes (changeable until sent) and what happened to it. */
export function FileRows({
  files,
  dests,
  states,
  inCase,
  toInbox,
  busy,
  link,
  onDest,
  onRemove,
  onSeparate,
}: {
  files: UploadFile[];
  dests: Record<string, AddDest>;
  states: Record<string, FileState>;
  inCase: boolean;
  toInbox: boolean;
  busy: boolean;
  link: (label: string, area: AddDest) => ReactNode;
  onDest: (uid: string, dest: AddDest) => void;
  onRemove: (uid: string) => void;
  onSeparate: (uid: string) => void;
}) {
  return (
    <ul aria-label="Files to add" className="import-files add-files">
      {files.map((f) => {
        const s = states[f.uid];
        const dest = dests[f.uid] ?? "evidence";
        const result = s?.status === "done" ? s.result : undefined;
        const area: AddDest = result ? resultArea(result, dest === "correspondence" ? "correspondence" : "evidence") : dest;
        return (
          <li key={f.uid}>
            <span className="add-file-icon" aria-hidden>{fileIcon(f.name, dest)}</span>
            <div className="add-file-main">
              <div className="add-file-name">{f.name}</div>
              {!s && <div className="add-quiet">{[f.size ? formatBytes(f.size) : "", NEXT[dest]].filter(Boolean).join(" · ")}</div>}
              {s?.status === "uploading" && (
                <StatusDot tone="neutral"><span className="num">{s.progress}%</span></StatusDot>
              )}
              {result?.archive && <StatusDot tone="ok">{archiveLine(result.archive)}</StatusDot>}
              {!!result?.archive?.skipped.length && (
                <details className="add-quiet">
                  <summary>{result.archive.skipped.length} not added</summary>
                  <ul>{result.archive.skipped.map((x) => <li key={x.path}>{x.path}: {x.reason}</li>)}</ul>
                </details>
              )}
              {result && !result.archive && (
                <StatusDot tone="ok">
                  {result.replayed ? "Already added as" : "Added as"} {result.maildir ? result.label : link(result.label, area)}
                  {" · "}{AREA_WORD[area]}{toInbox ? " inbox" : ""}
                </StatusDot>
              )}
              {result?.maildir && (
                <details>
                  <summary>Maildir · {result.maildir.imported.length} imported · {result.maildir.skipped.length} skipped · {result.maildir.failed.length} failed</summary>
                  <ul>
                    {result.maildir.imported.map(member => <li key={member.path}>{member.path} · {link(member.label, "correspondence")}</li>)}
                    {[...result.maildir.skipped, ...result.maildir.failed].map((member, index) =>
                      <li key={index}>{member.path} · {member.reason}</li>)}
                  </ul>
                  {result.maildir.failed.length > 0 && (
                    <Button size="small" disabled={busy} onClick={() => onSeparate(f.uid)}>Retry this snapshot</Button>
                  )}
                </details>
              )}
              {s?.status === "error" && (
                <>
                  <StatusDot tone="err">Not confirmed</StatusDot>
                  <div className="add-quiet" role="alert">{s.error}</div>
                </>
              )}
              {s?.status === "duplicate" && (
                <div role="status">
                  Already in this case as{" "}
                  {s.labels.map((label, i) => <span key={label}>{i > 0 && ", "}{link(label, dest)}</span>)}. No new item
                  was added.{" "}
                  <Button size="small" disabled={busy} onClick={() => onSeparate(f.uid)}>Add separately</Button>
                </div>
              )}
              {result?.duplicate_of?.length ? (
                <div className="add-quiet">
                  Recorded separately from{" "}
                  {result.duplicate_of.map((d, i) => <span key={d}>{i > 0 && ", "}{link(d, area)}</span>)}.
                </div>
              ) : null}
            </div>
            {!s && (
              <Select
                className="add-file-dest"
                aria-label={`Where ${f.name} goes`}
                value={dest}
                disabled={busy}
                options={destOptions(f.name, inCase)}
                onChange={(v) => onDest(f.uid, v)}
                popupMatchSelectWidth={false}
              />
            )}
            {s?.status !== "done" && s?.status !== "uploading" && !busy && (
              <Button type="text" size="small" icon={<CloseOutlined />} title="Remove" aria-label={`Remove ${f.name}`} onClick={() => onRemove(f.uid)} />
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** One line for a ZIP archive's result: how many files became items, were already held, or were left out. */
function archiveLine(archive: NonNullable<ImportResponse["archive"]>) {
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  return [
    `ZIP: ${n(archive.imported.length, "file added", "files added")}`,
    archive.duplicates.length ? `${n(archive.duplicates.length, "identical file", "identical files")} counted once` : "",
    archive.folders.length ? n(archive.folders.length, "folder", "folders") : "",
  ].filter(Boolean).join(" · ");
}
