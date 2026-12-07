import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Spin, Typography } from "antd";
import { useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AiPage } from "@caseorg/core-web/features/ai/AiPage";
import { AnalysisPage } from "@caseorg/legal-web/features/analysis/AnalysisPage";
import { AnalysisLayout } from "@caseorg/legal-web/features/analysis/AnalysisTabBar";
import { IncidentsPage } from "@caseorg/legal-web/features/analysis/incidents/IncidentsPage";
import { ExportsPage } from "@caseorg/legal-web/features/analysis/exports/ExportsPage";
import { GapsPage } from "@caseorg/legal-web/features/analysis/gaps/GapsPage";
import { KeyEventsPage } from "@caseorg/legal-web/features/analysis/keyEvents/KeyEventsPage";
import { MapPage } from "@caseorg/legal-web/features/analysis/map/MapPage";
import { OverviewPage } from "@caseorg/legal-web/features/analysis/overview/OverviewPage";
import { StorylinePage } from "@caseorg/legal-web/features/analysis/storyline/StorylinePage";
import { SuggestionsPage } from "@caseorg/legal-web/features/analysis/suggestions/SuggestionsPage";
import { ProofPage } from "@caseorg/legal-web/features/analysis/proof/ProofPage";
import { TimelinePage } from "@caseorg/legal-web/features/analysis/timeline/TimelinePage";
import { ApplicationsPage } from "@caseorg/legal-web/features/applications/ApplicationsPage";
import { AuthoritiesPage } from "@caseorg/legal-web/features/authorities/AuthoritiesPage";
import { BinderDeskPage } from "@caseorg/legal-web/features/binders/BinderDeskPage";
import { CapturePage } from "@caseorg/core-web/features/capture/CapturePage";
import { ChatsPage } from "@caseorg/core-web/features/chats/ChatsPage";
import { ChatTimelinePage } from "@caseorg/core-web/features/chats/timeline/ChatTimelinePage";
import { ClaimsWorkbench } from "@caseorg/legal-web/features/claims/ClaimsWorkbench";
import { CourtChronologyPage } from "@caseorg/legal-web/features/register/CourtChronologyPage";
import { DocumentRegisterPage } from "@caseorg/legal-web/features/register/DocumentRegisterPage";
import { CorrespondencePage } from "@caseorg/core-web/features/correspondence/CorrespondencePage";
import { DraftsPage } from "@caseorg/core-web/features/drafts/DraftsPage";
import { EvidencePage } from "@caseorg/core-web/features/evidence/EvidencePage";
import { ImportProvider } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { HealthPage } from "@caseorg/core-web/features/health/HealthPage";
import { InboxPage } from "@caseorg/core-web/features/inbox/InboxPage";
import { LegislationPage } from "@caseorg/legal-web/features/legislation/LegislationPage";
import { ReaderPage } from "@caseorg/core-web/features/reader/ReaderPage";
import { SearchPage } from "@caseorg/core-web/features/search/SearchPage";
import { SettingsPage } from "@caseorg/core-web/features/settings/SettingsPage";
import { TasksPage } from "@caseorg/core-web/features/tasks/TasksPage";
import { AppHeader, rememberedProceeding, useActiveCode } from "@caseorg/ui/AppHeader";
import { ProceedingModal } from "@caseorg/ui/ProceedingModal";
import { Rail } from "@caseorg/ui/shell/Rail";
import { api, type Proceeding, type Session } from "@caseorg/api-client/api";
import { LoginPage } from "@caseorg/ui/LoginPage";

/*
 * Route map (one owner per feature folder):
 *   /c/:code[/claims/:localId]          claims workbench; reader opens via ?source=&v=&page=&anchor=
 *   /c/:code/read/:label?v=&page=&anchor=   full-width source reader (search/binder hits land here)
 *   /c/:code/evidence[/:label]          evidence list + detail drawer
 *   /c/:code/drafts[/:draftId]          notes and drafts
 *   /c/:code/binders                    binder desk and paper lookup
 *   /c/:code/chronology                 case / claim / person timelines
 *   /c/:code/authorities                arguments and case-law pinpoints
 *   /c/:code/legislation                federal Acts and regulations (offline), notes and pins
 *   /c/:code/search?q=                  scoped search
 *   /c/:code/correspondence[/:label]    correspondence workbench
 *   /c/:code/chats[/:label]?v=&msg=&gen=&q=&sender=   chat exports (WhatsApp, SMS …), one at a time
 *   /c/:code/chats/timeline?sources=&at=&msg=&group=&gap=&tz=&view=   several chats side by side
 *   /capture[?p=CODE]#u=&t=&s=          "Send to Case Organizer" (the browser button's landing page)
 *   /inbox                              evidence inbox (not tied to one proceeding)
 *   /health                             system health
 */
export function App() {
  const session = useQuery({ queryKey: ["session"], queryFn: () => api<Session>("auth/session") });

  if (session.isPending) return <FullPageSpin />;
  if (!session.data?.authenticated) return <LoginPage />;

  return (
    <ImportProvider>
      <Frame username={session.data.username ?? ""}>
          <Routes>
            <Route path="/" element={<HomeRedirect />} />
            <Route path="/c/:code" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/documents" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/documents/:familyId" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/claims" element={<ClaimsWorkbench />} />
            <Route path="/c/:code/claims/:localId" element={<ClaimsWorkbench />} />
            <Route path="/c/:code/applications" element={<ApplicationsPage />} />
            <Route path="/c/:code/applications/:appId" element={<ApplicationsPage />} />
            <Route path="/c/:code/read/:label" element={<ReaderPage />} />
            <Route path="/c/:code/evidence" element={<EvidencePage />} />
            <Route path="/c/:code/evidence/:label" element={<EvidencePage />} />
            <Route path="/c/:code/drafts" element={<DraftsPage />} />
            <Route path="/c/:code/drafts/:draftId" element={<DraftsPage />} />
            <Route path="/c/:code/binders" element={<BinderDeskPage />} />
            <Route path="/c/:code/chronology" element={<CourtChronologyPage />} />
            <Route path="/c/:code/authorities" element={<AuthoritiesPage />} />
            <Route path="/c/:code/legislation" element={<LegislationPage />} />
            <Route path="/c/:code/analysis" element={<AnalysisLayout />}>
              <Route index element={<Navigate to="matrix" replace />} />
              <Route path="matrix" element={<AnalysisPage />} />
              <Route path="map" element={<MapPage />} />
              <Route path="incidents" element={<IncidentsPage />} />
              <Route path="incidents/:localId" element={<IncidentsPage />} />
              <Route path="timeline" element={<TimelinePage />} />
              <Route path="proof" element={<ProofPage />} />
              <Route path="overview" element={<OverviewPage />} />
              <Route path="key-events" element={<KeyEventsPage />} />
              <Route path="gaps" element={<GapsPage />} />
              <Route path="suggestions" element={<SuggestionsPage />} />
              <Route path="exports" element={<ExportsPage />} />
              <Route path="storyline" element={<StorylinePage />} />
            </Route>
            <Route path="/c/:code/search" element={<SearchPage />} />
            <Route path="/c/:code/tasks" element={<TasksPage />} />
            <Route path="/c/:code/ai" element={<AiPage />} />
            <Route path="/c/:code/correspondence" element={<CorrespondencePage />} />
            <Route path="/c/:code/correspondence/:label" element={<CorrespondencePage />} />
            <Route path="/c/:code/chats" element={<ChatsPage />} />
            <Route path="/c/:code/chats/timeline" element={<ChatTimelinePage />} />
            <Route path="/c/:code/chats/:label" element={<ChatsPage />} />
            <Route path="/capture" element={<CapturePage />} />
            <Route path="/inbox" element={<InboxPage />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
      </Frame>
    </ImportProvider>
  );
}

/** Top bar, icon rail and the main area every screen renders into. */
function Frame({ username, children }: { username: string; children: React.ReactNode }) {
  const code = useActiveCode();
  return (
    <div className="app-frame">
      <AppHeader username={username} />
      <Rail code={code} />
      <main className="app-main">{children}</main>
    </div>
  );
}

function HomeRedirect() {
  const [createOpen, setCreateOpen] = useState(false);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  if (proceedings.isPending) return <FullPageSpin />;
  const list = proceedings.data ?? [];
  if (list.length === 0) {
    return (
      <div style={{ padding: 48, maxWidth: 560 }}>
        <h2>No proceedings yet</h2>
        <p>Create your first proceeding to start organizing claims, pleadings, and evidence.</p>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
          Create proceeding
        </Button>
        <Typography.Paragraph type="secondary" style={{ marginTop: 16, fontSize: 12 }}>
          Or load invented demo data with <code>docker compose exec app python manage.py seed_demo</code>.
        </Typography.Paragraph>
        <ProceedingModal open={createOpen} onClose={() => setCreateOpen(false)} />
      </div>
    );
  }
  const remembered = rememberedProceeding();
  const code = list.find((p) => p.code === remembered)?.code ?? list[0].code;
  return <Navigate to={`/c/${code}`} replace />;
}

export function FullPageSpin() {
  return (
    <div style={{ height: "100%", display: "grid", placeItems: "center" }}>
      <Spin size="large" />
    </div>
  );
}
