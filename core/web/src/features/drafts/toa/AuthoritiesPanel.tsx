import { CopyOutlined, VerticalAlignBottomOutlined, VerticalAlignTopOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Spin, Tooltip } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { draftsApi, newKey, type DraftDetail } from "../draftsApi";
import { TOA_HEADING, toaMarkdown, toaPlainText, warningLevel } from "./tableText";
import "./toa.css";

/** Query key for a draft's table of authorities at one revision (a save moves the revision on). */
export const authoritiesKey = (code: string, id: number, revision?: number) =>
  revision === undefined ? ["draft-authorities", code, id] : ["draft-authorities", code, id, revision];

/**
 * Right panel "Authorities": the cases and legislation cited in the draft's current revision,
 * found from the citation links in its text, with their warnings and a table of authorities to
 * copy or (Markdown drafts) insert.
 */
export function AuthoritiesPanel({
  code,
  draftId,
  revision,
  format,
  insertBlocked,
  onInserted,
  onReload,
}: {
  code: string;
  draftId: number;
  /** The saved revision the editor text derives from; the table is rebuilt when it changes. */
  revision: number;
  format: DraftDetail["format"];
  /** Why inserting is not possible right now (unsaved text, read-only), or null when it is. */
  insertBlocked: string | null;
  /** The server saved a new revision with the table in it. */
  onInserted: (draft: DraftDetail) => void;
  /** Reload the draft after a conflict. */
  onReload: () => void;
}) {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [conflict, setConflict] = useState(false);
  const q = useQuery({
    queryKey: authoritiesKey(code, draftId, revision),
    queryFn: () => draftsApi.authorities(code, draftId),
    staleTime: 30_000,
  });

  const insert = useMutation({
    mutationFn: (position: "end" | "start") =>
      draftsApi.insertAuthorities(code, draftId, { position, heading: TOA_HEADING, parent_revision: revision, idempotency_key: newKey() }),
    onSuccess: (draft, position) => {
      setConflict(false);
      queryClient.invalidateQueries({ queryKey: authoritiesKey(code, draftId) });
      queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, draftId] });
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      message.success(`Table of authorities inserted at the ${position} (revision ${draft.revision.number})`);
      onInserted(draft);
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        setConflict(true);
        return;
      }
      message.error(`Could not insert the table: ${err instanceof Error ? err.message : err}`);
    },
  });

  async function copy(kind: "text" | "markdown") {
    if (!q.data) return;
    const body = kind === "text" ? toaPlainText(q.data) : toaMarkdown(q.data);
    try {
      await navigator.clipboard.writeText(body);
      message.success(kind === "text" ? "Table copied as plain text" : "Table copied as Markdown");
    } catch {
      message.error("The browser did not allow copying to the clipboard");
    }
  }

  const t = q.data;
  const count = t ? t.cases.length + t.legislation.length : undefined;
  const empty = t && count === 0 && t.unresolved.length === 0;

  return (
    <PanelSection title="Authorities" count={count}>
      {q.isPending ? (
        <div className="u4-pad">
          <Spin size="small" /> <span className="muted">Reading citations…</span>
        </div>
      ) : q.isError ? (
        <p className="muted u4-pad" role="alert">
          Could not list the authorities: {q.error.message}{" "}
          <Button size="small" type="link" onClick={() => void q.refetch()}>
            Try again
          </Button>
        </p>
      ) : empty ? (
        <div className="muted u4-pad toa-empty">
          <p>No citations in this {format === "docx" ? "Word draft" : "note"} yet.</p>
          {format === "docx" ? (
            <p>Links to a saved case or a legislation section in this proceeding are listed here, with a table of authorities to copy.</p>
          ) : (
            <p>
              Type <code>/cite</code> in the Rich editor, or use the Cite command, to insert a case (with a pinpoint) or a
              legislation section. Each citation is listed here with its warnings, and the table of authorities is built from them.
            </p>
          )}
        </div>
      ) : (
        <div className="toa">
          <div className="toa-actions" role="group" aria-label="Table of authorities">
            <span className="toa-label">Table of authorities</span>
            <Button size="small" icon={<CopyOutlined />} onClick={() => void copy("text")} disabled={!count}>
              Copy text
            </Button>
            <Button size="small" icon={<CopyOutlined />} onClick={() => void copy("markdown")} disabled={!count}>
              Copy Markdown
            </Button>
            {format === "docx" ? (
              <p className="muted toa-note">
                Word drafts: copy the table and paste it into the document. Inserting it into the Word file is not supported.
              </p>
            ) : (
              <>
                <Tooltip title={insertBlocked ?? "Save a new revision with the table at the end"}>
                  <Button
                    size="small"
                    icon={<VerticalAlignBottomOutlined />}
                    disabled={!count || !!insertBlocked || insert.isPending}
                    loading={insert.isPending && insert.variables === "end"}
                    onClick={() => insert.mutate("end")}
                  >
                    Insert at end
                  </Button>
                </Tooltip>
                <Tooltip title={insertBlocked ?? "Save a new revision with the table at the start"}>
                  <Button
                    size="small"
                    icon={<VerticalAlignTopOutlined />}
                    disabled={!count || !!insertBlocked || insert.isPending}
                    loading={insert.isPending && insert.variables === "start"}
                    onClick={() => insert.mutate("start")}
                  >
                    Insert at start
                  </Button>
                </Tooltip>
              </>
            )}
          </div>
          {conflict && (
            <Alert
              type="warning"
              showIcon
              className="toa-alert"
              title="This note changed since it was loaded, so the table was not inserted."
              description="Reload the note to get the latest revision, then insert the table again."
              action={
                <Button
                  size="small"
                  onClick={() => {
                    setConflict(false);
                    onReload();
                  }}
                >
                  Reload
                </Button>
              }
            />
          )}

          {t!.cases.length > 0 && (
            <>
              <h4 className="toa-group">Cases</h4>
              <ul className="toa-list" aria-label="Cases cited">
                {t!.cases.map((c) => (
                  <li key={c.authority_id}>
                    <RefLink to={c.url} title="Open this authority">
                      <Citation markdown={c.citation_markdown} />
                    </RefLink>
                    <div className="toa-meta muted">
                      {c.pinpoints.length > 0 && <span>{c.pinpoints.join(", ")} · </span>}
                      <span className="num">Cited {times(c.cited_count)}</span>
                    </div>
                    <Warnings list={c.warnings} />
                  </li>
                ))}
              </ul>
            </>
          )}

          {t!.legislation.length > 0 && (
            <>
              <h4 className="toa-group">Legislation</h4>
              <ul className="toa-list" aria-label="Legislation cited">
                {t!.legislation.map((l) => (
                  <li key={l.instrument_id}>
                    <RefLink to={l.url} title="Open this legislation">
                      <Citation markdown={l.citation_markdown} />
                    </RefLink>
                    <div className="toa-meta muted">
                      {l.sections.length > 0 && <span>{l.sections.join(", ")} · </span>}
                      <span className="num">Cited {times(l.cited_count)}</span>
                    </div>
                    <Warnings list={l.warnings} />
                  </li>
                ))}
              </ul>
            </>
          )}

          {t!.unresolved.length > 0 && (
            <>
              <h4 className="toa-group">Unresolved citations</h4>
              <p className="muted toa-note">
                These links look like citations but do not match a saved authority or section in this proceeding.
              </p>
              <ul className="toa-list" aria-label="Unresolved citations">
                {t!.unresolved.map((u, i) => (
                  <li key={`${u.href}-${i}`}>
                    <span className="warn-line toa-warn">
                      <span className="dot m-err" aria-hidden /> Not found here:
                    </span>{" "}
                    <span>{u.text || "(no link text)"}</span>
                    <div className="toa-meta muted mono toa-href" title={u.href}>
                      {u.href}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </PanelSection>
  );
}

function times(n: number) {
  return n === 1 ? "once" : `${n} times`;
}

/** A McGill-style citation from its Markdown form: only `*…*` italics are rendered. */
function Citation({ markdown }: { markdown: string }) {
  const parts = markdown.split(/(\*[^*]+\*)/g).filter(Boolean);
  return (
    <>
      {parts.map((p, i) =>
        p.length > 2 && p.startsWith("*") && p.endsWith("*") ? <i key={i}>{p.slice(1, -1)}</i> : <span key={i}>{p}</span>,
      )}
    </>
  );
}

function Warnings({ list }: { list: string[] }) {
  if (!list.length) return null;
  return (
    <ul className="toa-warnings" aria-label="Warnings">
      {list.map((w) => (
        <li key={w} className="warn-line toa-warn">
          <span className={`dot ${warningLevel(w) === "bad" ? "m-err" : "m-warn"}`} aria-hidden />
          <span>
            {warningLevel(w) === "bad" ? "Caution: " : "Check: "}
            {w}
          </span>
        </li>
      ))}
    </ul>
  );
}
