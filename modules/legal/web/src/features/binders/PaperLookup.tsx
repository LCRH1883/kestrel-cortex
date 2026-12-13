import { FileSearchOutlined, SearchOutlined } from "@ant-design/icons";
import { Alert, Button, Input, InputNumber, Select, Spin, Table, Tooltip } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { binderLookupUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { Field, StatusDot, location } from "./EditionPanel";
import { selectableRow, withMenu } from "./rows";
import { LEAF_KIND_LABEL, claimId, readerUrl, type Candidate, type Interpretation, type ResolveResult } from "./types";

type NumberMeaning = "leaf" | "printed" | "unsure";

const MEANING_HELP: Record<NumberMeaning, string> = {
  leaf: "Binder leaf: the physical sheet's position in the volume",
  printed: "Printed page label: the number printed on the page",
  unsure: "Not sure: try both and show each match",
};

/** Left panel, top: one box for any lookup (label and page, exhibit, or a paper location). */
export function LookupBox({ code, query, onQuery }: { code: string; query: string; onQuery: (q: string) => void }) {
  const [text, setText] = useState(query);
  useEffect(() => setText(query), [query]);
  return (
    <form
      role="search"
      className="u4-lookup"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onQuery(text.trim());
      }}
    >
      <label htmlFor="bl-text" className="u4-sr">
        Find a page on paper
      </label>
      <Input
        id="bl-text"
        className="mono"
        allowClear
        prefix={<SearchOutlined aria-hidden className="muted" />}
        placeholder="Document and page, or volume, tab and leaf"
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (!e.target.value && query) onQuery(""); // the clear (×) button ends the lookup
        }}
      />
      <p className="muted u4-help">
        Evidence or {code} label and page, an exhibit, or volume / tab / leaf. Exact match only, no AI. Enter to find.
      </p>
    </form>
  );
}

/** Left panel section: the same lookup built from fields. */
export function FieldLookup({ code, onQuery }: { code: string; onQuery: (q: string) => void }) {
  const [edition, setEdition] = useState<number | null>(null);
  const [volume, setVolume] = useState<number | null>(null);
  const [tab, setTab] = useState("");
  const [number, setNumber] = useState<number | null>(null);
  const [meaning, setMeaning] = useState<NumberMeaning>("leaf");
  const [label, setLabel] = useState("");
  const [page, setPage] = useState<number | null>(null);

  function submitPaper() {
    const parts: string[] = [];
    if (edition) parts.push(`edition ${edition}`);
    if (volume) parts.push(`vol ${volume}`);
    if (tab.trim()) parts.push(`tab ${tab.trim()}`);
    if (number) parts.push(meaning === "leaf" ? `leaf ${number}` : meaning === "printed" ? `printed ${number}` : `page ${number}`);
    if (parts.length) onQuery(parts.join(" "));
  }

  return (
    <>
      <form
        className="u4-form"
        aria-label="Find by paper location"
        onSubmit={(e) => {
          e.preventDefault();
          submitPaper();
        }}
      >
        <div className="u4-sub">By paper location</div>
        <div className="u4-grid">
          <Field label="Edition (optional)" htmlFor="bl-edition">
            <InputNumber id="bl-edition" size="small" className="num" min={1} value={edition} onChange={setEdition} style={{ width: "100%" }} />
          </Field>
          <Field label="Volume" htmlFor="bl-volume">
            <InputNumber id="bl-volume" size="small" className="num" min={1} value={volume} onChange={setVolume} style={{ width: "100%" }} />
          </Field>
          <Field label="Tab" htmlFor="bl-tab">
            <Input id="bl-tab" size="small" className="num" value={tab} onChange={(e) => setTab(e.target.value)} />
          </Field>
          <Field label="Number" htmlFor="bl-number">
            <InputNumber id="bl-number" size="small" className="num" min={1} value={number} onChange={setNumber} style={{ width: "100%" }} />
          </Field>
          <Field label="The number is a" htmlFor="bl-meaning" wide>
            <Select
              id="bl-meaning"
              size="small"
              value={meaning}
              onChange={setMeaning}
              options={[
                { value: "leaf", label: "Binder leaf" },
                { value: "printed", label: "Printed page label" },
                { value: "unsure", label: "Not sure" },
              ]}
            />
          </Field>
        </div>
        <p className="muted u4-help">{MEANING_HELP[meaning]}</p>
        <div>
          <Button size="small" htmlType="submit">
            Find
          </Button>
        </div>
      </form>
      <form
        className="u4-form"
        aria-label="Find by evidence label"
        onSubmit={(e) => {
          e.preventDefault();
          if (label.trim()) onQuery(page ? `${label.trim()} p ${page}` : label.trim());
        }}
      >
        <div className="u4-sub">By evidence label</div>
        <div className="u4-grid">
          <Field label={`Evidence label, ${code} case label or exhibit`} htmlFor="ev-label" wide>
            <Input id="ev-label" size="small" className="mono" placeholder="Evidence label, case label or exhibit" value={label} onChange={(e) => setLabel(e.target.value)} />
          </Field>
          <Field label="PDF page (optional)" htmlFor="ev-page">
            <InputNumber id="ev-page" size="small" className="num" min={1} value={page} onChange={setPage} style={{ width: "100%" }} />
          </Field>
        </div>
        <p className="muted u4-help">Shows every binder leaf where the document is printed in {code}.</p>
        <div>
          <Button size="small" htmlType="submit">
            Find
          </Button>
        </div>
      </form>
    </>
  );
}

/** Claim ids a document is used in, each once. */
function claimIds(uses: { local_id?: string; claim?: string }[] | undefined): string[] {
  return [...new Set((uses ?? []).map(claimId).filter((x): x is string => !!x))];
}

const INTERPRETATION_LABEL: Record<Interpretation, string> = {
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
  if (pending) return <Spin style={{ margin: 16 }} />;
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
          <>
            <span className="dot" aria-hidden /> Nothing found. <span className="muted">{result.message}</span>
          </>
        ) : result.kind === "ambiguous" ? (
          <>
            <span className="dot u4-dot-draft" aria-hidden /> {result.candidates.length} matches.{" "}
            <span className="muted">{result.message}</span>
          </>
        ) : (
          <>
            {result.message} <Meaning value={result.interpretation} />
          </>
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
            ellipsis: true,
            render: (_, r) => (
              <span>
                {r.binder} · <span className="num">ed. {r.edition}</span>{" "}
                <span className={`dot ${r.frozen ? "u4-dot-frozen" : "u4-dot-draft"}`} title={r.frozen ? "Frozen" : "Draft"} aria-label={r.frozen ? "Frozen" : "Draft"} />
              </span>
            ),
          },
          { title: "Vol", dataIndex: "volume", className: "mono", width: 48 },
          { title: "Tab", dataIndex: "tab", className: "mono", width: 48 },
          { title: "Leaf", dataIndex: "leaf", className: "mono", width: 56, render: (v: number) => <strong>{v}</strong> },
          { title: "Printed", dataIndex: "printed_label", className: "mono", width: 68, render: (v: string) => v || <span className="muted">–</span> },
          {
            title: "Source",
            key: "evidence",
            ellipsis: true,
            render: (_, r) =>
              r.label ? (
                <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
                  <span className="mono">
                    {r.label}
                    {r.version ? ` v${r.version}` : ""}
                    {r.alias && <span className="muted"> · {r.alias}</span>}
                    {r.passage && <span className="muted"> · cited</span>}
                  </span>
                </RefLink>
              ) : (
                <span className="muted">{r.note || LEAF_KIND_LABEL[r.leaf_kind]}</span>
              ),
          },
          { title: "Page", dataIndex: "source_page", className: "mono", width: 52, render: (v: number | null) => v ?? <span className="muted">–</span> },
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
            title: <span className="u4-sr">Open</span>,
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

/** Right: one lookup match. */
export function CandidateDetails({
  code,
  candidate: r,
  onShowInMap,
}: {
  code: string;
  candidate: Candidate;
  onShowInMap: (c: Candidate) => void;
}) {
  const navigate = useNavigate();
  return (
    <>
      <div className="u4-sec-title">
        <strong className="num">Leaf {r.leaf}</strong>
        <span className="muted">
          {r.binder} · edition <span className="num">{r.edition}</span>
        </span>
      </div>
      <PropertyList>
        <Prop label="Location">
          <span className="mono">{location(r)}</span>
        </Prop>
        <Prop label="Edition">
          <RefLink to={binderLookupUrl(code, "", r.edition_id)} title="Show this edition">
            <span className="num">{r.edition}</span>
          </RefLink>{" "}
          <StatusDot frozen={r.frozen} />
        </Prop>
        <Prop label="Printed label">{r.printed_label ? <span className="mono">{r.printed_label}</span> : null}</Prop>
        <Prop label="Type">{LEAF_KIND_LABEL[r.leaf_kind]}</Prop>
        {r.label && (
          <Prop label="Source">
            <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
              <span className="mono">
                {r.label}
                {r.version ? ` v${r.version}` : ""}
              </span>
            </RefLink>
          </Prop>
        )}
        {(r.alias || r.aliases.length > 0) && (
          <Prop label="Case labels">
            <span className="mono">
              {[r.alias, ...r.aliases.filter((a) => a !== r.alias)].filter(Boolean).map((a, i) => (
                <span key={a}>
                  {i > 0 && ", "}
                  {r.label ? (
                    <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
                      {a}
                    </RefLink>
                  ) : (
                    a
                  )}
                </span>
              ))}
            </span>
          </Prop>
        )}
        {r.title && (
          <Prop label="Document">
            {r.label ? (
              <RefLink to={evidenceUrl(code, r.label)} title="Open the evidence details">
                {r.title}
              </RefLink>
            ) : (
              r.title
            )}
          </Prop>
        )}
        <Prop label="PDF page">
          {r.source_page != null && r.label ? (
            <RefLink to={readerUrl(code, r.label, r.version, r.source_page)} title="Open this page in the reader">
              <span className="mono">{r.source_page}</span>
            </RefLink>
          ) : r.source_page != null ? (
            <span className="mono">{r.source_page}</span>
          ) : null}
        </Prop>
        {r.interpretation && <Prop label="Matched as">{INTERPRETATION_LABEL[r.interpretation]}</Prop>}
        {r.passage && <Prop label="Passage">Cited passage</Prop>}
        {r.note && <Prop label="Note">{r.note}</Prop>}
      </PropertyList>
      <div className="u4-actions">
        {r.label && (
          <Button size="small" type="primary" onClick={() => navigate(readerUrl(code, r.label!, r.version, r.source_page))}>
            Open page
          </Button>
        )}
        <Button size="small" onClick={() => onShowInMap(r)}>
          Show in leaf map
        </Button>
        {claimIds(r.claim_uses).map((id) => (
          <Button key={id} size="small" onClick={() => navigate(`/c/${code}/claims/${encodeURIComponent(id)}`)}>
            Open claim {id}
          </Button>
        ))}
      </div>
    </>
  );
}
