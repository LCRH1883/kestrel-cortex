import { CloseOutlined, ExportOutlined, FileTextOutlined } from "@caseorg/ui/icons";
import type { UseQueryResult } from "@tanstack/react-query";
import { Button, Input } from "antd";
import type { ReactNode } from "react";
import { BrowserButtonPanel } from "@caseorg/core-web/features/capture/BrowserButton";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import type { ArgumentRow } from "../claims/legalApi";
import { canliiSearchUrl } from "./canlii";
import { SideMark } from "./caseLawParts";
import { arrowNav } from "./listNav";
import { ProposalsEntry } from "./research/proposalParts";
import { TreatmentListMarks } from "./research/treatmentParts";
import type { AuthorityRow } from "./types";

/** Left pane of Case law: one search and one list, then the arguments and the AI suggestions waiting for review. */
export function AuthorityList({
  code, scope, onScope, libraryCount, q, onSearch, listTools, list, rows, outsideFilters, onClearFilters,
  openId, onOpen, rowItems, canlii, onCloseCanlii, button, onCloseButton, args, argId, allArgs, onArgument, proposals, onProposals,
}: {
  code: string;
  scope: "case" | "library";
  onScope: (scope: "case" | "library") => void;
  libraryCount: number;
  q: string;
  onSearch: (q: string) => void;
  /** The list's sort and filter button. */
  listTools: ReactNode;
  list: UseQueryResult<AuthorityRow[]>;
  rows: AuthorityRow[];
  /** The open authority is listed although the filters leave it out. */
  outsideFilters: boolean;
  onClearFilters: () => void;
  /** The authority shown as selected. */
  openId?: number;
  onOpen: (id: number) => void;
  rowItems: (r: AuthorityRow) => ContextMenuItem[];
  /** "Search CanLII" is open (⋯). */
  canlii: boolean;
  onCloseCanlii: () => void;
  /** How to set up the browser button is open (⋯, ?button=1). */
  button: boolean;
  onCloseButton: () => void;
  args: UseQueryResult<ArgumentRow[]>;
  argId?: number;
  /** The table of all arguments is open. */
  allArgs: boolean;
  onArgument: (id?: number) => void;
  proposals: boolean;
  onProposals: () => void;
}) {
  const rowMenu = useContextMenuAt();
  const library = (text: string) => (
    <Button type="link" size="small" className="au-inline-btn" onClick={() => onScope("library")}>{text}</Button>
  );
  return (
    <>
      {button && (
        <section className="au-pane-tool" aria-label="Browser button">
          <div className="au-pane-tool-head">
            <b>Browser button</b>
            <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Hide the browser button steps" onClick={onCloseButton} />
          </div>
          <BrowserButtonPanel />
        </section>
      )}
      {canlii && (
        <section className="au-pane-tool" aria-label="Search CanLII">
          <div className="au-pane-tool-head">
            <b>Search CanLII</b>
            <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Close Search CanLII" onClick={onCloseCanlii} />
          </div>
          <Input.Search
            autoFocus
            defaultValue={q}
            aria-label="Search CanLII in your browser"
            placeholder="Words or a citation"
            enterButton={<ExportOutlined aria-label="Search CanLII" />}
            onSearch={(v) => {
              const t = v.trim();
              if (t) window.open(canliiSearchUrl(t), "_blank", "noopener,noreferrer");
            }}
          />
          <p className="au-sub">Opens CanLII in your own browser.</p>
        </section>
      )}
      <div className="au-search">
        <Input.Search
          key={q}
          allowClear
          aria-label="Search authorities"
          placeholder="Name, citation or court"
          title="Name, citation, court or proposition"
          defaultValue={q}
          onSearch={(v) => onSearch(v.trim())}
        />
        {listTools}
      </div>
      {list.isError && <p className="u5-hint">Could not load authorities: {list.error.message}</p>}
      {list.isPending && <p className="u5-hint">Loading…</p>}
      {list.isSuccess && outsideFilters && (
        <div role="status" className="u5-hint">
          Open authority shown outside filters.
          <Button size="small" type="link" onClick={onClearFilters}>Clear filters</Button>
        </div>
      )}
      {!list.isPending && !list.isError && rows.length === 0 && (
        <p className="u5-hint">
          {q
            ? scope === "case" && libraryCount > 0
              ? <>No match in this case for “{q}”. {library(`Show ${libraryCount} in library`)}</>
              : `No authority matches “${q}”.`
            : scope === "case" && libraryCount > 0
              ? <>No authorities used in this case yet. {library(`Browse library (${libraryCount})`)}</>
              : "No authorities yet."}
        </p>
      )}
      <div onKeyDown={arrowNav}>
        {rows.map((r) => {
          const cite = r.neutral_citation || r.reporter_citation || r.citation;
          return (
            <ListRow
              key={r.id}
              selected={r.id === openId}
              onClick={() => onOpen(r.id)}
              {...rowMenu.bind(() => rowItems(r))}
              title={<i title={r.style_of_cause}>{r.style_of_cause}</i>}
              trailing={r.use_count || r.case_note_count || r.treatment?.negative_count || r.treatment?.new_count ? (
                <>
                  <TreatmentListMarks t={r.treatment} />
                  {r.case_note_count > 0 && (
                    <span className="num muted au-note-count" title={`${r.case_note_count} note(s) for ${code}`}
                      aria-label={`${r.case_note_count} note(s) for ${code}`}>
                      <FileTextOutlined aria-hidden />{r.case_note_count}
                    </span>
                  )}
                  {r.use_count > 0 && (
                    <span className="num muted au-use-count" title={`Used ${r.use_count} time(s) in ${code}`}>
                      {r.use_count} {r.use_count === 1 ? "use" : "uses"}
                    </span>
                  )}
                </>
              ) : undefined}
              secondary={
                <span title={[cite, r.court].filter(Boolean).join(" · ")}>
                  <span className="mono">{cite}</span>{r.court && ` · ${r.court}`}
                </span>
              }
            />
          );
        })}
      </div>
      {rowMenu.menu}
      <div className="au-pane-rest">
        <PanelSection title="Arguments" count={args.data?.length} extra={
          <Button type="link" size="small" aria-label="All arguments" aria-current={allArgs ? "true" : undefined}
            onClick={() => onArgument()}>All</Button>}>
          <div className="au-flush" onKeyDown={arrowNav}>
            {args.isError && <p className="u5-hint">Could not load arguments: {args.error.message}</p>}
            {args.data?.map((x) => (
              <ListRow
                key={x.id}
                selected={x.id === argId}
                onClick={() => onArgument(x.id)}
                title={<span title={x.title}>{x.title}</span>}
                secondary={
                  <span className="au-arg-meta">
                    <SideMark side={x.side} /> {x.side_label} ·
                    <RefLink to={`${claimUrl(code, x.claim)}?tab=arguments`} title={`Open ${x.claim}'s arguments`}>
                      <span className="id">{x.claim}</span>
                    </RefLink>
                  </span>
                }
                withLinks
              />
            ))}
          </div>
        </PanelSection>
        <ProposalsEntry code={code} selected={proposals} onOpen={onProposals} />
      </div>
    </>
  );
}
