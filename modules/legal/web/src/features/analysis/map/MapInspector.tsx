import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { sourceWhere } from "@caseorg/core-web/features/chronology/types";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { analysisMapUrl } from "@caseorg/ui/links/urls";
import { AimOutlined, NodeExpandOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { Link } from "react-router-dom";
import { Button } from "antd";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { shownWords } from "@caseorg/viewers/pdf/cite";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { Dot, TextAction } from "../../claims/ui";
import type { GraphEdge, GraphNode, GraphSource, PathResult } from "../api";
import { DIRECTION_TEXT, FAMILIES, hrefTarget, KIND_LABEL, meaning, nodeText } from "./model";
import { ReviewState } from "./ReviewState";

export interface PathState {
  from: string;
  to: string;
  result?: PathResult;
  error?: string;
  active: number;
}

interface Props {
  code: string;
  selected?: string;
  nodes: Map<string, GraphNode>;
  edges: Map<string, GraphEdge>;
  /** Edges drawn on the map (for a node's connections list). */
  visibleEdges: GraphEdge[];
  roots: string[];
  pinned: Set<string>;
  path?: PathState;
  onSelect: (id: string) => void;
  onExpand: (id: string) => void;
  onRemoveRoot: (id: string) => void;
  onFindFrom: (id: string) => void;
  onUnpin: (id: string) => void;
  onPathActive: (i: number) => void;
  onClearPath: () => void;
}

const familyLabel = (f: string) => FAMILIES.find((x) => x.value === f)?.label ?? f;

/** Right panel "Details": paths found, then the selected record or connection. */
export function MapInspector(props: Props) {
  const { selected, nodes, edges } = props;
  const node = selected ? nodes.get(selected) : undefined;
  const edge = selected && !node ? edges.get(selected) : undefined;
  return (
    <div className="mp-inspector">
      {props.path && <PathList {...props} path={props.path} />}
      {node ? (
        <NodeView {...props} node={node} />
      ) : edge ? (
        <EdgeView {...props} edge={edge} />
      ) : (
        <p className="u5-hint">Select a record or a connection to see what it is, the cases that see it and its sources.</p>
      )}
    </div>
  );
}

function SourceRows({ sources }: { sources: GraphSource[] }) {
  const src = useSourceParams();
  if (!sources.length) return <div className="an-pad an-none">No source passage recorded for this connection.</div>;
  return (
    <ul className="an-uses an-pad">
      {sources.map((s, i) => {
        const d = DIRECTION_TEXT[s.direction] ?? { dot: "context", label: s.direction };
        const open = src.label === s.label && src.anchor === s.anchor_id;
        return (
          <li key={`${s.anchor_id}-${i}`} className="mp-source">
            <button type="button" className={`cl-act${open ? " is-on" : ""}`} aria-pressed={open}
              onClick={() => src.open({ label: s.label, v: s.version, page: s.page_start ?? 1, anchor: s.anchor_id })}>
              <Dot kind={d.dot} label={d.label} />
              <span>{d.label}</span>
              <span className="mono">{s.label} {sourceWhere(s)}</span>
            </button>
            {s.quote && <div className="quote mp-quote">“{shownWords(s, 280)}”</div>}
            {s.note && <div className="an-note">{s.note}</div>}
          </li>
        );
      })}
    </ul>
  );
}

function Cases({ codes }: { codes: string[] }) {
  return <>{codes.map((c, i) => <span key={c}>{i > 0 && ", "}<RefLink className="id" to={analysisMapUrl(c)}>{c}</RefLink></span>)}</>;
}

function OpenLink({ href }: { href: string }) {
  const src = useSourceParams();
  const url = new URL(href, window.location.origin);
  const label = url.searchParams.get("source");
  if (label) {
    return (
      <TextAction
        onClick={() =>
          src.open({
            label,
            v: Number(url.searchParams.get("v")) || 1,
            page: Number(url.searchParams.get("page")) || 1,
            anchor: Number(url.searchParams.get("anchor")) || undefined,
          })
        }
      >
        Open the source
      </TextAction>
    );
  }
  return <Link to={`${url.pathname}${url.search}`}>{hrefTarget(href)}</Link>;
}

/** Plain "2024-05-08" values in the chosen date style. */
const isoDates = (v: string) => (/^\d{4}-\d{2}-\d{2}$/.test(v) ? formatDate(v) : v);

function detailRows(detail: Record<string, unknown> | null | undefined) {
  if (!detail) return null;
  return Object.entries(detail)
    .filter(([, v]) => v !== null && v !== "" && (typeof v === "string" || typeof v === "number" || typeof v === "boolean"))
    .map(([k, v]) => (
      <Prop key={k} label={k === "date_label" ? "Date" : k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " ")}>
        {typeof v === "boolean" ? (v ? "Yes" : "No") : typeof v === "string" ? dateText(isoDates(v)) : String(v)}
      </Prop>
    ));
}

function NodeView({ node, visibleEdges, nodes, roots, pinned, onSelect, onExpand, onRemoveRoot, onFindFrom, onUnpin }: Props & { node: GraphNode }) {
  const connections = visibleEdges.filter((e) => e.source === node.id || e.target === node.id);
  const isRoot = roots.includes(node.id);
  return (
    <>
      <ItemHead
        meta={`${KIND_LABEL[node.kind] ?? node.kind}${isRoot ? " · starting point" : ""}`}
        title={node.label}
        status={(node.review_status || node.dispute_state) && <ReviewState review={node.review_status} dispute={node.dispute_state} />}
        actions={<>
          <Button icon={<NodeExpandOutlined />} onClick={() => onExpand(node.id)} disabled={isRoot}
            title={isRoot ? "Already a starting point" : undefined}>Expand</Button>
          <Button icon={<AimOutlined />} onClick={() => onFindFrom(node.id)}>Find path from here</Button>
        </>}
      />
      {((isRoot && roots.length > 1) || pinned.has(node.id) || node.href) && (
        <div className="an-actions mp-more">
          {node.href && <OpenLink href={node.href} />}
          {isRoot && roots.length > 1 && <TextAction onClick={() => onRemoveRoot(node.id)}>Remove starting point</TextAction>}
          {pinned.has(node.id) && <TextAction icon={<PushpinOutlined />} onClick={() => onUnpin(node.id)}>Unpin</TextAction>}
        </div>
      )}
      <PanelSection title="Record">
        <PropertyList>
          {node.sublabel && node.sublabel !== node.detail?.date_label && <Prop label="About">{dateText(node.sublabel)}</Prop>}
          <Prop label="Cases"><Cases codes={node.cases} /></Prop>
          {pinned.has(node.id) && <Prop label="Layout">Pinned where you placed it</Prop>}
          {detailRows(node.detail)}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Connections on the map" count={connections.length}>
        {connections.length === 0 && <div className="an-pad an-none">None within these filters.</div>}
        {connections.map((e) => {
          const out = e.source === node.id;
          const other = out ? e.target : e.source;
          return (
            <ListRow
              key={e.id}
              onClick={() => onSelect(e.id)}
              title={`${out ? "→" : "←"} ${nodeText(nodes.get(other), other)}`}
              meta={`${e.label || meaning(e.kind)}${e.dispute_state === "disputed" ? " · disputed" : ""}`}
            />
          );
        })}
      </PanelSection>
    </>
  );
}

function EdgeView({ edge, nodes, onSelect }: Props & { edge: GraphEdge }) {
  const from = nodes.get(edge.source);
  const to = nodes.get(edge.target);
  return (
    <>
      <ItemHead
        meta="Connection"
        title={edge.label || meaning(edge.kind)}
        status={<ReviewState review={edge.review_status} dispute={edge.dispute_state} recorded />}
      >
        <p className="an-note">
          {nodeText(from, edge.source)} {meaning(edge.kind)} {nodeText(to, edge.target).replace(/\.$/, "")}.
        </p>
      </ItemHead>
      <PanelSection title="Connection">
        <PropertyList>
          <Prop label="From">
            <button type="button" className="tl-link" onClick={() => onSelect(edge.source)}>{nodeText(from, edge.source)}</button>
          </Prop>
          <Prop label="To">
            <button type="button" className="tl-link" onClick={() => onSelect(edge.target)}>{nodeText(to, edge.target)}</button>
          </Prop>
          <Prop label="Family">{familyLabel(edge.family)}</Prop>
          <Prop label="Cases"><Cases codes={edge.cases} /></Prop>
          {edge.proponent !== undefined && <Prop label="Put forward by">{edge.proponent || null}</Prop>}
          {edge.explanation && <Prop label="Explanation">{edge.explanation}</Prop>}
        </PropertyList>
      </PanelSection>
      {edge.sources !== undefined && (
        <PanelSection title="Sources" count={edge.sources.length}>
          <SourceRows sources={edge.sources} />
        </PanelSection>
      )}
    </>
  );
}

function PathList({ path, nodes, edges, selected, onSelect, onPathActive, onClearPath }: Props & { path: PathState }) {
  const paths = path.result?.paths ?? [];
  return (
    <PanelSection title="Paths" count={path.result ? paths.length : undefined}
      extra={<TextAction onClick={onClearPath}>Clear</TextAction>}>
      <div className="an-pad" aria-live="polite">
        <p className="mp-path-ends">
          From <b>{nodeText(nodes.get(path.from), path.from)}</b> to <b>{nodeText(nodes.get(path.to), path.to)}</b>
        </p>
        {path.error ? (
          <p className="an-note">{path.error}</p>
        ) : !path.result ? (
          <p className="an-note">Searching…</p>
        ) : paths.length === 0 ? (
          <p className="an-note mp-path-none">{path.result.message || "No eligible connection within these filters."}</p>
        ) : (
          <>
            <p className="an-note">
              Shortest first, at most four steps. A path shows recorded links that can be followed; it is not a causal
              conclusion. A step walked against the recorded direction is marked and does not change what was recorded.
            </p>
            <ol className="mp-paths">
              {paths.map((p, i) => (
                <li key={i} className={i === path.active ? "mp-path is-on" : "mp-path"}>
                  <button type="button" className="cl-act mp-path-head" aria-pressed={i === path.active} onClick={() => onPathActive(i)}>
                    Path {i + 1} · {p.length} step{p.length === 1 ? "" : "s"}
                    {p.cases.length > 0 && <span className="mono"> · {p.cases.join(" ")}</span>}
                  </button>
                  {p.common_cases && (
                    <div className="cl-meta">
                      {p.common_cases.length
                        ? `Every step is visible in ${p.common_cases.join(" and ")}.`
                        : "No single case sees every step; the path joins records across the compared cases."}
                    </div>
                  )}
                  <ol className="mp-hops">
                    {p.hops.map((h, j) => {
                      const e = edges.get(h.edge);
                      const recSource = e?.source ?? (h.reversed ? h.to : h.from);
                      const recTarget = e?.target ?? (h.reversed ? h.from : h.to);
                      return (
                        <li key={`${h.edge}-${j}`} className={selected === h.edge ? "mp-hop is-on" : "mp-hop"}>
                          <button type="button" className="cl-act" onClick={() => onSelect(h.edge)}>
                            {nodeText(nodes.get(h.from), h.from)} → {nodeText(nodes.get(h.to), h.to)}
                          </button>
                          <div className="cl-meta">
                            {e?.label || meaning(h.kind)} · {familyLabel(h.family)}
                            {h.reversed && <b> · walked backwards</b>}
                          </div>
                          <div className="an-note">
                            Recorded: {nodeText(nodes.get(recSource), recSource)} {meaning(h.kind)}{" "}
                            {nodeText(nodes.get(recTarget), recTarget).replace(/\.$/, "")}.
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                </li>
              ))}
            </ol>
            {path.result.truncated && (
              <p className="an-note">The search stopped at its limits; there may be other paths within these filters.</p>
            )}
          </>
        )}
      </div>
    </PanelSection>
  );
}
