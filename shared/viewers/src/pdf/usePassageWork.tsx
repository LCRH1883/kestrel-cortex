import { App as AntApp } from "antd";
import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { usePassageNote, type NoteFormat } from "../source/passageNote";
import { citationText, createAnchor, type Anchor } from "./types";
import type { Selected } from "./usePageSelection";

/** What can be made of the selected passage: its stored anchor, a task, a note, a citation on the clipboard. */
export function usePassageWork({ code, label, version, runId, readOnly, pending, clearSelection }: {
  code: string;
  label: string;
  version: number;
  runId?: number;
  readOnly: boolean;
  pending: Selected | null;
  clearSelection: () => void;
}) {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const note = usePassageNote(code);
  const [busy, setBusy] = useState<"copy" | "task" | "custom" | null>(null);
  const anchorCache = useRef(new Map<string, Promise<Anchor>>());

  async function ensureAnchor(sel: Selected): Promise<Anchor> {
    if (!runId || sel.runId !== runId || readOnly) throw new Error("Reload the reading and select the passage again.");
    const key = `${code}:${label}:${version}:${runId}:${sel.page}:${sel.start}:${sel.end}`;
    const cached = anchorCache.current.get(key);
    if (cached) return cached;
    const request = createAnchor(code, label, version, sel, runId).catch((error) => {
      anchorCache.current.delete(key);
      throw error;
    });
    anchorCache.current.set(key, request);
    return request;
  }

  async function toTask() {
    if (!pending) return;
    setBusy("task");
    try {
      const a = await ensureAnchor(pending);
      const snippet = (a.quote || pending.preview).trim();
      const short = snippet.length > 80 ? `${snippet.slice(0, 77)}…` : snippet;
      await api(`proceedings/${code}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: `Review ${label} p. ${a.page_start}: ${short}`,
          description: `“${snippet}” (${label} v${version}, p. ${a.page_start})`,
          evidence_label: label,
          anchor_id: a.id,
        }),
      });
      message.success(
        <span>
          Task created.{" "}
          <a
            href={`/c/${code}/tasks`}
            onClick={(e) => {
              e.preventDefault();
              navigate(`/c/${code}/tasks`);
            }}
          >
            Open tasks
          </a>
        </span>,
      );
      window.getSelection()?.removeAllRanges();
      clearSelection();
    } catch (e) {
      const unavailable =
        e instanceof ApiError && (e.status === 501 || (e.status === 404 && e.message === "Not Found"));
      if (unavailable) message.info("Tasks are not available yet");
      else message.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function toNote(format: NoteFormat = "markdown") {
    if (pending) await note.create(() => ensureAnchor(pending), format);
  }

  async function copyCitation() {
    if (!pending) return;
    setBusy("copy");
    try {
      const a = await ensureAnchor(pending);
      await navigator.clipboard.writeText(citationText(a, code));
      message.success("Citation copied");
    } catch (e) {
      message.error(`Could not copy the citation: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  }

  const working = note.busy ? (note.busy === "docx" ? "extract-docx" : "extract") : busy;
  return { ensureAnchor, busy: working, setBusy, toTask, toNote, copyCitation };
}
