import { AiIcon, ArrowLeftOutlined, FileTextOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import { Link, useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../claims/menuKit";
import { proposalItems } from "./researchMenus";
import { arrowNav } from "../listNav";
import "./research.css";
import { ResearchReader } from "./ResearchReader";
import { pinpointLabel, type Proposal } from "./types";
import { type Update, FILTERS, readFilter, when, useProposals, useSelected, StatusFlag, SavedMarker, ForLinks, aiName, without } from "./proposalParts";
import { AiWritten } from "./ProposalReviewPanel";

export { ProposalReviewPanel } from "./ProposalReviewPanel";

export function ProposalsCentre({ code, params, update, pageItems }: {
  code: string; params: URLSearchParams; update: Update;
  /** The entries of Case law's ⋯ menu, the same on every view. */
  pageItems: ContextMenuItem[];
}) {
  const more = <MoreMenu label="More case law actions" items={pageItems} />;
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const filter = readFilter(params);
  const list = useProposals(code, filter);
  const sel = useSelected(code, params);
  const textOpen = params.get("ptext") === "1";

  if (sel.id) {
    const p = sel.proposal;
    return (
      <>
        <PageHeader
          lead={<Link to={`?${without(params, ["prop", "ptext"])}`} className="rs-back"><ArrowLeftOutlined aria-hidden /> AI suggestions</Link>}
          title={<i>{p?.name || p?.citation || "Suggestion"}</i>} name={p?.name || p?.citation || undefined}
          actions={<>
            {p && (
              <Button icon={<FileTextOutlined />} onClick={() => update({ ptext: textOpen ? undefined : "1" })}>
                {textOpen ? "Hide text" : "Open text"}
              </Button>
            )}
            {more}
          </>} />
        <div className="au-scroll">
          {sel.pending ? (
            <div className="rs-block">
              <Skeleton active />
            </div>
          ) : !p ? (
            <p className="u5-hint rs-pad">This suggestion was not found.</p>
          ) : (
            <>
              <ProposalDetail code={code} p={p} />
              {textOpen && (
                <>
                  <div className="au-head">Text</div>
                  <ResearchReader code={code} citation={p.citation} />
                </>
              )}
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader title="AI suggestions" sub="Authorities an AI proposed. Nothing is saved until you accept it." actions={more} />
      <PageTabs>
        <ViewTabs label="Show" active={filter} onSelect={(v) => update({ pf: v === "pending" ? undefined : v }, true)}
          tabs={FILTERS.map((f) => ({ key: f.value, label: f.label, count: f.value === filter ? list.data?.results.length ?? null : null }))} />
      </PageTabs>
      <div className="au-scroll">
        {list.isPending ? (
          <p className="u5-hint rs-pad">Loading…</p>
        ) : list.isError ? (
          <div className="rs-pad">
            <Alert type="error" showIcon title="Could not load AI suggestions" description={list.error.message} />
          </div>
        ) : (
          <>
            {list.data.results.length === 0 && (filter === "pending"
              ? <EmptyState icon={<AiIcon />} title="Nothing to review">When an AI proposes an authority, it shows here.</EmptyState>
              : <EmptyState title={filter === "all" ? "No suggestions yet" : `None ${filter}`} />)}
            {menu}
            <div onKeyDown={arrowNav} className="rs-list">
              {list.data.results.map((p) => (
                <ListRow
                  key={p.id}
                  {...bind(() =>
                    proposalItems(kit, code, p, {
                      onReview: () => update({ prop: String(p.id), ptext: undefined }),
                      go: navigate,
                    }),
                  )}
                  className="rs-row"
                  withLinks
                  onClick={() => update({ prop: String(p.id), ptext: undefined })}
                  title={<i title={p.name || p.citation}>{p.name || p.citation}</i>}
                  meta={<span className="mono">{p.citation}</span>}
                  trailing={
                    <span className="rs-row-flags">
                      {p.existing && <SavedMarker code={code} existing={p.existing} />}
                      <StatusFlag status={p.status} />
                    </span>
                  }
                  secondary={
                    <>
                      <span className="rs-line">
                        {[p.court, formatDate(p.date)].filter(Boolean).join(" · ")}
                        {(p.court || p.date) && " · "}
                        <AiIcon aria-hidden /> {aiName(p)} · <span className="num">{when(p.created_at)}</span>
                      </span>
                      <span className="rs-line">
                        For: <ForLinks code={code} p={p} />
                      </span>
                    </>
                  }
                />
              ))}
            </div>
          </>
        )}
      </div>
    </>
  );
}

function ProposalDetail({ code, p }: { code: string; p: Proposal }) {
  return (
    <div className="rs-prop">
      <div className="rs-doc-head">
        <div className="rs-doc-name">{p.name || p.citation}</div>
        <div className="mono">{p.citation}</div>
        <div className="muted">
          {p.court}
          {p.date && (
            <>
              {p.court && " · "}Decided {formatDate(p.date)}
            </>
          )}
        </div>
        <div className="rs-doc-links">
          {p.official_url && (
            <a href={p.official_url} target="_blank" rel="noopener noreferrer" title={p.official_url} className="rs-ext">
              Official source
            </a>
          )}
          {p.canlii_url && (
            <a href={p.canlii_url} target="_blank" rel="noopener noreferrer" title={p.canlii_url} className="rs-ext">
              Open on CanLII
            </a>
          )}
          {p.existing && <SavedMarker code={code} existing={p.existing} />}
        </div>
      </div>
      <PropertyList>
        <Prop label="Status">
          <StatusFlag status={p.status} />
          {p.decided_at && (
            <span className="muted">
              {" "}
              · <span className="num">{when(p.decided_at)}</span>
            </span>
          )}
        </Prop>
        {p.authority_id && (
          <Prop label="Authority">
            <RefLink to={authorityUrl(code, p.authority_id)} title="Open the saved authority">
              Open the authority
            </RefLink>
          </Prop>
        )}
        <Prop label="For">
          <ForLinks code={code} p={p} />
        </Prop>
        <Prop label="Suggested by">
          <AiIcon aria-hidden /> {aiName(p)}
        </Prop>
        <Prop label="When">
          <span className="num">{when(p.created_at)}</span>
        </Prop>
      </PropertyList>
      <AiWritten title="Why the AI suggests it">
        <div className="au-text">{p.why || <span className="muted">No reason given.</span>}</div>
      </AiWritten>
      <AiWritten title={`Suggested pinpoints (${p.suggested_pinpoints.length})`}>
        {p.suggested_pinpoints.length === 0 ? (
          <span className="muted">None suggested.</span>
        ) : (
          <ul className="rs-pins">
            {p.suggested_pinpoints.map((pin, i) => (
              <li key={i}>
                <span className="mono rs-pin-label">{pinpointLabel(pin)}</span> {pin.proposition}
              </li>
            ))}
          </ul>
        )}
      </AiWritten>
    </div>
  );
}
