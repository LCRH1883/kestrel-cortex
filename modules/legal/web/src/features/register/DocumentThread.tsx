import { EllipsisOutlined } from "@ant-design/icons";
import { Button } from "antd";
import type { KeyboardEvent, MouseEvent } from "react";
import type { RegisterDraft, RegisterVersion, RegisterVersionFile } from "./types";

/** One line of a document's thread: a version, a file kept with a version, or a draft. */
export type ThreadLine =
  | { kind: "version"; version: RegisterVersion }
  | { kind: "file"; file: RegisterVersionFile; version: RegisterVersion }
  | { kind: "draft"; draft: RegisterDraft };

interface Props {
  versions: RegisterVersion[];
  drafts?: RegisterDraft[];
  files?: RegisterVersionFile[];
  /** Click a line (e.g. show that version's file). */
  onOpen: (line: ThreadLine) => void;
  /** Right-click (or the menu key) on a line: the handlers that open its menu (useContextMenuAt().bind). */
  bindMenu: (line: ThreadLine) => {
    onContextMenu: (e: MouseEvent<HTMLElement>) => void;
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => void;
  };
  /** Visible menu trigger in the inspector, in addition to right-click and Shift+F10. */
  onMenu?: (line: ThreadLine, button: HTMLElement) => void;
  /** Leave out the current version (the row above already shows it). */
  hideCurrent?: boolean;
}

/** Lines of the thread, newest first: drafts not beside a version, then each version with its files and drafts. */
export function threadLines(versions: RegisterVersion[], drafts: RegisterDraft[] = [], files: RegisterVersionFile[] = [],
  hideCurrent = false): ThreadLine[] {
  const sorted = [...versions].sort((a, b) => b.version_number - a.version_number);
  const ids = new Set(sorted.map((v) => v.id));
  const lines: ThreadLine[] = drafts
    .filter((d) => d.beside_version_id === null || !ids.has(d.beside_version_id))
    .map((draft) => ({ kind: "draft" as const, draft }));
  for (const v of sorted) {
    if (!(hideCurrent && v.is_current)) lines.push({ kind: "version", version: v });
    for (const f of files.filter((x) => x.version_id === v.id)) lines.push({ kind: "file", file: f, version: v });
    for (const d of drafts.filter((x) => x.beside_version_id === v.id)) lines.push({ kind: "draft", draft: d });
  }
  return lines;
}

function lineKey(l: ThreadLine) {
  return l.kind === "version" ? `v${l.version.id}` : l.kind === "file" ? `f${l.file.id}` : `d${l.draft.id}`;
}

/** A court document's versions, drafts and files as one thread, like an email chain: newest first. */
export function DocumentThread({ versions, drafts, files, onOpen, bindMenu, onMenu, hideCurrent }: Props) {
  const lines = threadLines(versions, drafts, files, hideCurrent);
  if (!lines.length) return <div className="reg-thread muted">No other versions.</div>;
  return (
    <div className="reg-thread" role="list">
      {lines.map((l) => {
        const menu = bindMenu(l);
        const name = l.kind === "version" ? `version ${l.version.version_number}`
          : l.kind === "file" ? l.file.file.original_name : l.draft.title;
        return (
          <div
            key={lineKey(l)}
            role="listitem"
            tabIndex={0}
            className={`reg-thread-line reg-thread-${l.kind}`}
            onClick={(e) => {
              e.stopPropagation();
              onOpen(l);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && e.target === e.currentTarget) onOpen(l);
              else menu.onKeyDown(e);
            }}
            onContextMenu={menu.onContextMenu}
          >
            {l.kind === "version" ? (
              <>
                <span className="reg-thread-main">
                  <span className={`reg-pill${l.version.is_current ? " reg-pill-strong" : ""}`}>
                    {l.version.is_current ? "Current" : `v${l.version.version_number}`}
                  </span>{" "}
                  <strong>{l.version.title || l.version.role_label}</strong>
                  {l.version.title && <span className="muted"> · {l.version.role_label}</span>}
                </span>
                <span className="reg-thread-side">
                  {l.version.evidence?.label && <span className="mono muted">{l.version.evidence.label}</span>}
                  <span className="num muted">
                    {l.version.meaningful_date ? `${l.version.date_kind_label} ${l.version.meaningful_date}` : "Undated"}
                  </span>
                </span>
              </>
            ) : l.kind === "file" ? (
              <>
                <span className="reg-thread-main reg-thread-indent">
                  {l.file.kind_label} · {l.file.file.original_name}
                </span>
                <span className="reg-thread-side">
                  <span className="mono muted">{l.file.file.label}</span>
                </span>
              </>
            ) : (
              <>
                <span className="reg-thread-main reg-thread-indent">
                  <span className="reg-pill reg-pill-outline">Draft</span> {l.draft.title}
                </span>
                <span className="reg-thread-side">
                  <span className="mono muted">{l.draft.file.label}</span>
                  <span className="num muted">{(l.draft.file.updated_at ?? "").slice(0, 10)}</span>
                </span>
              </>
            )}
            {onMenu && (
              <Button
                type="text"
                icon={<EllipsisOutlined />}
                aria-haspopup="menu"
                aria-label={`Actions for ${name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onMenu(l, e.currentTarget);
                }}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
