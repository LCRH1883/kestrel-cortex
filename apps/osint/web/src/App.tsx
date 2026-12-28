import { BulkImport } from "@caseorg/osint-web/BulkImport";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useEffect } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useMatch, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { onRefused } from "@caseorg/api-client/sessionSignals";
import { AimOutlined, BellOutlined, DeleteOutlined, FileSearchOutlined, FolderOpenOutlined, InboxOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { AuthPage } from "@caseorg/osint-web/AuthPage";
import { clearHandoff } from "@caseorg/osint-web/captureHandoff";
import { Failure } from "@caseorg/osint-web/controls";
import { investigationUrl, type Investigation, type Session } from "@caseorg/osint-web/data";
import { InvestigationList, InvestigationOverview } from "@caseorg/osint-web/Investigations";
import { useReviewOverview } from "@caseorg/osint-web/reviewData";
const ReviewPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/ReviewPage")).ReviewPage }));
const CaptureHandoffPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/CaptureHandoffPage")).CaptureHandoffPage }));
const RegisterPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/RegisterPage")).RegisterPage }));
const EvidencePage = lazy(async () => ({ default: (await import("@caseorg/osint-web/EvidencePage")).EvidencePage }));
const EntityWorkspace = lazy(async () => ({ default: (await import("@caseorg/osint-web/EntityWorkspace")).EntityWorkspace }));
const RelationshipGraph = lazy(async () => ({ default: (await import("@caseorg/osint-web/RelationshipGraph")).RelationshipGraph }));
const TimelinePage = lazy(async () => ({ default: (await import("@caseorg/osint-web/TimelinePage")).TimelinePage }));
const PlaceMapPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/PlaceMapPage")).PlaceMapPage }));
const AnalysisPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/AnalysisPage")).AnalysisPage }));
const WorkPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/WorkPage")).WorkPage }));
const HypothesesPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/HypothesesPage")).HypothesesPage }));
const SearchPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/SearchPage")).SearchPage }));
const AccountPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/AccountPage")).AccountPage }));
const TrashPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/TrashPage")).TrashPage }));
const CsvExportPage = lazy(async () => ({ default: (await import("@caseorg/osint-web/CsvExportPage")).CsvExportPage }));

const sections = [
  { path: "investigation", name: "Investigation", Icon: AimOutlined },
  { path: "search", name: "Search", Icon: SearchOutlined },
  { path: "research", name: "Research", Icon: FileSearchOutlined },
  { path: "evidence", name: "Evidence", Icon: InboxOutlined },
  { path: "review", name: "Review", Icon: BellOutlined },
] as const;

function AlertCount({ id }: { id: number }) {
  const overview = useReviewOverview(id);
  if (overview.isError || !overview.data) return null;
  const count = overview.data.counts.new + overview.data.due + overview.data.flags_due + overview.data.findings_due;
  return count ? <span className="review-count" aria-label={count + " new or due"}>{count.toLocaleString()}</span> : null;
}

function Missing() {
  return <div className="reading-width"><h1>Page unavailable</h1><Link to="/investigations">All investigations</Link></div>;
}

function InvestigationSection() {
  const { id, section } = useParams();
  const [params] = useSearchParams();
  const number = Number(id);
  const valid = /^[1-9]\d*$/.test(id ?? "") && Number.isSafeInteger(number);
  const record = useQuery({
    queryKey: ["investigations", number],
    queryFn: ({ signal }) => api<Investigation>(`investigations/${number}`, { signal }),
    enabled: valid,
  });
  if (!valid || (section && !sections.some((tab) => tab.path === section))) return <Missing />;
  if (!section) return <Navigate to={investigationUrl(number)} replace />;
  if (record.isPending) return <p className="reading-width" role="status">Opening investigation…</p>;
  if (record.isError) return <div className="reading-width"><Failure error={record.error} retry={() => void record.refetch()} />
    <Link to="/investigations">All investigations</Link></div>;
  const view = params.get("view");
  if (section === "search") return <Suspense fallback={<p role="status" className="reading-width">Opening search…</p>}>
    <SearchPage key={number} investigation={record.data} /></Suspense>;
  if (section === "review") return <Suspense fallback={<p role="status" className="reading-width">Opening review…</p>}>
    <ReviewPage key={number} investigation={record.data} /></Suspense>;
  if (section === "evidence" && view !== "references" && !params.has("item") && !params.has("new")) {
    return <Suspense fallback={<p role="status" className="reading-width">Opening evidence…</p>}><EvidencePage investigation={record.data} /></Suspense>;
  }
  if (section === "research" || section === "evidence") {
    return <Suspense fallback={<p className="reading-width" role="status">Opening register…</p>}>
      <RegisterPage key={`${number}-${section}`} investigation={record.data} register={section} />
    </Suspense>;
  }
  if (view === "work") return <Suspense fallback={<p role="status" className="reading-width">Opening tasks and leads…</p>}>
    <WorkPage key={number} investigation={record.data} /></Suspense>;
  if (view === "export") return <Suspense fallback={<p role="status" className="reading-width">Opening CSV export…</p>}>
    <CsvExportPage key={number} investigation={record.data} /></Suspense>;
  if (view === "hypotheses") return <Suspense fallback={<p role="status" className="reading-width">Opening hypotheses…</p>}>
    <HypothesesPage key={number} investigation={record.data} /></Suspense>;
  if (view === "entities" || view === "relationships") return <Suspense fallback={<p role="status" className="reading-width">Opening investigation…</p>}>
    <EntityWorkspace key={number} investigation={record.data} view={view} /></Suspense>;
  if (view === "graph") return <Suspense fallback={<p role="status" className="reading-width">Opening graph…</p>}>
    <RelationshipGraph key={number} investigation={record.data} /></Suspense>;
  if (view === "timeline") return <Suspense fallback={<p role="status" className="reading-width">Opening timeline…</p>}>
    <TimelinePage key={number} investigation={record.data} /></Suspense>;
  if (view === "map") return <Suspense fallback={<p role="status" className="reading-width">Opening map…</p>}>
    <PlaceMapPage key={number} investigation={record.data} /></Suspense>;
  if (view === "reports" || view === "findings") return <Suspense fallback={<p role="status" className="reading-width">Opening investigation…</p>}>
    <AnalysisPage key={number} investigation={record.data} view={view} /></Suspense>;
  return <InvestigationOverview key={number} record={record.data} />;
}

function Shell({ session, signedOut }: { session: Session; signedOut: () => void }) {
  const match = useMatch("/investigations/:id/*");
  const current = match && /^[1-9]\d*$/.test(match.params.id ?? "") ? Number(match.params.id) : undefined;
  const navigate = useNavigate();
  useEffect(() => {
    if (!current) return;
    function search(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== "k"
          || event.defaultPrevented || document.querySelector('dialog[open], [aria-modal="true"]')) return;
      event.preventDefault();
      const field = document.getElementById("investigation-search");
      if (field instanceof HTMLInputElement) { field.focus(); field.select(); }
      else navigate(investigationUrl(current!, "search"));
    }
    window.addEventListener("keydown", search);
    return () => window.removeEventListener("keydown", search);
  }, [current, navigate]);
  const logout = useMutation({ mutationFn: () => api("auth/logout", { method: "POST" }), onSuccess: signedOut });
  return <div className="product-shell">
    <header className="masthead">
      <Link to="/investigations" className="brand"><img src="/kestrel.svg" alt="" /><span>Kestrel Cortex <b>OSINT</b></span></Link>
      <div className="account"><NavLink to="/account" title="Account and backups">{session.username}</NavLink>
        <button className="quiet" onClick={() => logout.mutate()} disabled={logout.isPending}>Sign out</button></div>
    </header>
    <aside className="product-rail" aria-label="Workspace navigation">
      <nav><NavLink end to="/investigations"><FolderOpenOutlined /> All investigations</NavLink>
        <NavLink to="/trash"><DeleteOutlined /> Trash</NavLink>
        {current !== undefined && <div className="workspace-links">{sections.map(({ path, name, Icon }) =>
          <NavLink key={path} to={investigationUrl(current, path)}><Icon />{name}
            {path === "review" && <AlertCount id={current} />}</NavLink>)}</div>}
      </nav>
    </aside>
    <main className="product-main">
      {logout.isError && <Failure error={logout.error} />}
      <BulkImport investigation={current} />
      <Routes>
        <Route index element={<Navigate to="/investigations" replace />} />
        <Route path="/capture-import" element={<Suspense fallback={<p role="status">Opening browser capture…</p>}><CaptureHandoffPage /></Suspense>} />
        <Route path="/account" element={<Suspense fallback={<p role="status" className="reading-width">Opening account…</p>}>
          <AccountPage username={session.username ?? ""} /></Suspense>} />
        <Route path="/trash" element={<Suspense fallback={<p role="status" className="reading-width">Opening Trash…</p>}><TrashPage /></Suspense>} />
        <Route path="/investigations" element={<InvestigationList />} />
        <Route path="/investigations/:id/:section?" element={<InvestigationSection />} />
        <Route path="*" element={<Missing />} />
      </Routes>
    </main>
  </div>;
}

export function App() {
  const { pathname } = useLocation();
  useEffect(() => { if (pathname !== "/capture-import") clearHandoff(); }, [pathname]);
  const client = useQueryClient();
  const session = useQuery({ queryKey: ["session"], queryFn: ({ signal }) => api<Session>("auth/session", { signal }) });
  useEffect(() => onRefused(() => { void client.invalidateQueries({ queryKey: ["session"] }); }), [client]);
  useEffect(() => {
    if (session.data && !session.data.authenticated) client.removeQueries({ queryKey: ["investigations"] });
  }, [client, session.data]);
  function changeSession(data: Session) {
    client.removeQueries({ queryKey: ["investigations"] });
    client.setQueryData(["session"], data);
  }
  if (session.isPending) return <main className="reading-width" role="status">Opening Kestrel Cortex OSINT…</main>;
  if (session.isError) return <main className="reading-width"><Failure error={session.error} retry={() => void session.refetch()} /></main>;
  if (!session.data.authenticated) return <AuthPage setup={!!session.data.needs_setup} onSession={changeSession} />;
  return <Shell key={session.data.username} session={session.data}
    signedOut={() => { clearHandoff(); changeSession({ authenticated: false }); }} />;
}
