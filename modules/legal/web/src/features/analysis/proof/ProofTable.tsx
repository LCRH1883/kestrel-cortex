import { ArrowRightOutlined } from "@caseorg/ui/icons";
import type { KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import { withMenu } from "../../claims/menuKit";
import type { ProofMenu } from "./proofMenus";
import { edgeText, linkReviewWords, MADE_BY_COURT, nodeFacts, nodeLine } from "./nodes";
import type { ProofEdge, ProofNode } from "./types";

interface Props {
  nodes: ProofNode[];
  edges: ProofEdge[];
  byId: Map<string, ProofNode>;
  selected: string | null;
  onSelect: (id: string) => void;
  menu?: ProofMenu;
}

function rowKeys(id: string, onSelect: (id: string) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(id),
    onKeyDown: (e: KeyboardEvent) => {
      if (e.target !== e.currentTarget) return; // a link inside the row keeps its own keys
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(id);
      }
    },
  };
}

/** The proof map as two keyboard-reachable tables (records and connections): the screen-reader equivalent. */
export function ProofTable({ nodes, edges, byId, selected, onSelect, menu }: Props) {
  const keys = (id: string) =>
    menu ? withMenu(rowKeys(id, onSelect), menu.bind(() => menu.menuFor(id))) : rowKeys(id, onSelect);
  return (
    <div className="mp-table pf-table">
      {menu?.menu}
      <table aria-label="Records on the proof map">
        <caption>Records · {nodes.length}</caption>
        <thead>
          <tr>
            <th scope="col">Kind</th>
            <th scope="col">Record</th>
            <th scope="col">Side and party</th>
            <th scope="col">Review</th>
            <th scope="col">Review prompts</th>
          </tr>
        </thead>
        <tbody>
          {nodes.map((n) => {
            const f = nodeFacts(n, edges);
            return (
              <tr key={n.id} aria-selected={selected === n.id} className={selected === n.id ? "mp-sel" : undefined}
                {...keys(n.id)}>
                <td>
                  {f.kind}
                  {f.id && <span className="id"> {f.id}</span>}
                </td>
                <td>
                  <div className="mp-cell-title">{n.label}</div>
                  {n.sublabel && <div className="cl-meta">{n.sublabel}</div>}
                  {n.kind === "ruling" && typeof n.detail?.scope === "string" && <div className="cl-meta">Scope: {n.detail.scope}</div>}
                  {n.kind === "ruling" && typeof n.detail?.context === "string" && <div className="cl-meta">{n.detail.context}</div>}
                  {(n.kind === "relief" || n.kind === "ruling") && n.href && (
                    <Link to={n.href} onClick={(e) => e.stopPropagation()}>Open record</Link>
                  )}
                </td>
                <td>{[...f.tags, f.proponent].filter(Boolean).join(" · ") || "—"}</td>
                <td>{n.kind === "ruling" ? MADE_BY_COURT : (f.review ?? "—")}</td>
                <td>
                  {n.flags.length === 0 ? (
                    "None"
                  ) : (
                    <ul className="pf-flaglist">
                      {n.flags.map((fl, i) => (
                        <li key={i}>{fl.text}</li>
                      ))}
                    </ul>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <table aria-label="Connections on the proof map">
        <caption>Connections · {edges.length}</caption>
        <thead>
          <tr>
            <th scope="col">From</th>
            <th scope="col">Connection</th>
            <th scope="col">Premise group</th>
            <th scope="col">To</th>
            <th scope="col">Review</th>
          </tr>
        </thead>
        <tbody>
          {edges.map((e) => (
            <tr key={e.id} aria-selected={selected === e.id} className={selected === e.id ? "mp-sel" : undefined}
              {...keys(e.id)}>
              <td>{nodeLine(byId.get(e.source), e.source)}</td>
              <td>
                <div className="mp-cell-title">{edgeText(e)}</div>
                <div className="cl-meta">
                  {e.label && e.label !== edgeText(e) ? e.label + " " : null}
                  <ArrowRightOutlined aria-hidden />
                </div>
              </td>
              <td>{e.group ? `${e.group.label} · ${e.group.kind_label}` : "—"}</td>
              <td>{nodeLine(byId.get(e.target), e.target)}</td>
              <td>{e.kind === "RULING_ON" || e.kind === "RELIEF_BASIS" ? linkReviewWords(e.review_status) : e.review_status ? e.review_status[0].toUpperCase() + e.review_status.slice(1) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
