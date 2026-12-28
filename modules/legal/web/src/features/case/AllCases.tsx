import { DeleteOutlined, PlusOutlined, TableIcon, PartitionOutlined } from "@caseorg/ui/icons";
import { ItemTable, NameMark, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { useQuery } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { StartCaseModal } from "@caseorg/ui/cases/StartCaseModal";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { DeleteCaseModal } from "./CaseTrash";
import { CaseBoard } from "./board/CaseBoard";
import { CustomiseStages } from "./board/CustomiseStages";
import { casesInTab, stageMark, stageTabs } from "./board/board";
import { listStages, stagesKey } from "./board/stagesApi";
import "./board/board.css";
import "./case.css";

type Layout = "table" | "board";

const STATUS: Record<string, string> = { active: "Active", stayed: "Stayed", closed: "Closed" };
const LAYOUTS = [
  { value: "table" as const, label: "Table", icon: <TableIcon /> },
  { value: "board" as const, label: "Board", icon: <PartitionOutlined /> },
];
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Every case, with a way to start a new one. Tabs for the stages, one filter bar, and a table or a board. */
export function AllCases({ current }: { current: string }) {
  const navigate = useNavigate();
  const [starting, setStarting] = useState(false);
  const [q, setQ] = useListSetting("AllCases:q", "");
  const [deleting, setDeleting] = useState<Proceeding | null>(null);
  const cases = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [layout, setLayout] = useListSetting<Layout>("AllCases:layout", "table");
  const [customising, setCustomising] = useState(false);
  const [tab, setTab] = useListSetting("AllCases:stage", "all");
  const stages = useQuery({ queryKey: stagesKey, queryFn: listStages });
  const sorted = useMemo(
    () => [...(cases.data ?? [])].sort((a, b) => proceedingName(a).localeCompare(proceedingName(b))),
    [cases.data],
  );
  const tabs = stageTabs(sorted, stages.data ?? []);
  const activeTab = tabs.some((t) => t.key === tab) ? tab : "all";
  const matching = useMemo(() => {
    const words = q.trim().toLowerCase();
    const all = casesInTab(sorted, stages.data ?? [], activeTab);
    if (!words) return all;
    return all.filter((p) =>
      [proceedingName(p), p.title, p.code, p.court_file_number, p.registry].join(" ").toLowerCase().includes(words),
    );
  }, [sorted, stages.data, activeTab, q]);
  const tools = useListTools(matching, {
    Name: p => proceedingName(p), Code: p => p.code, "File number": p => p.court_file_number, Registry: p => p.registry,
    Stage: p => p.stage_name ?? "",
  }, "cases");
  const shown = tools.rows;
  const open = (p: Proceeding) => navigate(`/c/${p.code}/case`);

  const columns: ItemColumn<Proceeding>[] = [
    {
      key: "file", title: "Court file", width: 150, from: 480,
      render: (p) => p.court_file_number ? <span className="mono">{p.court_file_number}</span> : <span className="muted">Not filed</span>,
    },
    { key: "registry", title: tools.heading("Registry"), width: 130, from: 860, render: (p) => p.registry },
    {
      key: "stage", title: tools.heading("Stage"), width: 140,
      render: (p) => p.stage_name ? <StatusChip tone={stageMark(p.stage_name).tone}>{p.stage_name}</StatusChip> : <span className="muted">No stage</span>,
    },
    { key: "status", title: "Court status", width: 120, from: 720, render: (p) => <span className="muted">{STATUS[p.status] ?? p.status}</span> },
    { key: "claims", title: "Claims", width: 80, from: 600, render: (p) => <span className="num">{p.claim_count}</span> },
  ];

  return (
    <Workspace id="all-cases">
      <PageHeader title="All cases" sub={cases.data && plural(cases.data.length, "case", "cases")} actions={<>
        <Button onClick={() => setCustomising(true)}>Customise stages</Button>
        <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setStarting(true)}>Start a case</Button>
      </>} />
      <PageTabs>
        <ViewTabs label="Case stages" controls="all-cases-list" active={activeTab}
          tabs={tabs.map((t) => ({ ...t, count: cases.data && stages.data ? t.count : undefined }))} onSelect={setTab}
          trailing={<PickMenu<Layout> label="View" value={layout} onChange={setLayout} options={LAYOUTS} />} />
      </PageTabs>
      <FilterBar label="Case filters"
        search={{ value: q, onChange: setQ, label: "Find a case", placeholder: "Name, code or court file number" }}
        onClearAll={() => { setQ(""); tools.clearFilters(); }}
        trailing={<>
          <span className="muted num" role="status">{shown.length} of {cases.data?.length ?? 0}</span>
          {tools.controls}
        </>} />
      <div className="it-scroll" id="all-cases-list">
        {cases.isPending ? (
          <div className="panel-pad"><Skeleton active /></div>
        ) : cases.isError ? (
          <p className="panel-hint">The list of cases could not be loaded.</p>
        ) : layout === "board" ? (
          stages.isError ? <p className="panel-hint">The stages could not be loaded.</p>
            : !stages.data ? <div className="panel-pad"><Skeleton active /></div>
            : <CaseBoard cases={shown} stages={stages.data} current={current} />
        ) : (
          <>
            {shown.length === 0 ? (
              <p className="panel-hint">
                {q || tools.active ? "No case matches."
                  : sorted.length ? `No cases under ${tabs.find((t) => t.key === activeTab)?.label ?? "this stage"}.`
                  : "No cases yet. Start one with just a name."}
              </p>
            ) : (
              <ItemTable label="Cases" nameTitle={tools.heading("Name")} rows={shown} rowKey={(p) => p.code} selected={current}
                icon={(p) => <NameMark name={proceedingName(p).replace(/\sv\.?\s/i, " ")} square />} name={proceedingName} onOpen={open}
                sub={(p) => [p.code === current && "Open now", plural(p.parties.length, "party", "parties"), p.is_synthetic && "Demo"].filter(Boolean).join(" · ")}
                columns={columns} menuName={proceedingName} menu={(p) => [
                  { key: "open", label: "Open", onSelect: () => open(p) },
                  { type: "divider" },
                  { key: "delete", label: "Delete case…", icon: <DeleteOutlined />, danger: true, onSelect: () => setDeleting(p) },
                ]} />
            )}
            <p className="case-foot">
              <DeleteOutlined aria-hidden /> Looking for a case you removed? <Link to={`/c/${encodeURIComponent(current)}/case/trash`}>Deleted cases</Link>
            </p>
          </>
        )}
      </div>
      <StartCaseModal open={starting} onClose={() => setStarting(false)} />
      <CustomiseStages open={customising} stages={stages.data ?? []} onClose={() => setCustomising(false)} />
      <DeleteCaseModal
        code={deleting?.code ?? ""}
        label={deleting ? proceedingName(deleting) : ""}
        open={!!deleting}
        onClose={() => setDeleting(null)}
        onDeleted={() => deleting?.code === current && navigate("/", { replace: true })}
      />
    </Workspace>
  );
}
