import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Spin } from "antd";
import { useState } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { AiPage } from "@caseorg/core-web/features/ai/AiPage";
import { AnalyzeSelected, DocumentsPage } from "@caseorg/legal-web/features/analysis/documents/DocumentsPage";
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
import { ArchivePage } from "@caseorg/core-web/features/evidence/ArchivePage";
import { CapturePage } from "@caseorg/core-web/features/capture/CapturePage";
import { ChatsPage } from "@caseorg/core-web/features/chats/ChatsPage";
import { ChatTimelinePage } from "@caseorg/core-web/features/chats/timeline/ChatTimelinePage";
import { ComparePage } from "@caseorg/core-web/features/chats/compare/ComparePage";
import { ClaimsWorkbench } from "@caseorg/legal-web/features/claims/ClaimsWorkbench";
import { DeletedCases } from "@caseorg/legal-web/features/case/CaseTrash";
import { CourtChronologyPage } from "@caseorg/legal-web/features/register/CourtChronologyPage";
import { DocumentRegisterPage } from "@caseorg/legal-web/features/register/DocumentRegisterPage";
import { useReaderParagraphAction } from "@caseorg/legal-web/features/register/paragraphs/useReaderParagraphAction";
import { CorrespondenceExtensionProvider } from "@caseorg/core-web/features/correspondence/extension";
import { useCaseLetters } from "@caseorg/legal-web/features/correspondence/useCaseLetters";
import { useCalendarSendTo } from "@caseorg/legal-web/features/correspondence/useCalendarSendTo";
import { SendToExtensionProvider } from "@caseorg/core-web/features/correspondence/sendTo";
import { CorrespondencePage } from "@caseorg/core-web/features/correspondence/CorrespondencePage";
import { DraftsPage } from "@caseorg/core-web/features/drafts/DraftsPage";
import { EvidencePage } from "@caseorg/core-web/features/evidence/EvidencePage";
import { ImportProvider } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { HealthPage } from "@caseorg/core-web/features/health/HealthPage";
import { InboxPage } from "@caseorg/core-web/features/inbox/InboxPage";
import { LegislationPage } from "@caseorg/legal-web/features/legislation/LegislationPage";
import { PeoplePage } from "@caseorg/legal-web/features/people/PeoplePage";
import { ReaderPage } from "@caseorg/core-web/features/reader/ReaderPage";
import { ReaderSelectionActionProvider } from "@caseorg/core-web/features/reader/readerSelectionAction";
import { EvidenceAreasProvider } from "@caseorg/core-web/features/evidence/evidenceAreas";
import { useLegalEvidenceAreas } from "@caseorg/legal-web/features/register/useLegalEvidenceAreas";
import { SearchPage } from "@caseorg/core-web/features/search/SearchPage";
import { SettingsPage } from "@caseorg/core-web/features/settings/SettingsPage";
import { TasksPage } from "@caseorg/core-web/features/tasks/TasksPage";
import { proceedingDestination } from "./proceedingDestination";
import { AppHeader, rememberedProceeding, useActiveCode } from "@caseorg/ui/AppHeader";
import { StartCaseModal } from "@caseorg/ui/cases/StartCaseModal";
import { CasePage } from "@caseorg/legal-web/features/case/CasePage";
import { Rail } from "@caseorg/ui/shell/Rail";
import { api, ApiError, isTransient, type Proceeding, type Session } from "@caseorg/api-client/api";
import { ConnectionBanner } from "@caseorg/core-web/features/connection/ConnectionBanner";
import { LoginPage } from "@caseorg/ui/LoginPage";
import { SetupWizardPage } from "@caseorg/ui/SetupWizardPage";

/*
 * Route map (one owner per feature folder):
 *   /c/:code/case[/:section]            Case page: overview, court details, parties and people
 *   /c/:code[/claims/:localId]          claims workbench; reader opens via ?source=&v=&page=&anchor=
 *   /c/:code/read/:label?v=&page=&anchor=   full-width source reader (search/binder hits land here)
 *   /c/:code/evidence[/:label]          evidence list + detail drawer
 *   /c/:code/drafts[/:draftId]          notes and drafts
 *   /c/:code/binders                    binder desk and paper lookup
 *   /c/:code/chronology                 case / claim / person timelines
 *   /c/:code/authorities                arguments and case-law pinpoints
 *   /c/:code/legislation                federal Acts and regulations (offline), notes and pins
 *   /c/:code/search?q=                  scoped search
 *   /correspondence/inbox               shared mail, Outlook folders and case assignment
 *   /c/:code/correspondence[/:label]     emails assigned to a case
 *   /c/:code/chats[/:label]?v=&msg=&gen=&q=&sender=   chat exports (WhatsApp, SMS …), one at a time
 *   /c/:code/chats/timeline?sources=&at=&msg=&group=&gap=&tz=&view=   several chats side by side
 *   /c/:code/chats/compare?a=&b=&offset=&tolerance=   your export and their copy of one conversation
 *   /capture[?p=CODE]#u=&t=&s=          "Send to Case Organizer" (the browser button's landing page)
 *   /people?person=&q=&case=&role=&side=&kind=   people across cases: roles and appearances in the evidence
 *   /inbox                              evidence inbox (not tied to one proceeding)
 *   /health                             system health
 */
export function App() {
  const session = useQuery({ queryKey: ["session"], queryFn: () => api<Session>("auth/session") });

  if (session.isPending)
    return (
      <>
        <ConnectionBanner />
        <FullPageSpin />
      </>
    );
  if (!session.data && session.error instanceof ApiError && isTransient(session.error.status, session.error.data)) {
    // The server is restarting: wait here (the banner polls and retries), never the sign-in page.
    return (
      <>
        <ConnectionBanner />
        <FullPageSpin />
      </>
    );
  }
  if (!session.data && session.isError) {
    // Any other failure to check the sign-in: say so plainly and offer to try again; never the sign-in page.
    return (
      <div style={{ maxWidth: 440, margin: "15vh auto", padding: "0 16px" }}>
        <h2 style={{ fontSize: 18 }}>Cortex Case couldn't open</h2>
        <p>{session.error.message}</p>
        <Button type="primary" onClick={() => void session.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!session.data?.authenticated) {
    return session.data?.needs_setup ? <SetupWizardPage /> : <LoginPage />;
  }

  return (
    <ImportProvider>
      <Frame username={session.data.username ?? ""}>
          <Routes>
            <Route path="/" element={<HomeRedirect />} />
            <Route path="/c/:code" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/case" element={<CasePage />} />
            <Route path="/c/:code/case/:section" element={<CasePage />} />
            <Route path="/c/:code/documents" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/documents/:familyId" element={<DocumentRegisterPage />} />
            <Route path="/c/:code/claims" element={<ClaimsWorkbench />} />
            <Route path="/c/:code/claims/:localId" element={<ClaimsWorkbench />} />
            <Route path="/c/:code/applications" element={<ApplicationsPage />} />
            <Route path="/c/:code/applications/:appId" element={<ApplicationsPage />} />
            <Route
              path="/c/:code/read/:label"
              element={
                <ReaderSelectionActionProvider use={useReaderParagraphAction}>
                  <ReaderPage />
                </ReaderSelectionActionProvider>
              }
            />
            <Route path="/c/:code/evidence" element={<LegalEvidencePage username={session.data.username} />} />
            <Route path="/c/:code/evidence/:label" element={<LegalEvidencePage username={session.data.username} />} />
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
              <Route path="documents" element={<DocumentsPage />} />
              <Route path="suggestions" element={<SuggestionsPage />} />
              <Route path="exports" element={<ExportsPage />} />
              <Route path="storyline" element={<StorylinePage />} />
            </Route>
            <Route path="/c/:code/search" element={<SearchPage />} />
            <Route path="/c/:code/tasks" element={<TasksPage />} />
            <Route path="/c/:code/ai" element={<AiPage />} />
            {/* Letters written in the app are part of the case's one Correspondence screen. */}
            <Route path="/c/:code/letters" element={<LettersRedirect />} />
            <Route path="/c/:code/letters/:entryId" element={<LettersRedirect />} />
            <Route path="/c/:code/correspondence" element={<LegalCorrespondencePage />} />
            <Route path="/c/:code/correspondence/:label" element={<LegalCorrespondencePage />} />
            <Route path="/c/:code/chats" element={<ChatsPage restrictedLabel="Attorney–client privilege" />} />
            <Route path="/c/:code/chats/timeline" element={<ChatTimelinePage />} />
            <Route path="/c/:code/chats/compare" element={<ComparePage />} />
            <Route path="/c/:code/chats/:label" element={<ChatsPage restrictedLabel="Attorney–client privilege" />} />
            <Route path="/archive-page" element={<ArchivePage />} />
            <Route path="/capture" element={<CapturePage />} />
            <Route path="/c/:code/people" element={<PeoplePage />} />
            <Route path="/people" element={<PeoplePage />} />
            <Route path="/c/:code/inbox" element={<InboxPage />} />
            <Route path="/inbox" element={<InboxPage />} />
            <Route path="/correspondence/inbox" element={<InboxPage key={`mail-${session.data.username ?? ""}`} correspondence username={session.data.username} />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/settings/:section" element={<SettingsPage />} />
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
      <ConnectionBanner />
      <AppHeader username={username} proceedingDestination={proceedingDestination} />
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
        <h2>No cases yet</h2>
        <p>Start a case with just a name. Court details, parties, claims and evidence can all be added afterwards.</p>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
          Start case
        </Button>
        <StartCaseModal open={createOpen} onClose={() => setCreateOpen(false)} />
        <div style={{ marginTop: 32 }}>
          <DeletedCases hideWhenEmpty />
        </div>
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

/** The case's Correspondence: its mail and letters, with the letters written in the app (New letter, Templates). */
function LegalCorrespondencePage() {
  return (
    <CorrespondenceExtensionProvider use={useCaseLetters}>
      <SendToExtensionProvider use={useCalendarSendTo}>
        <CorrespondencePage />
      </SendToExtensionProvider>
    </CorrespondenceExtensionProvider>
  );
}

/** Old /letters links open the same letter on the case's Correspondence screen. */
function LettersRedirect() {
  const { code = "", entryId } = useParams();
  return <Navigate to={`/c/${code}/correspondence${entryId ? `/letter-${entryId}` : ""}`} replace />;
}

/** Evidence, with the legal case's other areas (Court documents, Correspondence) under "Move to". */
function LegalEvidencePage({ username }: { username?: string }) {
  return (
    <EvidenceAreasProvider use={useLegalEvidenceAreas}>
      <EvidencePage username={username} selectionAction={(code, rows) => <AnalyzeSelected code={code} rows={rows} />} />
    </EvidenceAreasProvider>
  );
}
