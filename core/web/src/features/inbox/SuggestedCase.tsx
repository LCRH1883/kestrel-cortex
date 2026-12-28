import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import { Fragment, type MouseEvent } from "react";
import { FolderOpenOutlined } from "@caseorg/ui/icons";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { takeOutOfCase } from "../correspondence/MoveToCase";
import { eitherCase, filedWords, type SuggestedCases } from "./caseHintWords";
import { subjectOf } from "./rowLinks";
import type { AssignResponse, InboxRow } from "./types";
import type { RowHints } from "./usePageHints";
import "./suggestedCase.css";

/** File one message in its suggested case, with an Undo in the note that says so. */
export function useFileSuggested(onFiled: (id: number) => void) {
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["inbox"] });
    void queryClient.invalidateQueries({ queryKey: ["correspondence"] });
  };
  const undo = useMutation({
    mutationFn: ({ code, label }: { code: string; label: string }) => takeOutOfCase(code, label, "Filing undone"),
    onSuccess: ({ not_released: held }, { code, label }) => {
      refresh();
      message.success({ key: `filed-${code}-${label}`, content: `${label} is back in To file.` });
      if (held?.length) {
        modal.info({
          title: `${label} can't be filed in another case yet`,
          content: <ul className="suggested-held">{held.map((why) => <li key={why}>{why}</li>)}</ul>,
        });
      }
    },
    onError: (e: Error, { code, label }) => {
      refresh();
      message.error({ key: `filed-${code}-${label}`, content: `Not undone. ${e.message}`, duration: 8 });
    },
  });
  const file = useMutation({
    mutationFn: ({ row, code }: { row: InboxRow; code: string }) => api<AssignResponse>("inbox/bulk", {
      method: "POST",
      body: JSON.stringify({ ids: [row.id], action: "assign", proceedings: [code] }),
    }),
    onSuccess: (done, { row, code }) => {
      // The number it has in the case, which can differ from the one it had in the Inbox: Undo needs this one.
      const label = done.cases?.[0]?.items[0]?.label ?? row.label;
      const key = `filed-${code}-${label}`;
      onFiled(row.id);
      refresh();
      message.success({
        key, duration: 10,
        content: <>{filedWords(label, code, !!row.has_attachments)}{" "}
          <Button type="link" size="small" className="suggested-undo" aria-label={`Undo filing ${label} in ${code}`}
            onClick={() => { message.loading({ key, content: "Undoing…", duration: 0 }); undo.mutate({ code, label }); }}>
            Undo
          </Button></>,
      });
    },
    onError: (e: Error) => { refresh(); message.error(e.message, 8); },
  });
  const busy = file.isPending ? file.variables.row.id : null;
  return {
    /** The message being filed now. */
    busy,
    file: (row: InboxRow, code: string) => { if (busy === null) file.mutate({ row, code }); },
  };
}

/** The Suggested case cell: the case, why, and File; two equal cases and Choose; or that nothing suggests one. */
export function SuggestedCase({ row, hints, filing, onChoose }: {
  row: InboxRow;
  hints: RowHints;
  filing: ReturnType<typeof useFileSuggested>;
  onChoose: (id: number) => void;
}) {
  const found: SuggestedCases | null | undefined = hints.of(row.id);
  if (found === undefined) {
    return hints.loading ? <span className="suggested-wait"><span className="sr-only">Looking for a case</span></span> : null;
  }
  if (!found) return <span className="muted">No suggestion</span>;
  const subject = subjectOf(row);
  const [code] = found.codes;
  const clear = found.codes.length === 1;
  const press = (act: () => void) => (e: MouseEvent<HTMLElement>) => {
    e.stopPropagation(); // the row itself opens the message
    // The button leaves with its row: keep the keyboard in the list.
    if (clear) e.currentTarget.closest<HTMLElement>(".inbox-table")?.focus({ preventScroll: true });
    act();
  };
  return (
    <div className="suggested-case" title={found.why}>
      <span className="inbox-cell">
        <span className="suggested-codes">
          {found.codes.map((c, i) => (
            <Fragment key={c}>
              {i > 0 && (i === found.codes.length - 1 ? " or " : ", ")}
              <RefLink className="id" to={`/c/${c}`} title={`Open ${c}`}>{c}</RefLink>
            </Fragment>
          ))}
        </span>
        <span className="inbox-cell-more"><span className="cell-ellipsis">{found.short}</span></span>
      </span>
      {clear ? (
        <Button size="small" icon={<FolderOpenOutlined aria-hidden />} title={found.why} loading={filing.busy === row.id}
          aria-label={`File ${subject} in ${code}`} onClick={press(() => filing.file(row, code))}>File</Button>
      ) : (
        <Button size="small" type="text" title={found.why} aria-label={`Choose ${eitherCase(found.codes)} for ${subject}`}
          onClick={press(() => onChoose(row.id))}>Choose</Button>
      )}
    </div>
  );
}
