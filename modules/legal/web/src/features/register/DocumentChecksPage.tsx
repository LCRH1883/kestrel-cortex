import { WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMenuKit } from "../claims/menuKit";
import { listReviewQueue, resolveReviewQueueItem } from "./api";
import { rowKeys, useListSearch, useWidth } from "./courtList";
import { reviewItemMenu } from "./registerMenus";
import { RelinkModal } from "./RelinkModal";
import { CHECK_KINDS, CHECK_STATUS, ReviewItemPanel } from "./ReviewItemPanel";
import type { RelinkChoice, ReviewQueueCategory, ReviewQueueItem, ReviewQueueStatus } from "./types";
import "./register.css";

type StatusFilter = ReviewQueueStatus | "all";

const TABS: { key: StatusFilter; label: string }[] = [
  { key: "open", label: "Open" },
  { key: "confirmed", label: "Confirmed" },
  { key: "relinked", label: "Relinked" },
  { key: "retained_historical", label: "Historical" },
  { key: "deferred", label: "Deferred" },
  { key: "all", label: "All" },
];
const LIST = "review queue";

/**
 * Court case → Document checks: the follow-ups court documents raise (an amended pleading that moves paragraphs an
 * allegation, response, draft or binder relied on; undated documents; oral amendments), waiting for a decision.
 * The sidebar shows a count while checks are open.
 */
export function DocumentChecksPage() {
  const { code = "" } = useParams();
  return <DocumentChecks key={code} code={code} />;
}

function DocumentChecks({ code }: { code: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [status, setStatus] = useListSetting<StatusFilter>("ReviewQueuePanel:statusFilter", "open");
  const [category, setCategory] = useListSetting<ReviewQueueCategory | null>("ReviewQueuePanel:categoryFilter", null);
  const [search, setSearch] = useListSearch(LIST);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [reveal, setReveal] = useState(0);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<{ id: number; text: string } | null>(null);
  const [relinking, setRelinking] = useState<ReviewQueueItem | null>(null);
  const [watch, width] = useWidth();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  // Filtered on the server, so the counts of each kind match the chosen status.
  const queue = useQuery({
    queryKey: ["review-queue", code, status, category],
    queryFn: () => listReviewQueue(code, { status, category }),
    enabled: !!code,
  });
  const counts = queue.data?.counts;
  const matching = useMemo(
    () => (queue.data?.items ?? []).filter((item) => status === "all" || item.status === status), [queue.data, status]);
  const tools = useListTools(matching, {
    "What to check": (r) => r.title, Raised: (r) => r.created_at, Document: (r) => r.family_label,
    Kind: (r) => CHECK_KINDS[r.category] ?? r.category,
    Status: (r) => CHECK_STATUS[r.status]?.label, Detail: (r) => r.detail,
  }, LIST);
  const items = tools.rows;
  const selected = items.find((i) => i.id === selectedId) ?? items[0] ?? null;
  const countOf = (key: StatusFilter) => counts && (key === "all"
    ? counts.open + counts.confirmed + counts.relinked + counts.retained_historical + counts.deferred
    : counts[key]);

  const select = (id: number) => {
    setSelectedId(id);
    setReveal((n) => n + 1);
  };
  const openRelink = (item: ReviewQueueItem) => {
    setError(null);
    setRelinking(item);
  };
  async function resolve(item: ReviewQueueItem, next: ReviewQueueStatus, relink?: RelinkChoice) {
    setError(null);
    setBusyId(item.id);
    try {
      const note = notes[item.id] ?? item.resolution_note ?? "";
      const saved = await resolveReviewQueueItem(code, item.id, { status: next, resolution_note: note.trim() || undefined, relink });
      if (relink) {
        setRelinking(null);
        kit.message.success(saved.status === "open" ? "Relinked. This check stays open for what is left." : "Relinked.");
      }
      void queryClient.invalidateQueries({ queryKey: ["review-queue", code] });
      void queryClient.invalidateQueries({ queryKey: ["register", code] });
    } catch (e) {
      setSelectedId(item.id); // the panel shows what went wrong
      setError({ id: item.id, text: (e as Error).message });
    } finally {
      setBusyId(null);
    }
  }
  function clearFilters() {
    setStatus("all");
    setCategory(null);
    tools.clearFilters();
  }

  const columns: ColumnsType<ReviewQueueItem> = [
    {
      title: tools.heading("What to check"), key: "title",
      render: (_, r) => (
        <div className="check-cell">
          {r.status === "open" ? <WarningOutlined className="cell2-warn" aria-hidden /> : <span />}
          <div className="cell2">
            <span className="cell2-main">{r.title}</span>
            <div className="cell2-sub">
              {status === "all" && <StatusChip tone={CHECK_STATUS[r.status]?.tone}>{CHECK_STATUS[r.status]?.label ?? r.status}</StatusChip>}
              {r.family_id && <span><RefLink to={documentsUrl(code, r.family_id)}>{r.family_label || `Document #${r.family_id}`}</RefLink></span>}
              {r.status !== "open" && r.resolution_note && <span>Note: {r.resolution_note}</span>}
            </div>
          </div>
        </div>
      ),
    },
    ...(!width || width >= 480 ? [{
      title: tools.heading("Kind"), key: "kind", width: 150,
      render: (_: unknown, r: ReviewQueueItem) => <span className="chip chip--tag">{CHECK_KINDS[r.category] ?? r.category}</span>,
    }] : []),
    { title: tools.heading("Raised"), key: "raised", width: 126, render: (_, r) => <span className="num">{formatDate(r.created_at)}</span> },
  ];

  return (
    <>
      <Workspace
        id="document-checks"
        right={{
          title: "Check",
          label: "Check details",
          content: selected ? (
            <ReviewItemPanel key={selected.id} code={code} item={selected} busy={busyId === selected.id}
              error={!relinking && error?.id === selected.id ? error.text : null}
              note={notes[selected.id] ?? selected.resolution_note ?? ""}
              onNote={(note) => setNotes((prev) => ({ ...prev, [selected.id]: note }))}
              onResolve={(next) => void resolve(selected, next)} onRelink={() => openRelink(selected)} />
          ) : <p className="court-note">Choose a check to see what changed and decide.</p>,
        }}
        reveal={{ right: reveal }}
        limits={{ right: { def: 400, min: 300, max: 640 } }}
      >
        <PageHeader title="Document checks" sub="Things a court document may have changed" />
        <PageTabs>
          <ViewTabs label="Document checks by status" controls="document-checks" active={status}
            onSelect={(key) => setStatus(key as StatusFilter)} tabs={TABS.map((t) => ({ ...t, count: countOf(t.key) }))} />
        </PageTabs>
        <div className="court-page">
          <FilterBar label="Document check filters"
            search={{ value: search, onChange: setSearch, label: "Search document checks", placeholder: "Check or document" }}
            fields={[{
              key: "kind", label: "Kind", section: "Kind", multiple: false,
              options: Object.entries(CHECK_KINDS).map(([value, label]) => ({ value, label, count: counts?.by_category?.[value] ?? 0 })),
            }]}
            value={{ kind: category ? [category] : [] }}
            onChange={(next) => setCategory((next.kind?.[0] as ReviewQueueCategory | undefined) ?? null)}
            onClearAll={() => {
              setCategory(null);
              tools.clearFilters();
            }}
            trailing={tools.controls} />
          <div className="court-list" id="document-checks" data-court-list ref={watch} role="region" aria-label="Checks">
            {queue.isPending ? <Skeleton active className="court-pad" /> : queue.isError ? (
              <Alert className="court-pad" type="error" showIcon title={queue.error.message} />
            ) : items.length === 0 ? (
              status === "open" && !category && !tools.active ? (
                <EmptyState title="Nothing to check">
                  When an amended document moves something you relied on, it appears here.
                </EmptyState>
              ) : (
                <EmptyState title="No checks match these filters" actions={<Button onClick={clearFilters}>Clear filters</Button>} />
              )
            ) : (
              <Table<ReviewQueueItem> size="small" pagination={false} rowKey="id" columns={columns} dataSource={items} tableLayout="fixed"
                rowClassName={(r) => (r.id === selected?.id ? "is-selected" : "")}
                onRow={(r) => {
                  const menu = rowMenu.bind(() => reviewItemMenu(kit, r, {
                    openFamily: (id) => navigate(documentsUrl(code, id)),
                    resolve: (next) => void resolve(r, next),
                    relink: () => openRelink(r),
                    busy: busyId === r.id,
                  }));
                  return {
                    ...menu, ...rowKeys(() => select(r.id), menu.onKeyDown),
                    onClick: () => select(r.id), "aria-selected": r.id === selected?.id,
                  };
                }} />
            )}
          </div>
        </div>
      </Workspace>
      {rowMenu.menu}
      <RelinkModal code={code} item={relinking} busy={busyId !== null} error={error?.text ?? null}
        onClose={() => setRelinking(null)} onRelink={(choice) => relinking && void resolve(relinking, "relinked", choice)} />
    </>
  );
}
