import { useNavigate, useParams } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl, binderLocationUrl, claimUrl } from "@caseorg/ui/links/urls";
import { Table, Tooltip } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMemo } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { paperLabel, type PaperPlace, type UseWithPaper } from "../../claims/legalApi";
import { Dot, StanceDot } from "../../claims/ui";
import { claimSidesText, type ElementRow, type EvidenceGroups, type Gap, type LinkRow, type MatrixClaim, type SourceCounts } from "../api";
import { useMenuKit, withMenu } from "../../claims/menuKit";
import type { Mode } from "./Inspector";
import { claimRowItems, elementItems, propositionItems, usePropositionActions } from "./matrixMenus";
import "./matrix.css";

export type Selection = { kind: "claim" } | { kind: "element"; id: number } | { kind: "proposition"; localId: string };

type Row =
  | { key: string; kind: "claim"; claim: MatrixClaim }
  | { key: string; kind: "element"; element: ElementRow; children?: Row[] }
  | { key: string; kind: "group"; label: string; children?: Row[] }
  | { key: string; kind: "prop"; link: LinkRow };

interface Props {
  claim: MatrixClaim;
  hasBinders: boolean;
  selected: Selection;
  onSelect: (s: Selection) => void;
  /** Party whose propositions are emphasised; others are dimmed, never hidden. */
  emphasis?: number;
  /** A row menu asked for one of the inspector's forms on that row. */
  onAsk?: (s: Selection, mode: Mode) => void;
}

function elementTree(elements: ElementRow[], parent: number | null, propRows: (e: ElementRow) => Row[]): Row[] {
  return elements
    .filter((e) => e.parent_id === parent)
    .map((e) => {
      const children = [...elementTree(elements, e.id, propRows), ...propRows(e)];
      return { key: `e${e.id}`, kind: "element" as const, element: e, children: children.length ? children : undefined };
    });
}

function rowsFor(claim: MatrixClaim): Row[] {
  const propRows = (links: LinkRow[], prefix: string): Row[] =>
    links.map((l) => ({ key: `${prefix}l${l.link_id}`, kind: "prop" as const, link: l }));
  const rows: Row[] = [{ key: "claim", kind: "claim", claim }];
  rows.push(...elementTree(claim.elements, null, (e) => propRows(e.propositions, `e${e.id}`)));
  if (claim.propositions.length) {
    rows.push({ key: "loose", kind: "group", label: "Linked to the allegation as a whole", children: propRows(claim.propositions, "c") });
  }
  return rows;
}

/** Passages in one column of a row: direction dot, label and locator; click opens the exact passage. */
function UseList({ uses, empty }: { uses: UseWithPaper[]; empty?: string }) {
  const src = useSourceParams();
  if (!uses.length) return empty ? <span className="an-none">{empty}</span> : null;
  return (
    <ul className="an-uses">
      {uses.map((u) => {
        const open = src.label === u.label && src.anchor === u.anchor_id;
        return (
          <li key={u.id}>
            <Tooltip
              title={
                <span>
                  “{u.quote.slice(0, 240)}
                  {u.quote.length > 240 ? "…" : ""}”{u.explanation && <><br />{u.explanation}</>}
                </span>
              }
            >
              <button
                type="button"
                className={`cl-act an-use${open ? " is-on" : ""}`}
                aria-pressed={open}
                onClick={(e) => {
                  e.stopPropagation();
                  src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id });
                }}
              >
                <Dot kind={u.direction} label={u.direction_label} />
                <span className="mono">
                  {u.label} {u.locator_label ?? (u.page_start ? `p. ${u.page_start}` : "")}
                </span>
                {u.review_status === "draft" && <span className="cl-meta">draft</span>}
              </button>
            </Tooltip>
          </li>
        );
      })}
    </ul>
  );
}

function Counts({ counts, dir }: { counts: SourceCounts; dir: "supports" | "contradicts" | "context" }) {
  // `origins`: identical bytes and reviewed origin groups count once. Optional until every server sends it.
  const c = counts[dir] as { uses: number; distinct_sources: number; origins?: number };
  if (!c.uses) return null;
  return (
    <div
      className="an-count"
      title="Uses counted separately from distinct originals and origins: a copy is not new corroboration. Origins count identical bytes and reviewed origin groups once."
    >
      <span className="num">{c.uses}</span> use{c.uses === 1 ? "" : "s"} · <span className="num">{c.distinct_sources}</span>{" "}
      original{c.distinct_sources === 1 ? "" : "s"}
      {typeof c.origins === "number" && (
        <>
          {" "}
          · <span className="num">{c.origins}</span> origin{c.origins === 1 ? "" : "s"}
        </>
      )}
    </div>
  );
}

function Gaps({ gaps }: { gaps: Gap[] }) {
  if (!gaps.length) return <span className="an-none">None recorded</span>;
  return (
    <ul className="an-gaps">
      {gaps.map((g) => (
        <li key={g.code}>
          <Dot kind="warn" />
          <span>{g.message}</span>
        </li>
      ))}
    </ul>
  );
}

function Paper({ groups, hasBinders }: { groups: EvidenceGroups; hasBinders: boolean }) {
  const { code = "" } = useParams();
  const places = new Map<string, PaperPlace & { source: string }>();
  for (const u of [...groups.supports, ...groups.contradicts, ...groups.context]) {
    for (const p of u.paper ?? []) places.set(`${u.label}|${paperLabel(p)}`, { ...p, source: `${u.label} p. ${p.source_page ?? "?"}` });
  }
  const total = groups.supports.length + groups.contradicts.length + groups.context.length;
  if (!places.size) {
    if (!total) return null;
    return <span className="an-none">{hasBinders ? "No binder placement" : "No binders in this proceeding"}</span>;
  }
  return (
    <ul className="an-paper">
      {[...places.values()].map((p) => (
        <li key={`${p.source}${paperLabel(p)}`} className="mono" title={`${paperLabel(p)} · ${p.binder}${p.frozen ? " (frozen)" : " (draft edition)"}`}>
          {p.source} →{" "}
          <RefLink to={binderLocationUrl(code, p)} title={`Open ${paperLabel(p)} on the binder desk`}>
            {compactPaper(p)}
          </RefLink>
          {!p.frozen && <span className="muted"> draft</span>}
        </li>
      ))}
    </ul>
  );
}

/** "Ed 1 · V2 · T7 · L143": fits a matrix cell; the full label is in the tooltip. */
const compactPaper = (p: PaperPlace) => `Ed ${p.edition} · V${p.volume} · T${p.tab} · L${p.leaf}`;

const short = (p: ProceedingParty | null | undefined) => (p ? p.short_name || p.name : "");

export function IssueMatrix({ claim, hasBinders, selected, onSelect, emphasis, onAsk }: Props) {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const kit = useMenuKit();
  const acts = usePropositionActions(code, onSelect);
  const { bind, menu } = useContextMenuAt();
  const selectionOf = (r: Row): Selection | null =>
    r.kind === "claim"
      ? { kind: "claim" }
      : r.kind === "element"
        ? { kind: "element", id: r.element.id }
        : r.kind === "prop"
          ? { kind: "proposition", localId: r.link.proposition.local_id }
          : null;
  const itemsFor = (r: Row) => {
    const sel = selectionOf(r);
    if (!sel) return [];
    const open = () => onSelect(sel);
    const ask = (mode: Mode) => {
      onSelect(sel);
      onAsk?.(sel, mode);
    };
    if (r.kind === "prop") return propositionItems(kit, code, claim, r.link, { ...acts, open, ask });
    if (r.kind === "element") return elementItems(r.element, { open, ask });
    return claimRowItems(kit, code, claim, {
      open,
      ask,
      worksheet: () => navigate(`/c/${code}/claims/${encodeURIComponent(claim.local_id)}`),
    });
  };
  const data = useMemo(() => rowsFor(claim), [claim]);
  const expanded = useMemo(() => {
    const keys: string[] = [];
    const walk = (rows: Row[]) =>
      rows.forEach((r) => {
        if ("children" in r && r.children) {
          keys.push(r.key);
          walk(r.children);
        }
      });
    walk(data);
    return keys;
  }, [data]);

  const isSelected = (r: Row) =>
    (r.kind === "claim" && selected.kind === "claim") ||
    (r.kind === "element" && selected.kind === "element" && selected.id === r.element.id) ||
    (r.kind === "prop" && selected.kind === "proposition" && selected.localId === r.link.proposition.local_id);

  const columns: ColumnsType<Row> = [
    {
      title: "Issue / element / proposition",
      key: "issue",
      width: 320,
      fixed: "left",
      render: (_, r) => {
        if (r.kind === "claim")
          return (
            <div className="an-issue">
              <b>
                Linked directly to <RefLink to={claimUrl(code, claim.local_id)}>{claim.local_id}</RefLink>
              </b>
              {claimSidesText(claim, short) && <span className="cl-meta">{claimSidesText(claim, short)}</span>}
            </div>
          );
        if (r.kind === "group") return <span className="an-group">{r.label}</span>;
        if (r.kind === "element") {
          const e = r.element;
          return (
            <div className="an-issue">
              <span>
                <span className="an-kind">Element</span> {e.label}
              </span>
              <span className="cl-meta">
                {e.review_status === "reviewed" ? "Reviewed" : "Not yet reviewed"}
                {e.jurisdiction && ` · ${e.jurisdiction}`}
                {e.burden_party && ` · burden: ${short(e.burden_party)}`}
              </span>
            </div>
          );
        }
        const p = r.link.proposition;
        return (
          <div className="an-issue">
            <span>
              <span className="mono an-id">{p.local_id}</span> {p.text}
            </span>
            <span className="cl-meta">
              {r.link.role_label}
              {p.advanced_by ? ` · asserted by ${short(p.advanced_by)}` : " · neutral"}
              {` · ${p.dispute_label}`}
              {p.review_status !== "reviewed" && ` · ${p.review_status === "rejected" ? "rejected" : "not reviewed"}`}
            </span>
          </div>
        );
      },
    },
    {
      title: "Pleading / positions",
      key: "positions",
      width: 200,
      render: (_, r) => {
        if (r.kind === "claim")
          return (
            <div className="an-stack">
              {claim.positions.map((pos) => (
                <StanceDot key={pos.id} stance={pos.stance} party={short(pos.party)} />
              ))}
            </div>
          );
        if (r.kind !== "prop") return null;
        const p = r.link.proposition;
        return (
          <div className="an-stack">
            {p.paragraph && (
              <span className="cl-meta">
                {p.paragraph.version_title} <span className="mono">¶ {p.paragraph.label}</span>
              </span>
            )}
            {p.positions.length === 0 && <span className="an-none">No position recorded</span>}
            {p.positions.map((pos) => (
              <span key={pos.id}>
                <StanceDot stance={pos.stance} party={short(pos.party)} />
                {pos.paragraph && <span className="cl-meta mono"> ¶ {pos.paragraph.label}</span>}
              </span>
            ))}
          </div>
        );
      },
    },
    {
      title: "Supporting",
      key: "supports",
      width: 190,
      render: (_, r) => {
        const g = r.kind === "claim" ? claim.evidence : r.kind === "prop" ? r.link.proposition.evidence : null;
        const c = r.kind === "claim" ? claim.counts : r.kind === "prop" ? r.link.proposition.counts : null;
        if (!g || !c) return null;
        return (
          <>
            <UseList uses={g.supports} empty="None recorded" />
            <Counts counts={c} dir="supports" />
          </>
        );
      },
    },
    {
      title: "Contrary / qualifying",
      key: "contrary",
      width: 190,
      render: (_, r) => {
        const g = r.kind === "claim" ? claim.evidence : r.kind === "prop" ? r.link.proposition.evidence : null;
        if (!g) return null;
        return (
          <>
            <UseList uses={g.contradicts} empty={g.context.length ? undefined : "None recorded"} />
            <UseList uses={g.context} />
          </>
        );
      },
    },
    {
      title: "Authority",
      key: "law",
      width: 150,
      render: (_, r) => {
        const uses = r.kind === "claim" ? claim.authorities : r.kind === "element" ? r.element.authorities : [];
        if (r.kind !== "claim" && r.kind !== "element") return null;
        if (!uses.length) return <span className="an-none">None cited</span>;
        return (
          <ul className="an-uses">
            {uses.map((u) => (
              <li key={u.id} title={u.pinpoint.proposition}>
                <Dot kind={u.role} label={u.role_label} />{" "}
                <RefLink to={authorityUrl(code, u.authority.id)}>
                  <i>{u.authority.style_of_cause}</i> <span className="mono">{u.pinpoint.label}</span>
                </RefLink>
              </li>
            ))}
          </ul>
        );
      },
    },
    {
      title: "Missing / unresolved",
      key: "gaps",
      width: 220,
      render: (_, r) => {
        if (r.kind === "claim") return <Gaps gaps={claim.gaps} />;
        if (r.kind === "element") return <Gaps gaps={r.element.gaps} />;
        if (r.kind === "prop") return <Gaps gaps={r.link.proposition.gaps} />;
        return null;
      },
    },
    {
      title: "Binder",
      key: "paper",
      width: 240,
      render: (_, r) => {
        const g = r.kind === "claim" ? claim.evidence : r.kind === "prop" ? r.link.proposition.evidence : null;
        return g ? <Paper groups={g} hasBinders={hasBinders} /> : null;
      },
    },
  ];

  return (
    <>
      {menu}
      <Table<Row>
        className="an-matrix"
        size="small"
        bordered
        sticky
        pagination={false}
        rowKey="key"
        columns={columns}
        dataSource={data}
        scroll={{ x: 1480 }}
        expandable={{ defaultExpandedRowKeys: expanded, indentSize: 14 }}
        rowClassName={(r) =>
          [
            isSelected(r) ? "an-selected" : "",
            r.kind === "prop" && emphasis !== undefined && r.link.proposition.advanced_by?.id !== emphasis ? "an-dim" : "",
            r.kind === "group" ? "an-group-row" : "",
          ].join(" ")
        }
        onRow={(r) =>
          withMenu(
            {
              onClick: () => {
                const sel = selectionOf(r);
                if (sel) onSelect(sel);
              },
              onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
                if (e.key === "Enter" && e.target === e.currentTarget) e.currentTarget.click();
              },
              tabIndex: r.kind === "group" ? undefined : 0,
              "aria-selected": isSelected(r),
            },
            bind(() => itemsFor(r)),
          )
        }
      />
    </>
  );
}
