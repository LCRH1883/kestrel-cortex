import { useQuery } from "@tanstack/react-query";
import { Alert, Result, Skeleton } from "antd";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FileTextOutlined } from "@ant-design/icons";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, copyLinkItem, newTabItem, useMenuKit } from "../../claims/menuKit";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import type { OverviewSection } from "../insights/types";
import { overviewQuery } from "../keyEvents/api";
import { useReportCoverage } from "../insights/CoverageNote";
import { appPath } from "../keyEvents/ui";
import "../keyEvents/keyEvents.css";

/**
 * Analysis overview: one plain list of sections, each row a link into
 * the filtered key-events, gaps, map, matrix, timeline or incidents view. Counts come from rows this case may see.
 * Nothing here is a finding or a score.
 * URL: /c/:code/analysis/overview?compare=C2&mode=strict
 */
export function OverviewPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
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

  return (
    <Workspace
      id="analysis-overview"
      defaultCollapsed={{ right: true }}
      limits={{ left: { def: 280, max: 440 } }}
      left={{
        label: "Sections",
        title: "Overview",
        content: (
          <div className="mp-filters">
            <PanelSection title="Sections" count={sections.length}>
              {sections.map((s) => (
                <ListRow
                  key={s.key}
                  title={s.title}
                  meta={<span className="num">{s.count}</span>}
                  onClick={() => document.getElementById(`ov-${s.key}`)?.scrollIntoView({ block: "start" })}
                />
              ))}
            </PanelSection>
          </div>
        ),
      }}
      right={{
        label: "About the overview",
        title: "About",
        content: (
          <PanelSection title="How to read the overview">
            <p className="an-pad an-note">
              Each section lists up to eight records and how many there are in all. A row opens the filtered view where
              you can review it. Counts describe what this case may see; they are review prompts, not findings, and no
              section measures importance or strength.
            </p>
          </PanelSection>
        ),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Overview</span>
          {overview.data && overview.data.cases.length > 1 && (
            <span className="cl-meta">
              {overview.data.cases.join(", ")} ({overview.data.mode})
            </span>
          )}
        </Toolbar>
        <div className="an-body">
          {overview.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : overview.isError ? (
            <Alert type="error" showIcon banner title={(overview.error as Error).message} />
          ) : (
            <>
              <div className="ov-list">
                {sections.map((s) => (
                  <Section key={s.key} section={s} />
                ))}
              </div>
            </>
          )}
        </div>
      </div>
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
      <h2 id={headingId}>
        <span>{s.title}</span>
        <span className="ov-count num">
          {s.count}
          {s.truncated ? ", first 8 shown" : ""}
        </span>
        {s.href && (
          <>
            <span className="ov-sep" aria-hidden>
              ·
            </span>
            <Link className="ov-all" to={appPath(s.href)}>
              Open the full list
            </Link>
          </>
        )}
      </h2>
      {s.note && <p className="ov-note">{s.note}</p>}
      {s.rows.length === 0 && !s.note ? (
        <p className="ov-note">None.</p>
      ) : (
        <ul className="ov-rows">
          {s.rows.map((r) => (
            <li key={r.id} {...rowMenu(r)}>
              <RefLink to={appPath(r.href)} title={r.label}>
                {r.label}
              </RefLink>
              {r.detail && (
                <span className="ov-detail" title={r.detail}>
                  {r.detail}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {menu}
    </section>
  );
}
