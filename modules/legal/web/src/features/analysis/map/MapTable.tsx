import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { analysisMapUrl } from "@caseorg/ui/links/urls";
import type { KeyboardEvent } from "react";
import { withMenu } from "../../claims/menuKit";
import type { GraphEdge, GraphNode } from "../api";
import type { MapMenu } from "./mapMenus";
import { groupedRecords } from "./displayFilters";
import { KIND_LABEL, meaning, nodeText } from "./model";
import { ReviewState } from "./ReviewState";

interface Props {
  group?: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  byId: Map<string, GraphNode>;
  selected?: string;
  path: Set<string>;
  onSelect: (id: string) => void;
  /** The map's context menu, on every row. */
  menu?: MapMenu;
}

function rowKeys(id: string, onSelect: (id: string) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(id),
    onKeyDown: (e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(id);
      }
    },
  };
}

/** Exactly the records and connections drawn on the map, as two keyboard-reachable tables. */
export function MapTable({ group, nodes, edges, byId, selected, path, onSelect, menu }: Props) {
  const onPath = path.size > 0;
  const row = (id: string) => (menu ? withMenu(rowKeys(id, onSelect), menu.bind(() => menu.menuFor(id))) : rowKeys(id, onSelect));
  const groups = groupedRecords(nodes, edges, group);
  return (
    <div className="mp-table">
      <table className="mp-records" aria-label="Records on the map">
        <caption>Records · {nodes.length}</caption>
        <thead>
          <tr>
            <th scope="col">Kind</th>
            <th scope="col">Record</th>
            <th scope="col">Cases</th>
            <th scope="col">Review and dispute</th>
            {onPath && <th scope="col">Path</th>}
          </tr>
        </thead>
        {groups.map(([label, records]) => (
        <tbody key={label}>
          {label && <tr><th scope="rowgroup" colSpan={onPath ? 5 : 4}>{label}</th></tr>}
          {records.map((n) => (
            <tr key={n.id} aria-selected={selected === n.id} className={selected === n.id ? "mp-sel" : undefined}
              {...row(n.id)}>
              <td>
                {KIND_LABEL[n.kind] ?? n.kind}
                {n.root && <span className="cl-meta"> · starting point</span>}
              </td>
              <td>
                <div className="mp-cell-title">{n.label}</div>
                {n.sublabel && <div className="cl-meta">{dateText(n.sublabel)}</div>}
              </td>
              <td className="mono">
                {n.cases.map((c, i) => (
                <span key={c}>
                  {i > 0 && " "}
                  <RefLink to={analysisMapUrl(c)}>{c}</RefLink>
                </span>
              ))}
              </td>
              <td>
                <ReviewState review={n.review_status} dispute={n.dispute_state} />
              </td>
              {onPath && <td>{path.has(n.id) ? "On path" : ""}</td>}
            </tr>
          ))}
        </tbody>
        ))}
      </table>
      <table aria-label="Connections on the map">
        <caption>Connections · {edges.length}</caption>
        <thead>
          <tr>
            <th scope="col">From</th>
            <th scope="col">Connection</th>
            <th scope="col">To</th>
            <th scope="col">Cases</th>
            <th scope="col">Review and dispute</th>
            <th scope="col">Sources</th>
            {onPath && <th scope="col">Path</th>}
          </tr>
        </thead>
        <tbody>
          {edges.map((e) => (
            <tr key={e.id} aria-selected={selected === e.id} className={selected === e.id ? "mp-sel" : undefined}
              {...row(e.id)}>
              <td>{nodeText(byId.get(e.source), e.source)}</td>
              <td>
                <div className="mp-cell-title">{e.label || meaning(e.kind)}</div>
                <div className="cl-meta">{meaning(e.kind)} →</div>
              </td>
              <td>{nodeText(byId.get(e.target), e.target)}</td>
              <td className="mono">
                {e.cases.map((c, i) => (
                <span key={c}>
                  {i > 0 && " "}
                  <RefLink to={analysisMapUrl(c)}>{c}</RefLink>
                </span>
              ))}
              </td>
              <td>
                <ReviewState review={e.review_status} dispute={e.dispute_state} recorded />
              </td>
              <td className="num">{e.sources?.length ?? 0}</td>
              {onPath && <td>{path.has(e.id) ? "On path" : ""}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
