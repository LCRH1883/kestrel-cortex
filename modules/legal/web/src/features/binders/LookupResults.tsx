import { FileSearchOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Spin, Table, Tooltip } from "antd";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLookupUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { EditionState } from "./binderParts";
import { selectableRow, withMenu } from "./rows";
import { LEAF_KIND_LABEL, claimId, readerUrl, type Candidate, type Interpretation, type ResolveResult } from "./types";

/** Claim ids a document is used in, each once. */
export function claimIds(uses: { local_id?: string; claim?: string }[] | undefined): string[] {
  return [...new Set((uses ?? []).map(claimId).filter((x): x is string => !!x))];
}

export const INTERPRETATION_LABEL: Record<Interpretation, string> = {
  "PDF page": "PDF page",
  "printed page label": "Printed page label",
  "physical leaf": "Binder leaf",
  "physical leaf or printed page label": "Binder leaf or printed label",
};

function Meaning({ value }: { value?: Interpretation | null }) {
  if (!value) return null;
  return (
    <Tooltip title="What the number you typed was matched against">
      <span className="muted" tabIndex={0}>
        Matched as {INTERPRETATION_LABEL[value].toLowerCase()}
      </span>
    </Tooltip>
  );
}

/** Centre, while a lookup is active: what was found, then the matching binder locations. */
export function LookupResults({
  code,
  result,
  pending,
  error,
  selected,
  onSelect,
  menuFor,
}: {
  code: string;
  result?: ResolveResult;
  pending: boolean;
  error: unknown;
  selected: number | null;
  onSelect: (c: Candidate) => void;
  /** The context menu of one binder location. */
  menuFor: (c: Candidate) => ContextMenuItem[];
}) {
  const navigate = useNavigate();
  if (pending) return <div className="u4-empty"><Spin /></div>;
  if (error) return <Alert type="error" banner showIcon title="Lookup failed" description={String(error)} />;
  if (!result) return null;

  const item = result.item;
  return (
    <div aria-live="polite" className="u4-results">
      {result.kind === "forward" && item && (
        <div className="u4-result-line u4-nowrap">
          <RefLink to={evidenceUrl(code, item.label)} title="Open the evidence details">
            <span className="mono">{item.label}</span>
          </RefLink>
          <span className="u4-ell u4-grow" title={item.title}>
            <RefLink to={evidenceUrl(code, item.label)} title="Open the evidence details">
              {item.title}
            </RefLink>
          </span>
          {item.aliases.map((a) => (
            <RefLink key={a.id} to={binderLookupUrl(code, a.label)} title="Look up this case label in the binders">
              <span className="mono muted">{a.label}</span>
            </RefLink>
          ))}
          {result.matched?.type === "court exhibit" && <span>{result.matched.text}</span>}
          {item.page && (
            <RefLink to={readerUrl(code, item.label, item.version ?? item.versions.at(-1) ?? null, item.page)} title="Open this page in the reader">
              <span className="mono muted">PDF p. {item.page}</span>
            </RefLink>
          )}
          <Button size="small" onClick={() => navigate(readerUrl(code, item.label, item.version ?? item.versions.at(-1) ?? null, item.page))}>
            Open page
          </Button>
          {claimIds(item.claim_uses).map((id) => (
            <Button key={id} size="small" onClick={() => navigate(`/c/${code}/claims/${encodeURIComponent(id)}`)}>
              Open claim {id}
            </Button>
          ))}
        </div>
      )}
      <p className="u4-result-msg">
        {result.kind === "none" ? (
          <><strong>Nothing found.</strong> <span className="muted">{result.message}</span></>
        ) : result.kind === "ambiguous" ? (
          <><strong>{result.candidates.length} matches.</strong> <span className="muted">{result.message}</span></>
        ) : (
          <>{result.message} <Meaning value={result.interpretation} /></>
        )}
      </p>
      {result.kind !== "none" && result.candidates.length > 0 && (
        <CandidateTable
          code={code}
          rows={result.candidates}
          pickList={result.kind === "ambiguous"}
          selected={selected}
          onSelect={onSelect}
          menuFor={menuFor}
        />
      )}
    </div>
  );
}

function CandidateTable({
  code,
  rows,
  pickList,
  selected,
  onSelect,
  menuFor,
}: {
  code: string;
  rows: Candidate[];
  pickList: boolean;
  selected: number | null;
  onSelect: (c: Candidate) => void;
  menuFor: (c: Candidate) => ContextMenuItem[];
}) {
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  return (
    <>
      <Table<Candidate>
        className="u4-table"
        size="small"
        rowKey="leaf_id"
        pagination={false}
        dataSource={rows}
        aria-label={pickList ? "Matching binder locations: pick one" : "Binder locations"}
        onRow={(r) => withMenu(selectableRow(r.leaf_id === selected, () => onSelect(r)), rowMenu.bind(() => menuFor(r)))}
        columns={[
          {
            title: "Binder · edition",
            key: "edition",
            width: 150,
            render: (_, r) => (
              <span>
                {r.binder} · <span className="num">ed. {r.edition}</span>{" "}
                <EditionState plain frozen={r.frozen} />
              </span>
            ),
          },
          { title: "Vol", dataIndex: "volume", className: "num", width: 46 },
          { title: "Tab", dataIndex: "tab", className: "num", width: 46 },
          { title: "Leaf", dataIndex: "leaf", className: "num bl-leaf", width: 56 },
          { title: "Printed", dataIndex: "printed_label", className: "num", width: 72, responsive: ["xl"], render: (v: string) => v || <span className="muted">–</span> },
          {
            title: "Source",
            key: "evidence",
            ellipsis: true,
            render: (_, r) =>
              r.label ? (
                <>
                <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
                  <span className="mono">
                    {r.label}
                    {r.version ? ` v${r.version}` : ""}
                  </span>
                </RefLink>
                {(r.alias || r.passage) && (
                  <div className="bl-alias"><span className="mono">{r.alias}</span>{r.passage && <>{r.alias && " · "}cited</>}</div>
                )}
                </>
              ) : (
                <span className="muted">{r.note || LEAF_KIND_LABEL[r.leaf_kind]}</span>
              ),
          },
          { title: "Page", dataIndex: "source_page", className: "num", width: 54, render: (v: number | null) => v ?? <span className="muted">–</span> },
          {
            title: "Matched as",
            key: "interp",
            width: 120,
            ellipsis: true,
            // Also in the summary line and the details panel; dropped first when space is short.
            responsive: ["xl"],
            render: (_, r) => (r.interpretation ? <span className="muted">{INTERPRETATION_LABEL[r.interpretation]}</span> : null),
          },
          {
            title: <span className="sr-only">Open</span>,
            key: "open",
            width: 44,
            align: "center",
            render: (_, r) =>
              r.label ? (
                <Tooltip title={`Open ${r.label} PDF page ${r.source_page ?? 1}`}>
                  <Button
                    size="small"
                    type="text"
                    icon={<FileSearchOutlined />}
                    onClick={(e) => {
                      e.stopPropagation();
                      navigate(readerUrl(code, r.label!, r.version, r.source_page));
                    }}
                    aria-label={`Open ${r.label} PDF page ${r.source_page ?? 1}`}
                  />
                </Tooltip>
              ) : null,
          },
        ]}
      />
      {rowMenu.menu}
    </>
  );
}
