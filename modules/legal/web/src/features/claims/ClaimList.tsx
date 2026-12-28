import "./claimList.css";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import "./claimList.css";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { Button, Input, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDownOutlined, ArrowUpOutlined, HolderOutlined, SaveOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { ApiError } from "@caseorg/api-client/api";
import type { ClaimRow, Proceeding } from "@caseorg/api-client/api";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { ListRow } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useClaimRowMenu } from "./claimMenus";
import { claimSelection } from "./claimSelection";
import { moveStep, moveTo } from "./claimOrder";
import { answers, rowDetail, rowLine } from "./claimWords";
import { SaveAsTemplateModal } from "./SaveAsTemplateModal";
import { setClaimOrder } from "./templatesApi";
import { STANCE_TEXT, StanceChip } from "./ui";

type Filter = "all" | "disputed" | "agreed" | "struck" | "needs_evidence";

interface Props {
  proceeding?: Proceeding;
  claims?: ClaimRow[];
  loading: boolean;
  selected?: string;
  onSelect: (localId: string) => void;
  /** One line per claim, where the list only picks what the screen shows. Its counts are on hover. */
  compact?: boolean;
}

/** Left panel: search and "Show" over the claims; each row says its whole title and its state in words. ↑/↓ moves. */
export function ClaimList({ proceeding, claims, loading, selected, onSelect, compact }: Props) {
  const [text, setText] = useListSetting("ClaimList:text", "");
  const [filter, setFilter] = useListSetting<Filter>("ClaimList:filter", "all");
  const navRef = useRef<HTMLElement>(null);
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useClaimRowMenu(proceeding?.code ?? "", onSelect);
  const code = proceeding?.code ?? "";
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [saving, setSaving] = useState<ClaimRow | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const ids = useMemo(() => (claims ?? []).map((c) => c.local_id), [claims]);

  /** Claim order sets report order. The list shows the new order at once and is refreshed from the server. */
  async function reorder(next: string[]) {
    if (next === ids || !code) return;
    const key = ["claims", code];
    const byId = new Map((claims ?? []).map((c) => [c.local_id, c]));
    qc.setQueryData(key, next.map((id) => byId.get(id)).filter(Boolean));
    try {
      await setClaimOrder(code, next);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't change the order.");
    }
    await qc.invalidateQueries({ queryKey: key });
  }

  const menuFor = (c: ClaimRow) => {
    const i = ids.indexOf(c.local_id);
    return [
      ...rowMenu(c),
      { type: "divider" as const },
      { key: "up", label: "Move up", icon: <ArrowUpOutlined />, disabled: i <= 0, onSelect: () => reorder(moveStep(ids, c.local_id, -1)) },
      {
        key: "down", label: "Move down", icon: <ArrowDownOutlined />, disabled: i < 0 || i >= ids.length - 1,
        onSelect: () => reorder(moveStep(ids, c.local_id, 1)),
      },
      { key: "save-template", label: "Save as template…", icon: <SaveOutlined />, onSelect: () => setSaving(c) },
    ];
  };

  const matching = useMemo(() => {
    const q = text.trim().toLowerCase();
    return (claims ?? []).filter((c) => {
      if (q && !`${c.local_id} ${c.title} ${c.pleaded_at ?? ""}`.toLowerCase().includes(q)) return false;
      if (filter === "agreed") return c.status === "agreed";
      if (filter === "disputed") return c.status === "open";
      if (filter === "struck") return c.status === "struck";
      if (filter === "needs_evidence") return c.evidence.supports + c.evidence.contradicts === 0;
      return true;
    });
  }, [claims, text, filter]);

  const tools = useListTools(matching, {
    Number: c => c.local_id, Title: c => c.title, Status: c => c.status, "Pleaded at": c => c.pleaded_at,
    Supports: c => c.evidence.supports, Contradicts: c => c.evidence.contradicts, Events: c => c.event_count ?? 0,
  }, "allegations");
  const { pinned, visible, selectedIndex } = claimSelection(claims, tools.rows, selected);

  // Keep the selected claim in view after navigation or returning from a source, and keep
  // keyboard focus on it when the user is moving through the list.
  useEffect(() => {
    const el = navRef.current?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!el) return;
    el.scrollIntoView({ block: "nearest" });
    if (navRef.current?.contains(document.activeElement) && document.activeElement !== el) el.focus();
  }, [selected, claims, selectedIndex, pinned, loading]);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const i = selectedIndex;
    const next = visible[e.key === "ArrowDown" ? i + 1 : i - 1];
    if (next) {
      e.preventDefault();
      onSelect(next.local_id);
    }
  }

  const filtered = tools.rows.length !== (claims?.length ?? 0);

  return (
    <div className="cl-list">
      <div className="cl-filter" role="search" aria-label={`Filter ${proceeding?.code ?? ""} allegations`}>
        <Input
          className="cl-search"
          prefix={<SearchOutlined aria-hidden />}
          aria-label="Filter allegations"
          placeholder="ID, title or paragraph"
          allowClear
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="cl-filter-row">
          <PickMenu<Filter>
            label="Show"
            outlined
            value={filter}
            onChange={setFilter}
            options={[
              { label: "All", value: "all" },
              { label: "Open", value: "disputed" },
              { label: "Admitted", value: "agreed" },
              { label: "Struck out", value: "struck" },
              { label: "No evidence", value: "needs_evidence" },
            ]}
          />
          <span className="cl-filter-end">
            {filtered && <span className="num" aria-live="polite">{tools.rows.length} of {claims?.length ?? 0}</span>}
            {tools.controls}
          </span>
        </div>
        {pinned && <div role="status" className="cl-pinned">
          {pinned.local_id} is shown outside the current filters.
          <Button type="link" size="small" onClick={() => {
            setText("");
            setFilter("all");
            tools.clearFilters();
          }}>Clear filters</Button>
        </div>}
      </div>
      <nav ref={navRef} aria-label="Claims" className="cl-rows" onKeyDown={onKeyDown}>
        {loading && <Skeleton active className="cl-wait" />}
        {!loading && visible.length === 0 && <div className="cl-empty">No matching allegations.</div>}
        {visible.map((c) => {
          const isSelected = c.local_id === selected;
          return (
            <ListRow
              key={c.id}
              selected={isSelected}
              className={`cl-item${compact ? " is-compact" : ""}${dragging === c.local_id ? " cl-dragging" : ""}`}
              onClick={() => onSelect(c.local_id)}
              {...bind(() => menuFor(c))}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", c.local_id);
                setDragging(c.local_id);
              }}
              onDragEnd={() => setDragging(null)}
              onDragOver={(e) => dragging && e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                if (dragging) reorder(moveTo(ids, dragging, c.local_id));
                setDragging(null);
              }}
              title={
                <span className="cl-item-title" title={compact ? `${c.title} · ${rowDetail(c)}` : undefined}>
                  <span className="id cl-id">{c.local_id}</span>
                  <span className="cl-item-name">
                    {c.status === "struck" ? <><del>{c.title}</del> <span className="muted">Struck out</span></> : c.title}
                  </span>
                  {compact && <span className="sr-only">, {rowDetail(c)}</span>}
                </span>
              }
              secondary={compact ? undefined :
                <span className="cl-item-line">
                  <HolderOutlined className="cl-grip" aria-hidden />
                  <span className="cl-item-count" title={rowDetail(c)}>
                    <span aria-hidden>{rowLine(c)}</span>
                    <span className="sr-only">, {rowDetail(c)}</span>
                  </span>
                  {answers(c).map(({ stance, who }) => (
                    <StanceChip key={stance} stance={stance}
                      title={who.length ? `${who.join(", ")}: ${STANCE_TEXT[stance].label}` : STANCE_TEXT[stance].label} />
                  ))}
                </span>
              }
            />
          );
        })}
      </nav>
      {menu}
      <SaveAsTemplateModal code={code} claim={saving} onClose={() => setSaving(null)} />
    </div>
  );
}
