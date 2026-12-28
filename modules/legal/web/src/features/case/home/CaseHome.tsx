import { AiIcon, ArrowRightOutlined, CheckCircleOutlined, ClockCircleOutlined, ErrorIcon, WarningOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, type EvidenceRow, type Proceeding } from "@caseorg/api-client/api";
import { CopyProtection, copyGapsQuery } from "@caseorg/core-web/features/evidence/CopyProtection";
import { useImportDrawer } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { timelineUrl, type Timeline } from "@caseorg/core-web/features/chronology/types";
import { RecentNotes } from "@caseorg/core-web/features/notes/RecentNotes";
import { listTasks } from "@caseorg/core-web/features/tasks/tasksApi";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { courtTimelineUrl } from "@caseorg/ui/links/urls";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { zoneDate } from "@caseorg/ui/time/zoneTime";
import { overviewQuery } from "../../analysis/keyEvents/api";
import { appPath } from "../../analysis/keyEvents/ui";
import { CourtCalendarModal } from "../../calendar/CourtCalendarModal";
import { CourtSteps } from "../../register/CourtSteps";
import { stageMark } from "../board/board";
import { listStages, stagesKey } from "../board/stagesApi";
import { ROLE_OPTIONS } from "../parties/api";
import { OurPleading } from "../intake/OurPleading";
import { Pleadings } from "../intake/Pleadings";
import { attentionRows, dueWithin, homeSteps, nextStep, pleadingState, type HomeStep, type StepState, type Tone } from "./homeSteps";
import { draftsKey, intakeApi, pleadingsKey } from "../intake/api";
import { suggestionsKey, suggestionsWaiting } from "../../suggestions/SuggestionsInboxPage";
import { ResumeReview } from "./ResumeReview";
import { UpdateLine } from "./UpdateLine";
import "./home.css";

/** The icon beside each state; the state is always written out too, so colour and shape are never the only signal. */
const STEP_ICON: Record<StepState, ReactNode> = {
  done: <CheckCircleOutlined aria-hidden />, waiting: <WarningOutlined aria-hidden />, progress: <ClockCircleOutlined aria-hidden />,
  todo: <span className="dot m-pending" aria-hidden />,
};
const TONE_ICON: Record<Tone, ReactNode> = {
  error: <ErrorIcon aria-hidden />, warn: <WarningOutlined aria-hidden />, info: <span className="dot m-pending" aria-hidden />,
};

/**
 * Overview → Home: where the case stands and what to do next.
 * Centre: what to do next, the steps, then what needs attention, then the pleadings. Right panel: <CaseFacts/>.
 */
export function CaseHome({ proceeding: p }: { proceeding: Proceeding }) {
  const code = p.code;
  const openImport = useImportDrawer();
  const navigate = useNavigate();
  const [calendarOpen, setCalendarOpen] = useState(false);
  const evidence = useQuery({ queryKey: ["evidence", code], queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence`) });
  const pleadings = useQuery({ queryKey: pleadingsKey(code), queryFn: () => intakeApi.pleadings(code) });
  const drafts = useQuery({ queryKey: draftsKey(code), queryFn: () => intakeApi.list(code) });
  const inbox = useQuery({
    queryKey: ["inbox", `proceeding=${code}&status=unreviewed`],
    queryFn: ({ signal }) =>
      api<{ status_counts?: Record<string, number> }>(`inbox?proceeding=${encodeURIComponent(code)}&status=unreviewed`, { signal }),
    staleTime: 30_000,
  });
  const failed = useQuery({
    queryKey: ["inbox", `proceeding=${code}&has_failed_jobs=1&count_only=1`],
    queryFn: ({ signal }) =>
      api<{ total: number }>(`inbox?proceeding=${encodeURIComponent(code)}&has_failed_jobs=1&count_only=1`, { signal }),
    staleTime: 30_000,
  });
  const timeline = useQuery({ queryKey: ["chronology", code, timelineUrl(code)], queryFn: () => api<Timeline>(timelineUrl(code)) });
  const tasks = useQuery({ queryKey: ["tasks", code, "home"], queryFn: () => listTasks(code, { status: "open" }) });
  const suggested = useQuery({
    queryKey: [...suggestionsKey(code), "count"],
    queryFn: () => suggestionsWaiting(code),
    staleTime: 30_000,
  });
  const copies = useQuery(copyGapsQuery(code));
  const [params, setParams] = useSearchParams();
  const closeCopies = () => setParams((p) => { const next = new URLSearchParams(p); next.delete("copies"); return next; }, { replace: true });
  const overview = useQuery({ ...overviewQuery(code, [], "union"), staleTime: 60_000 });

  const sections = Object.fromEntries(
    (overview.data?.sections ?? []).map((s) => [s.key, { count: s.count, to: appPath(s.href) }]),
  );
  const steps = homeSteps({
    code,
    evidence: evidence.data?.length,
    inboxWaiting: inbox.data ? (inbox.data.status_counts?.unreviewed ?? 0) : undefined,
    claims: p.claim_count,
    events: timeline.data?.events.length,
    unproved: overview.data ? (sections.unsupported_elements ?? { count: 0, to: `/c/${code}/claims` }) : undefined,
    pleading: pleadings.data && drafts.data ? pleadingState(pleadings.data, drafts.data) : undefined,
  });

  const today = zoneDate(new Date());
  const open = tasks.data?.results ?? [];
  const overdue = open
    .filter((t) => t.is_overdue)
    .sort((a, b) => (a.due_date ?? "").localeCompare(b.due_date ?? ""));
  const attention = attentionRows({
    code,
    overdue,
    overdueCount: overdue.length,
    dueSoon: open.filter((t) => !t.is_overdue && dueWithin(t.due_date, today, 7)).length,
    failed: failed.data?.total ?? 0,
    unprotected: copies.data?.copies.length,
    suggested: suggested.data,
    sections,
  });
  const checking = tasks.isPending || failed.isPending || overview.isPending;

  const next = nextStep(steps);
  const done = steps.filter((s) => s.state === "done").length;
  const addFiles = () => openImport(code);

  return (
    <div className="it-scroll">
      <PageHeader title={proceedingName(p)}
        sub={<>{p.court_file_number ? <>Court file <span className="mono">{p.court_file_number}</span></> : "Not filed yet"}{p.court && ` · ${p.court}`}</>}
        actions={<RecordLinks code={code} source={`case:${code}`} />} />
      <div className="home">
        <UpdateLine />
        {next && (
          <section className="home-next" aria-label="Do next">
            <ArrowRightOutlined aria-hidden />
            <div>
              <h2>Do next: {next.title.replace(/^\d+\. (.)/, (_, c: string) => c.toLowerCase())}</h2>
              <p>{next.stateText}{next.detail && ` · ${next.detail}`}</p>
            </div>
            <NextButton step={next} onAdd={addFiles} />
          </section>
        )}

        <h2 className="case-h">Steps <span className="muted num">{done} of {steps.length} done</span></h2>
        <div className="home-bar" aria-hidden>{steps.map((s) => <span key={s.key} className={`is-${s.state}`} />)}</div>
        <ol className="home-steps">
          {steps.map((s) => <StepRow key={s.key} step={s} onAdd={addFiles} />)}
        </ol>

        <CourtSteps code={code} onSelect={(e) => navigate(courtTimelineUrl(code), { state: { event: e } })} onCalendar={() => setCalendarOpen(true)}
          head={
            <div className="court-stands-head">
              <h2 className="case-h">Where the court case stands</h2>
              <Link to={courtTimelineUrl(code)}>Open Court timeline</Link>
            </div>
          } />
        <CourtCalendarModal code={code} open={calendarOpen} onClose={() => setCalendarOpen(false)} />

        <ResumeReview code={code} />

        <h2 className="case-h">Needs your attention {attention.length > 0 && <span className="muted num">{attention.length}</span>}</h2>
        {attention.length ? (
          <ul className="home-steps">
            {attention.map((r) => (
              <li key={r.key} className={`home-row home-tone-${r.tone}`}>
                <span className="home-mark">{r.key === "suggestions" ? <AiIcon className="home-ai" aria-hidden /> : TONE_ICON[r.tone]}</span>
                <span className="home-row-title">{r.text}</span>
                <span />
                <Link to={r.link.to}>{r.link.label}</Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted home-quiet">{checking ? "Checking…" : "Nothing needs your attention."}</p>
        )}
        <p className="home-more"><Link to={`/c/${encodeURIComponent(code)}/analysis/overview`}>All case insights</Link></p>

        <CopyProtection code={code} open={params.get("copies") === "1"} onClose={closeCopies} />

        <div id="pleadings">
          <Pleadings proceeding={p} />
          <OurPleading proceeding={p} />
        </div>
      </div>
    </div>
  );
}

function NextButton({ step: s, onAdd }: { step: HomeStep; onAdd: () => void }) {
  const navigate = useNavigate();
  const go = () => {
    if (s.action === "add") return onAdd();
    const to = s.link!.to;
    if (to.startsWith("#")) document.querySelector(to)?.scrollIntoView({ block: "start" });
    else navigate(to);
  };
  return <Button type="primary" onClick={go}>{s.link!.label} <ArrowRightOutlined aria-hidden /></Button>;
}

function StepRow({ step: s, onAdd }: { step: HomeStep; onAdd: () => void }) {
  const link = s.link;
  let action: ReactNode = null;
  if (s.action === "add") action = <Button size="small" onClick={onAdd}>Add files</Button>;
  else if (link?.to.startsWith("#")) action = <a href={link.to}>{link.label}</a>;
  else if (link) action = <Link to={link.to}>{link.label}</Link>;
  return (
    <li className={`home-row home-step-${s.state}`}>
      <span className="home-mark">{STEP_ICON[s.state]}</span>
      <span className="home-row-title">{s.title}</span>
      <span className="home-row-state">{s.stateText}{s.detail && ` · ${s.detail}`}</span>
      {action}
    </li>
  );
}

/** Parties in the order of the case title: plaintiffs first. */
const rank = (role: string) => (ROLE_OPTIONS.findIndex((r) => r.value === role) + 99) % 99;

/** Right panel on Home: the court case's details and the case notes, each with a way to change them. */
export function CaseFacts({ proceeding: p, linked }: { proceeding: Proceeding; linked?: number }) {
  const c = `/c/${encodeURIComponent(p.code)}/case`;
  const stages = useQuery({ queryKey: stagesKey, queryFn: listStages });
  const stage = stages.data?.find((s) => s.id === p.stage)?.name;
  const roles = [...new Set([...p.parties].sort((a, b) => rank(a.role) - rank(b.role)).map((x) => x.role_label || "Party"))];
  return (
    <>
      <PanelSection title="Court case" extra={<Link to={`${c}/details`} aria-label="Edit court details">Edit</Link>}>
        <PropertyList>
          <Have label="Court" value={p.court} />
          <Have label="Registry" value={p.registry} />
          <Have label="Court file" value={p.court_file_number && <span className="mono">{p.court_file_number}</span>} />
          <Have label="Title" value={p.title && <>{p.title}{!p.title_is_custom && <span className="muted"> (from the parties)</span>}</>} />
          {stages.data && <Prop label="Stage">{stage ? <StatusChip tone={stageMark(stage).tone}>{stage}</StatusChip> : <span className="muted">No stage</span>}</Prop>}
          {!roles.length && <Have label="Parties" value={undefined} />}
          {roles.map((role) => (
            <Prop key={role} label={role}>
              <span className="home-chips">
                {p.parties.filter((x) => (x.role_label || "Party") === role).map((x) => (
                  <RefLink key={x.id} to={`${c}/parties?party=${x.id}`} title={x.name}>{x.short_name || x.name}</RefLink>
                ))}
              </span>
            </Prop>
          ))}
          {!!linked && (
            <Prop label="Linked cases"><Link to={`${c}/linked`}>{linked === 1 ? "1 case" : `${linked} cases`}</Link></Prop>
          )}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Notes"><RecentNotes code={p.code} /></PanelSection>
    </>
  );
}

/** A detail that says in words when it has not been added yet. */
function Have({ label, value }: { label: string; value: ReactNode }) {
  return <Prop label={label}>{value || <span className="muted">Not added yet</span>}</Prop>;
}
