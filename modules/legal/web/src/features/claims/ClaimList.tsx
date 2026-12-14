import { Input, Segmented, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ClaimRow, Proceeding } from "@caseorg/api-client/api";
import { ListRow } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useClaimRowMenu } from "./claimMenus";
import { StanceDot } from "./ui";

type Filter = "all" | "disputed" | "agreed" | "needs_evidence";

interface Props {
  proceeding?: Proceeding;
  claims?: ClaimRow[];
  loading: boolean;
  selected?: string;
  onSelect: (localId: string) => void;
}

/** Left panel: a compact filter toolbar over dense allegation rows (↑/↓ moves the selection). */
export function ClaimList({ proceeding, claims, loading, selected, onSelect }: Props) {
  const [text, setText] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const navRef = useRef<HTMLElement>(null);
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useClaimRowMenu(proceeding?.code ?? "", onSelect);

  const visible = useMemo(() => {
    const q = text.trim().toLowerCase();
    return (claims ?? []).filter((c) => {
      if (q && !`${c.local_id} ${c.title} ${c.pleaded_at ?? ""}`.toLowerCase().includes(q)) return false;
      if (filter === "agreed") return c.status === "agreed";
      if (filter === "disputed") return c.status === "open";
      if (filter === "needs_evidence") return c.evidence.supports + c.evidence.contradicts === 0;
      return true;
    });
  }, [claims, text, filter]);

  // Keep the selected claim in view after navigation or returning from a source, and keep
  // keyboard focus on it when the user is moving through the list.
  useEffect(() => {
    const el = navRef.current?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!el) return;
    el.scrollIntoView({ block: "nearest" });
    if (navRef.current?.contains(document.activeElement) && document.activeElement !== el) el.focus();
  }, [selected, claims]);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const i = visible.findIndex((c) => c.local_id === selected);
    const next = visible[e.key === "ArrowDown" ? i + 1 : i - 1];
    if (next) {
      e.preventDefault();
      onSelect(next.local_id);
    }
  }

  const filtered = visible.length !== (claims?.length ?? 0);

  return (
    <div className="cl-list">
      <div className="cl-filter" role="search" aria-label={`Filter ${proceeding?.code ?? ""} allegations`}>
        <Input.Search
          size="small"
          aria-label="Filter allegations"
          placeholder="Filter by ID, title or paragraph"
          allowClear
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="cl-filter-row">
          <Segmented<Filter>
            aria-label="Show"
            size="small"
            value={filter}
            onChange={setFilter}
            options={[
              { label: "All", value: "all" },
              { label: "Open", value: "disputed" },
              { label: "Admitted", value: "agreed" },
              { label: "No evidence", value: "needs_evidence" },
            ]}
          />
          {filtered && (
            <span className="muted num" style={{ fontSize: 12, marginLeft: "auto" }} aria-live="polite">
              {visible.length} of {claims?.length ?? 0}
            </span>
          )}
        </div>
      </div>

      <nav ref={navRef} aria-label="Allegations" className="cl-rows" onKeyDown={onKeyDown}>
        {loading && <Skeleton active style={{ padding: 12 }} />}
        {!loading && visible.length === 0 && <div className="cl-empty">No matching allegations.</div>}
        {visible.map((c) => {
          const isSelected = c.local_id === selected;
          const responses = c.positions.filter((p) => p.stance !== "alleges");
          const { supports, contradicts } = c.evidence;
          return (
            <ListRow
              key={c.id}
              selected={isSelected}
              onClick={() => onSelect(c.local_id)}
              {...bind(() => rowMenu(c))}
              title={
                <span title={`${c.local_id} · ${c.title}`}>
                  <span className="id cl-id">{c.local_id}</span>
                  {c.title}
                </span>
              }
              trailing={
                <>
                  {responses.map((p) => (
                    <StanceDot key={p.party_id} stance={p.stance} party={p.party} short />
                  ))}
                  <span className="cl-counts num" title={`${supports} for · ${contradicts} against`}>
                    <span className="sr-only">
                      , {supports} for, {contradicts} against
                    </span>
                    {supports + contradicts > 0 ? (
                      <span aria-hidden style={{ display: "contents" }}>
                        <span className="dot d-supports" />
                        {supports}
                        <span className="dot d-contradicts" style={{ marginLeft: 3 }} />
                        {contradicts}
                      </span>
                    ) : (
                      <span className="muted" aria-hidden>
                        –
                      </span>
                    )}
                  </span>
                </>
              }
            />
          );
        })}
      </nav>
      {menu}
      <div className="cl-foot">
        <span className="kbd">↑</span> <span className="kbd">↓</span> moves between allegations
      </div>
    </div>
  );
}
