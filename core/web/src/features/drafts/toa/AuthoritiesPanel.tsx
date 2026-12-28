import { CopyOutlined, VerticalAlignBottomOutlined, VerticalAlignTopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Spin } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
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

  const actions = !!count && (
    <span className="toa-actions">
      <Button size="small" icon={<CopyOutlined />} title="Copy the table as plain text" onClick={() => void copy("text")}>Copy</Button>
      <MoreMenu
        label="More for the table of authorities"
        items={[
          { key: "md", label: "Copy as Markdown", icon: <CopyOutlined />, onSelect: () => void copy("markdown") },
          ...(format === "docx" ? [] : (["end", "start"] as const).map((at) => ({
            key: at,
            label: `Insert at the ${at}`,
            icon: at === "end" ? <VerticalAlignBottomOutlined /> : <VerticalAlignTopOutlined />,
            disabled: !!insertBlocked || insert.isPending,
            reason: insertBlocked ?? "Inserting…",
            onSelect: () => insert.mutate(at),
          }))),
        ]}
      />
    </span>
  );

  return (
    <PanelSection title="Table of authorities" count={count} extra={actions}>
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
          <p>
            {format === "docx"
              ? "Links to a saved case or a legislation section are listed here, with a table to copy."
              : <>Type <code>/cite</code> in the text to insert a case or a legislation section. The table is built from them.</>}
          </p>
        </div>
      ) : (
        <div className="toa">
          {format === "docx" && <p className="muted toa-note">Copy the table, then paste it into the Word file.</p>}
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
