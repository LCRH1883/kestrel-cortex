import { Alert, Button, Checkbox } from "antd";
import { useEffect, useMemo, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { ChatRef } from "../api";
import { plural } from "../format";
import { TranscriptsSection } from "../transcripts/TranscriptsSection";
import { mediaFileUrl, useAddAsEvidence, useDecideLink, useListMedia } from "./api";
import { FlagWords, WhereLine } from "./MessageMedia";
import { canAdd, sizeWords, type ChatMedia, type MediaFile } from "./words";
import "./media.css";

const PAGE = 100;
const BUSY = new Set(["pending", "running"]);

/**
 * Right panel, Media tab: the state of the file list, suggested matches to decide, the files no message names,
 * the names whose file the export lacks, what was left out and why, and every file with "Save as separate evidence" for one
 * or a selection. Every state is written out in words.
 */
export function MediaPanel({ chat, media, error }: { chat: ChatRef; media?: ChatMedia; error?: Error | null }) {
  const list = useListMedia(chat);
  const add = useAddAsEvidence(chat);
  const decide = useDecideLink(chat);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [limit, setLimit] = useState(PAGE);
  useEffect(() => (setPicked(new Set()), setLimit(PAGE)), [chat.code, chat.label, chat.v]);
  const files = media?.files ?? [];
  const byId = useMemo(() => new Map(files.map((f) => [f.id, f])), [files]);
  const unmatched = (media?.unmatched ?? []).map((id) => byId.get(id)).filter((f): f is MediaFile => !!f);
  const suggested = files.flatMap((f) => f.links.filter((l) => l.status === "suggested").map((link) => ({ file: f, link })));
  const addable = files.filter(canAdd);
  const chosen = [...picked].filter((id) => byId.has(id) && canAdd(byId.get(id)!));

  if (error) return <Alert type="error" showIcon title={error.message} />;
  if (!media) return <p className="muted">Loading the files of this chat…</p>;
  const idx = media.index;
  const busy = BUSY.has(idx.status) || list.isPending;
  const toMessage = (seq: number) => chatUrl(chat.code, chat.label, { v: chat.v, gen: chat.gen, msg: seq });
  const toggle = (id: number, on: boolean) =>
    setPicked((old) => {
      const next = new Set(old);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const errors = add.data?.results.filter((r) => r.status === "error") ?? [];

  const row = (f: MediaFile, pick: boolean) => (
    <li key={f.id}>
      <div className="chat-media-row">
        {pick && (
          <Checkbox
            checked={picked.has(f.id)}
            disabled={!canAdd(f)}
            onChange={(e) => toggle(f.id, e.target.checked)}
            aria-label={canAdd(f) ? `Select ${f.name}` : `${f.name} is already an evidence item`}
          />
        )}
        <div>
          <a href={mediaFileUrl(chat, f.id)} target="_blank" rel="noreferrer">
            {f.name}
          </a>
          <div className="muted chat-small">
            {f.kind_label} · {sizeWords(f.size)} · <WhereLine code={chat.code} file={f} partOf={media.part_of} />
          </div>
          <div className="chat-small">
            <FlagWords flags={f.flags} />
            {f.links.filter((l) => l.status !== "rejected").map((l) => (
              <span key={l.id}>
                {" "}
                <RefLink to={toMessage(l.seq)}>message {l.seq}</RefLink>
                {l.status === "suggested" ? " (suggested)" : ""}
              </span>
            ))}
            {!f.matched && <span className="muted"> no message names this file</span>}
          </div>
        </div>
      </div>
    </li>
  );

  return (
    <>
      <PanelSection title="Files in this export">
        <p>
          <strong>{idx.status_label}.</strong>{" "}
          {idx.status === "done" && `${plural(files.length, "file")} listed. `}
          {idx.status === "none" && "The files of this export have not been listed yet. "}
          {idx.detail}
        </p>
        <p className="muted chat-small">
          Files stay part of {media.part_of.label} (the chat) and are read from its stored export. “Save as separate evidence” makes a
          file an item of its own, linked back to the chat. A file that is part of the chat carries the chat's flags.
        </p>
        <Button size="small" loading={busy} onClick={() => list.mutate()}>
          {idx.status === "none" ? "List the files" : "List the files again"}
        </Button>
        {list.error && <Alert type="error" showIcon title={list.error.message} />}
      </PanelSection>

      <TranscriptsSection chat={chat} files={files} />

      {suggested.length > 0 && (
        <PanelSection title="Suggested matches" count={suggested.length}>
          <p className="muted chat-small">
            The export says “Media omitted” but holds files. These pairs follow the app's file numbering and the date. They
            are suggestions until you confirm them.
          </p>
          <ul className="chat-media-list">
            {suggested.map(({ file, link }) => (
              <li key={link.id}>
                {file.name} → <RefLink to={toMessage(link.seq)}>message {link.seq}</RefLink>
                <div className="chat-media-bar">
                  <Button size="small" disabled={decide.isPending} onClick={() => decide.mutate({ id: link.id, decision: "confirmed" })}>
                    Confirm
                  </Button>
                  <Button size="small" disabled={decide.isPending} onClick={() => decide.mutate({ id: link.id, decision: "rejected" })}>
                    Not this message
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          {decide.error && <Alert type="error" showIcon title={decide.error.message} />}
        </PanelSection>
      )}

      <PanelSection title="Files no message names" count={unmatched.length} defaultOpen={unmatched.length > 0}>
        {unmatched.length ? (
          <ul className="chat-media-list">{unmatched.slice(0, limit).map((f) => row(f, false))}</ul>
        ) : (
          <p className="muted">Every listed file is named by a message.</p>
        )}
        {unmatched.length > limit && <p className="muted chat-small">{plural(unmatched.length - limit, "more file")} in “All files” below.</p>}
      </PanelSection>

      <PanelSection title="Named but not shown" count={media.missing.length} defaultOpen={media.missing.length > 0}>
        {media.missing.length ? (
          <ul className="chat-media-list">
            {media.missing.slice(0, limit).map((m, i) => (
              <li key={i}>
                {m.name} · {m.text.toLowerCase()} · <RefLink to={toMessage(m.seq)}>message {m.seq}</RefLink>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">{idx.status === "done" ? "Every file a message names is in the export." : "Known once the files are listed."}</p>
        )}
      </PanelSection>

      {idx.skipped.length > 0 && (
        <PanelSection title="Left out" count={idx.skipped.length}>
          <ul className="chat-media-list">
            {idx.skipped.map((s, i) => (
              <li key={i}>
                {s.path}
                <div className="muted chat-small">{s.reason}</div>
              </li>
            ))}
          </ul>
        </PanelSection>
      )}

      <PanelSection title="All files" count={files.length} defaultOpen={false}>
        <div className="chat-media-bar">
          <Button size="small" type="primary" disabled={!chosen.length} loading={add.isPending} onClick={() => add.mutate(chosen, { onSuccess: () => setPicked(new Set()) })}>
            Save {chosen.length ? plural(chosen.length, "selected file") : "selected"} as separate evidence
          </Button>
          <Button size="small" disabled={!addable.length} onClick={() => setPicked(new Set(addable.slice(0, 200).map((f) => f.id)))}>
            Select {addable.length > 200 ? "the first 200" : "all"} not yet added
          </Button>
          {picked.size > 0 && (
            <Button size="small" onClick={() => setPicked(new Set())}>
              Clear
            </Button>
          )}
        </div>
        {add.error && <Alert type="error" showIcon title={add.error.message} />}
        {errors.length > 0 && <Alert type="warning" showIcon title={`Not added: ${errors.map((e) => `${e.name} (${e.detail})`).join("; ")}`} />}
        <ul className="chat-media-list">{files.slice(0, limit).map((f) => row(f, true))}</ul>
        {files.length > limit && (
          <Button size="small" onClick={() => setLimit(limit + PAGE)}>
            Show {Math.min(PAGE, files.length - limit)} more
          </Button>
        )}
      </PanelSection>
    </>
  );
}
