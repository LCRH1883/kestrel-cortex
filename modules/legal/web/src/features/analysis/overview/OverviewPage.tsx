import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Result, Skeleton } from "antd";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FileTextOutlined, RightOutlined } from "@caseorg/ui/icons";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, copyLinkItem, newTabItem, useMenuKit } from "../../claims/menuKit";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import type { OverviewSection } from "../insights/types";
import { overviewQuery } from "../keyEvents/api";
import { useReportCoverage } from "../insights/CoverageNote";
import { appPath } from "../keyEvents/ui";
import "@caseorg/core-web/features/things/itemTable.css";
import "./overview.css";

/** Shorter names for lists whose server title is long or technical. */
const NAMES: Record<string, string> = {
  bridges: "Events joining separate parts", unsupported_elements: "Elements with no support", contradictions: "Possible inconsistencies",
  unreviewed: "Suggested links to review", missing_paper: "Cited pages not in a binder",
};
const nameOf = (s: OverviewSection) => NAMES[s.key] ?? s.title;

/**
 * Case insights (opened from Home, "All case insights"): the lists at the left, the chosen one in the middle, each row a
 * link into the filtered key-events, gaps, map, matrix, timeline or incidents view. Counts come from rows this case may see.
 * Nothing here is a finding or a score.
 * URL: /c/:code/analysis/overview?list=gaps&compare=C2&mode=strict
 */
export function OverviewPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const compare = params.getAll("compare").filter(Boolean);
  const mode = params.get("mode") === "strict" ? "strict" : "union";

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const overview = useQuery({ ...overviewQuery(code, compare, mode), enabled: !!proceeding });
  useReportCoverage(overview.data?.coverage);

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }
  const sections = overview.data?.sections ?? [];
  // The list in the address, else the first that holds something.
  const chosen = sections.find((s) => s.key === params.get("list")) ?? sections.find((s) => s.count > 0) ?? sections[0];
  const choose = (key: string) => setParams((prev) => { const next = new URLSearchParams(prev); next.set("list", key); return next; }, { replace: true });
  const compared = overview.data && overview.data.cases.length > 1 ? `${overview.data.cases.join(", ")} (${overview.data.mode})` : null;

  return (
    <Workspace
      id="analysis-overview"
      defaultCollapsed={{ right: true }}
      limits={{ left: { def: 280, max: 440 } }}
      left={{
        label: "Lists",
        title: <>Lists <span className="muted num">{sections.length || ""}</span></>,
        content: sections.map((s) => (
          <ListRow key={s.key} selected={s === chosen} title={s.count ? nameOf(s) : <span className="muted">{nameOf(s)}</span>}
            trailing={<span className="muted num">{s.count}</span>} onClick={() => choose(s.key)} />
        )),
      }}
      right={{
        label: "About case insights",
        title: "About",
        content: (
          <PanelSection title="How to read case insights">
            <p className="an-pad an-note">
              Each list shows up to eight records and how many there are in all. A row opens the filtered view where you can
              review it. Counts describe what this case may see; they are review prompts, not findings, and no list measures
              importance or strength.
            </p>
          </PanelSection>
        ),
      }}
    >
      <PageHeader title="Case insights" sub={compared ?? "What stands out in this case, from links you have recorded"} />
      {overview.isPending ? <div className="panel-pad"><Skeleton active /></div>
        : overview.isError ? <Alert type="error" showIcon banner title={(overview.error as Error).message} />
        : <div className="ov-list">{chosen && <Section key={chosen.key} section={chosen} />}</div>}
    </Workspace>
  );
}

function Section({ section: s }: { section: OverviewSection }) {
  const headingId = `ov-${s.key}`;
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const rowMenu = (r: OverviewSection["rows"][number]) => {
    const to = appPath(r.href);
    return bind(() => [
      { key: "open", label: "Open", icon: <FileTextOutlined />, onSelect: () => navigate(to) },
      newTabItem(kit, to),
      { type: "divider" },
      copyItem(kit, "copy-label", "Copy text", r.detail ? `${r.label} ${r.detail}` : r.label),
      copyLinkItem(kit, to),
    ]);
  };
  return (
    <section className="ov-section" aria-labelledby={headingId} data-section={s.key}>
      <header>
        <div>
          <h2 id={headingId}>{nameOf(s)}</h2>
          {(s.note || s.truncated) && <p>{[s.note, s.truncated && `The first ${s.rows.length} of ${s.count}`].filter(Boolean).join(" ")}</p>}
        </div>
        {s.href && <Button className="ov-all" onClick={() => navigate(appPath(s.href!))}>Open the full list</Button>}
      </header>
      {s.rows.length === 0 ? <p className="ov-none">Nothing on this list.</p> : (
        <ul className="ov-rows">
          {s.rows.map((r) => (
            <li key={r.id} {...rowMenu(r)}>
              <Link to={appPath(r.href)} title={r.detail ? `${r.label}\n${r.detail}` : r.label}>
                <span className="ov-text">
                  <span className="ov-label">{r.label}</span>
                  {r.detail && <span className="ov-detail">{r.detail}</span>}
                </span>
                <RightOutlined aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
      {menu}
    </section>
  );
}
