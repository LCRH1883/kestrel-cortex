import { ListPreferences } from "./ListPreferences";
import { CaseGuard } from "./CaseGuard";
import { AiIcon, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Spin } from "antd";
import { lazy, Suspense, useCallback, useMemo, useRef, useState, type RefObject } from "react";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { AnalyzeSelected, DocumentsPage } from "@caseorg/legal-web/features/analysis/documents/DocumentsPage";
import { AnalysisLayout } from "@caseorg/legal-web/features/analysis/AnalysisLayout";
import { SuggestionsInboxPage } from "@caseorg/legal-web/features/suggestions/SuggestionsInboxPage";
import { useInboxCounts } from "@caseorg/legal-web/features/suggestions/useInboxCounts";
import { useReaderParagraphAction } from "@caseorg/legal-web/features/register/paragraphs/useReaderParagraphAction";
import { CorrespondenceExtensionProvider } from "@caseorg/core-web/features/correspondence/extension";
import { useCaseLetters } from "@caseorg/legal-web/features/correspondence/useCaseLetters";
import { useCalendarSendTo } from "@caseorg/legal-web/features/correspondence/useCalendarSendTo";
import { CorrespondenceDeadlineJobs } from "@caseorg/legal-web/features/calendar/FindDeadlines";
import { DraftNoticeProvider } from "@caseorg/core-web/features/drafts/draftNotice";
import { MemoNotice } from "@caseorg/legal-web/features/authorities/memo/MemoNotice";
import { DraftEditJobs } from "@caseorg/legal-web/features/drafts/DraftEditJobs";
import { SendToExtensionProvider } from "@caseorg/core-web/features/correspondence/sendTo";
import { guessLegalImportDestination } from "@caseorg/legal-web/features/register/guessLegalImportDestination";
import { ImportProvider } from "@caseorg/core-web/features/evidence/ImportDrawer";
import { ReaderSelectionActionProvider } from "@caseorg/core-web/features/reader/readerSelectionAction";
import { PassageToolProvider } from "@caseorg/core-web/features/reader/PassageToolProvider";
import { PropositionFromPassage } from "@caseorg/legal-web/features/analysis/matrix/PropositionFromPassage";
import { EvidenceAreasProvider } from "@caseorg/core-web/features/evidence/evidenceAreas";
import { EvidenceExtrasProvider } from "@caseorg/core-web/features/evidence/evidenceExtras";
import { AdmissibilitySection } from "@caseorg/legal-web/features/production/AdmissibilitySection";
import { EvidenceProductionSection } from "@caseorg/legal-web/features/production/EvidenceProductionSection";
import { useLegalEvidenceAreas } from "@caseorg/legal-web/features/register/useLegalEvidenceAreas";
import { proceedingDestination } from "./proceedingDestination";
import { rememberedProceeding, SidebarAccount, SidebarSync, SidebarTop, useActiveCode } from "@caseorg/ui/AppHeader";
import { PageFrame } from "@caseorg/ui/shell/PageHeader";
import { RightPanelExtras, RightPanelRequest } from "@caseorg/ui/shell/Workspace";
import { LegalAiActivity as AiActivity } from "@caseorg/legal-web/features/analysis/suggestions/LegalAiActivity";
import { AiTab } from "@caseorg/core-web/features/ai/AiTab";
import { AiWaitingTray } from "@caseorg/legal-web/features/suggestions/AiWaitingTray";
import { AiHereProvider } from "@caseorg/core-web/features/ai/aiHere";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { FloatLayer } from "@caseorg/ui/popout/FloatWindow";
import { PopOutProvider } from "@caseorg/ui/popout/PopOutProvider";
import type { PopItem } from "@caseorg/ui/popout/popOut";
import { popUrl } from "@caseorg/ui/popout/popWindows";
import { PopWindow } from "@caseorg/ui/popout/PopWindow";
import { isDesktopApp, showMainWindow } from "@caseorg/core-web/features/settings/desktopBridge";
import { OpenAnotherLink } from "@caseorg/core-web/features/settings/OpenAnotherLink";
import { SharedWindowLine } from "@caseorg/core-web/features/settings/SharedWindowLine";
import { useDownloadNotice } from "@caseorg/core-web/features/downloads/useDownloadNotice";
import { useSidebarSync } from "@caseorg/core-web/features/settings/syncApi";
import { closePopWindow, openPopWindow, POP_KINDS } from "./popKinds";
import { NoteWindowProvider } from "@caseorg/core-web/features/notes/NoteWindowProvider";
import { CommandBox } from "@caseorg/core-web/features/command/CommandBox";
import { KeyboardShortcuts } from "@caseorg/core-web/features/command/KeyboardShortcuts";
import { StartCaseModal } from "@caseorg/ui/cases/StartCaseModal";
import { Rail } from "@caseorg/ui/shell/Rail";
import { api, ApiError, isTransient, type Proceeding, type Session } from "@caseorg/api-client/api";
import { ConnectionBanner } from "@caseorg/core-web/features/connection/ConnectionBanner";
import { LoginPage } from "@caseorg/ui/LoginPage";
import { useHeldSession } from "@caseorg/ui/session/heldSession";
import { SessionGuard } from "@caseorg/ui/session/SessionGuard";
import { SetupWizardPage } from "@caseorg/ui/SetupWizardPage";

const AgentRunsPage = lazy(() => import("@caseorg/core-web/features/ai/AgentRunsPage").then((m) => ({ default: m.AgentRunsPage })));
const OldAiScreen = lazy(() => import("@caseorg/core-web/features/ai/AgentRunsPage").then((m) => ({ default: m.OldAiScreen })));
const EvidenceEmailPage = lazy(() => import("@caseorg/core-web/features/evidence/EvidenceEmailPage").then((m) => ({ default: m.EvidenceEmailPage })));
const AnalysisPage = lazy(() => import("@caseorg/legal-web/features/analysis/AnalysisPage").then((m) => ({ default: m.AnalysisPage })));
const StatementComparisonsPage = lazy(() => import("@caseorg/legal-web/features/analysis/comparisons/Comparisons").then((m) => ({ default: m.StatementComparisonsPage })));
const IncidentSourceChainsPage = lazy(() => import("@caseorg/legal-web/features/analysis/comparisons/Comparisons").then((m) => ({ default: m.IncidentSourceChainsPage })));
const IncidentsPage = lazy(() => import("@caseorg/legal-web/features/analysis/incidents/IncidentsPage").then((m) => ({ default: m.IncidentsPage })));
const ExportsPage = lazy(() => import("@caseorg/legal-web/features/analysis/exports/ExportsPage").then((m) => ({ default: m.ExportsPage })));
const GapsPage = lazy(() => import("@caseorg/legal-web/features/analysis/gaps/GapsPage").then((m) => ({ default: m.GapsPage })));
const KeyEventsPage = lazy(() => import("@caseorg/legal-web/features/analysis/keyEvents/KeyEventsPage").then((m) => ({ default: m.KeyEventsPage })));
const MapPage = lazy(() => import("@caseorg/legal-web/features/analysis/map/MapPage").then((m) => ({ default: m.MapPage })));
const OverviewPage = lazy(() => import("@caseorg/legal-web/features/analysis/overview/OverviewPage").then((m) => ({ default: m.OverviewPage })));
const StorylinePage = lazy(() => import("@caseorg/legal-web/features/analysis/storyline/StorylinePage").then((m) => ({ default: m.StorylinePage })));
const SuggestionsPage = lazy(() => import("@caseorg/legal-web/features/analysis/suggestions/SuggestionsPage").then((m) => ({ default: m.SuggestionsPage })));
const ProofPage = lazy(() => import("@caseorg/legal-web/features/analysis/proof/ProofPage").then((m) => ({ default: m.ProofPage })));
const CompareTimelinesPage = lazy(() => import("@caseorg/legal-web/features/analysis/timeline/compare/CompareTimelinesPage").then((m) => ({ default: m.CompareTimelinesPage })));
const TimelinePage = lazy(() => import("@caseorg/legal-web/features/analysis/timeline/TimelinePage").then((m) => ({ default: m.TimelinePage })));
const ApplicationsPage = lazy(() => import("@caseorg/legal-web/features/applications/ApplicationsPage").then((m) => ({ default: m.ApplicationsPage })));
const AuthoritiesPage = lazy(() => import("@caseorg/legal-web/features/authorities/AuthoritiesPage").then((m) => ({ default: m.AuthoritiesPage })));
const BinderDeskPage = lazy(() => import("@caseorg/legal-web/features/binders/BinderDeskPage").then((m) => ({ default: m.BinderDeskPage })));
const ArchivePage = lazy(() => import("@caseorg/core-web/features/evidence/ArchivePage").then((m) => ({ default: m.ArchivePage })));
const CapturePage = lazy(() => import("@caseorg/core-web/features/capture/CapturePage").then((m) => ({ default: m.CapturePage })));
const TranscriptsPage = lazy(() => import("@caseorg/legal-web/features/transcripts/TranscriptsPage").then((m) => ({ default: m.TranscriptsPage })));
const ChatsPage = lazy(() => import("@caseorg/core-web/features/chats/ChatsPage").then((m) => ({ default: m.ChatsPage })));
const ChatTimelinePage = lazy(() => import("@caseorg/core-web/features/chats/timeline/ChatTimelinePage").then((m) => ({ default: m.ChatTimelinePage })));
const ComparePage = lazy(() => import("@caseorg/core-web/features/chats/compare/ComparePage").then((m) => ({ default: m.ComparePage })));
const ClaimsWorkbench = lazy(() => import("@caseorg/legal-web/features/claims/ClaimsWorkbench").then((m) => ({ default: m.ClaimsWorkbench })));
const DeletedCases = lazy(() => import("@caseorg/legal-web/features/case/CaseTrash").then((m) => ({ default: m.DeletedCases })));
const CourtChronologyPage = lazy(() => import("@caseorg/legal-web/features/register/CourtChronologyPage").then((m) => ({ default: m.CourtChronologyPage })));
const CourtTimelinePage = lazy(() => import("@caseorg/legal-web/features/register/CourtTimelinePage").then((m) => ({ default: m.CourtTimelinePage })));
const DocumentRegisterPage = lazy(() => import("@caseorg/legal-web/features/register/DocumentRegisterPage").then((m) => ({ default: m.DocumentRegisterPage })));
const DocumentChecksPage = lazy(() => import("@caseorg/legal-web/features/register/DocumentChecksPage").then((m) => ({ default: m.DocumentChecksPage })));
const ProductionsPage = lazy(() => import("@caseorg/legal-web/features/production/ProductionsPage").then((m) => ({ default: m.ProductionsPage })));
const CorrespondencePage = lazy(() => import("@caseorg/core-web/features/correspondence/CorrespondencePage").then((m) => ({ default: m.CorrespondencePage })));
const DraftsPage = lazy(() => import("@caseorg/core-web/features/drafts/DraftsPage").then((m) => ({ default: m.DraftsPage })));
const NotesPage = lazy(() => import("@caseorg/core-web/features/notes/NotesPage").then((m) => ({ default: m.NotesPage })));
const NotePage = lazy(() => import("@caseorg/core-web/features/notes/NotePage").then((m) => ({ default: m.NotePage })));
const EvidencePage = lazy(() => import("@caseorg/core-web/features/evidence/EvidencePage").then((m) => ({ default: m.EvidencePage })));
const HealthPage = lazy(() => import("@caseorg/core-web/features/health/HealthPage").then((m) => ({ default: m.HealthPage })));
const InboxPage = lazy(() => import("@caseorg/core-web/features/inbox/InboxPage").then((m) => ({ default: m.InboxPage })));
const LegislationPage = lazy(() => import("@caseorg/legal-web/features/legislation/LegislationPage").then((m) => ({ default: m.LegislationPage })));
const ThingsPage = lazy(() => import("@caseorg/core-web/features/things/ThingsPage").then((m) => ({ default: m.ThingsPage })));
const PeoplePage = lazy(() => import("@caseorg/legal-web/features/people/PeoplePage").then((m) => ({ default: m.PeoplePage })));
const PeopleTabs = lazy(() => import("@caseorg/legal-web/features/people/PeopleTabs").then((m) => ({ default: m.PeopleTabs })));
const ReaderPage = lazy(() => import("@caseorg/core-web/features/reader/ReaderPage").then((m) => ({ default: m.ReaderPage })));
const SearchPage = lazy(() => import("@caseorg/core-web/features/search/SearchPage").then((m) => ({ default: m.SearchPage })));
const SettingsPage = lazy(() => import("@caseorg/core-web/features/settings/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const TasksPage = lazy(() => import("@caseorg/core-web/features/tasks/TasksPage").then((m) => ({ default: m.TasksPage })));
const CasePage = lazy(() => import("@caseorg/legal-web/features/case/CasePage").then((m) => ({ default: m.CasePage })));

/** The sidebar's sync line. Its own component, so a new state redraws only this line. */
function SyncLine(a: { collapsed: boolean }) {
  return <SidebarSync {...a} state={useSidebarSync()} />;
}

/*
 * Route map (one owner per feature folder):
 *   /c/:code                            opens the case on its Overview (/c/:code/case)
 *   /c/:code/case[/:section]            Overview: Home (next steps), and the case details
 *   /c/:code/suggestions?show=&from=&sel=   Inbox → AI suggestions: every source, one list
 *   /c/:code/document-checks            Court case → Document checks: follow-ups court documents raise
 *   /c/:code/productions                Court case → Productions: numbered sets of documents for the other side
 *   /c/:code/agents?run=&prompt=        agent runs (the old /c/:code/ai?tab=… addresses redirect)
 *   /c/:code/documents[/:familyId]      court documents (the register)
 *   /c/:code/claims[/:localId]          claims workbench; reader opens via ?source=&v=&page=&anchor=
 *   /c/:code/read/:label?v=&page=&anchor=   full-width source reader (search/binder hits land here)
 *   /c/:code/evidence-emails[/:label]   email evidence and selected message
 *   /c/:code/evidence[/:label]          evidence list + detail drawer
 *   /c/:code/notes[/:draftId]           Overview → Notes: every note, and one as a full page (?q=&view=&linked=)
 *   /c/:code/drafts[/:draftId]          Word drafts and drafted documents (a note's address here leads to Notes)
 *   /c/:code/binders                    binder desk and paper lookup
 *   /c/:code/chronology                 Chronology → List: what happened, from the evidence (?lane=court redirects)
 *   /c/:code/court-timeline             Court case → Court timeline: filings, service, hearings, orders
 *   /c/:code/authorities                arguments and case-law pinpoints
 *   /c/:code/legislation                federal Acts and regulations (offline), notes and pins
 *   /c/:code/search?q=                  scoped search
 *   /correspondence/inbox               shared mail, Outlook folders and case assignment
 *   /c/:code/correspondence[/:label]     emails assigned to a case
 *   /c/:code/chats[/:label]?v=&msg=&gen=&q=&sender=   chat exports (WhatsApp, SMS …), one at a time
 *   /c/:code/chats/timeline?sources=&at=&msg=&group=&gap=&tz=&view=   several chats side by side
 *   /c/:code/chats/compare?a=&b=&offset=&tolerance=   your export and their copy of one conversation
 *   /capture[?p=CODE]#u=&t=&s=          "Send to Cortex Case" (the browser button's landing page)
 *   /people?person=&q=&case=&role=&side=&kind=&tab=   people across cases: roles and appearances in the evidence
 *   /inbox                              evidence inbox (not tied to one proceeding)
 *   /health                             system health
 */
/** Once a separate window, always one: a link inside changes the address for a moment before the main window takes it. */
let POPPED = false;

export function App() {
  useDownloadNotice();
  const session = useQuery({ queryKey: ["session"], queryFn: () => api<Session>("auth/session") });
  // The session the screens belong to: kept when it ends, so SessionGuard can cover them instead of losing typing.
  const shown = useHeldSession(session.data);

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
  if (!shown?.authenticated) {
    return shown?.needs_setup ? <SetupWizardPage instead={<OpenAnotherLink />} /> : <LoginPage />;
  }

  // An item in a separate window (/pop/…): the same content and access rules, without the sidebar and pages.
  if (window.location.pathname.startsWith("/pop/") || POPPED) {
    POPPED = true;
    return (
      <ListPreferences key={shown.username} username={shown.username ?? ""}>
        <ConnectionBanner />
        <DraftNoticeProvider notice={MemoNotice}><PopWindow kinds={POP_KINDS} appName="Cortex Case" /></DraftNoticeProvider>
        <SessionGuard session={shown} signedOut={!session.data?.authenticated} />
      </ListPreferences>
    );
  }

  return (
    <ListPreferences key={shown.username} username={shown.username ?? ""}>
      <ImportProvider guessProductDestination={guessLegalImportDestination}>
        <EvidenceExtrasProvider details={EvidenceProductionSection} review={AdmissibilitySection}>
        <DraftNoticeProvider notice={MemoNotice}>
        <Frame username={shown.username ?? ""}>
          <Routes>
            <Route path="/" element={<HomeRedirect />} />
            <Route path="/c/:code" element={<CaseHomeRedirect />} />
            <Route path="/c/:code/case" element={<CasePage />} />
            <Route path="/c/:code/case/notes" element={<OldNotesRedirect />} />
            <Route path="/c/:code/notes" element={<NotesPage />} />
            <Route path="/c/:code/notes/:draftId" element={<NotePage />} />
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
            <Route path="/c/:code/evidence-emails" element={<EvidenceEmailPage />} />
            <Route path="/c/:code/evidence-emails/:label" element={<EvidenceEmailPage />} />
            <Route path="/c/:code/evidence" element={<LegalEvidencePage username={shown.username} />} />
            <Route path="/c/:code/evidence/:label" element={<LegalEvidencePage username={shown.username} />} />
            <Route path="/c/:code/drafts" element={<DraftsPage />} />
            {/* ✦ AI view on an open draft: Suggest edits (as tracked changes, after you accept them). */}
            <Route path="/c/:code/drafts/:draftId" element={<><DraftsPage /><DraftEditJobs /></>} />
            <Route path="/c/:code/binders" element={<BinderDeskPage />} />
            <Route path="/c/:code/chronology" element={<CourtChronologyPage />} />
            <Route path="/c/:code/court-timeline" element={<CourtTimelinePage />} />
            <Route path="/c/:code/authorities" element={<AuthoritiesPage />} />
            <Route path="/c/:code/legislation" element={<LegislationPage />} />
            <Route path="/c/:code/analysis" element={<AnalysisLayout />}>
              <Route index element={<Navigate to="matrix" replace />} />
              <Route path="matrix" element={<AnalysisPage />} />
              <Route path="map" element={<MapPage />} />
              <Route path="incidents" element={<IncidentsPage />} />
              <Route path="incidents/:localId" element={<IncidentsPage />} />
              <Route path="incidents/:localId/compare" element={<IncidentSourceChainsPage />} />
              <Route path="statement-comparisons" element={<StatementComparisonsPage />} />
              <Route path="timeline" element={<TimelinePage />} />
              <Route path="compare" element={<CompareTimelinesPage />} />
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
            {/* The AI screen is retired: AI works in context (✦ AI view, AI activity, Inbox); old links redirect. */}
            <Route path="/c/:code/ai" element={<OldAiScreen />} />
            <Route path="/c/:code/agents" element={<AgentRunsPage />} />
            <Route path="/c/:code/suggestions" element={<SuggestionsInboxPage />} />
            <Route path="/c/:code/document-checks" element={<DocumentChecksPage />} />
            <Route path="/c/:code/productions" element={<ProductionsPage />} />
            {/* Letters written in the app are part of the case's one Correspondence screen. */}
            <Route path="/c/:code/letters" element={<LettersRedirect />} />
            <Route path="/c/:code/letters/:entryId" element={<LettersRedirect />} />
            <Route path="/c/:code/correspondence" element={<LegalCorrespondencePage />} />
            <Route path="/c/:code/correspondence/:label" element={<LegalCorrespondencePage />} />
            <Route path="/c/:code/chats" element={<ChatsPage />} />
            <Route path="/c/:code/transcripts" element={<TranscriptsPage />} />
            <Route path="/c/:code/chats/timeline" element={<ChatTimelinePage />} />
            <Route path="/c/:code/chats/compare" element={<ComparePage />} />
            <Route path="/c/:code/chats/:label" element={<ChatsPage />} />
            <Route path="/archive-page" element={<ArchivePage />} />
            <Route path="/capture" element={<CapturePage />} />
            <Route path="/c/:code/people" element={<PeoplePage />} />
            <Route path="/c/:code/things" element={<ThingsPage tabs={<PeopleTabs active="things" />} />} />
            <Route path="/people" element={<PeoplePage />} />
            <Route path="/c/:code/inbox" element={<InboxPage />} />
            <Route path="/inbox" element={<InboxPage />} />
            <Route path="/correspondence/inbox" element={<InboxPage key={`mail-${shown.username ?? ""}`} correspondence username={shown.username} />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/settings/:section" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Frame>
        </DraftNoticeProvider>
        </EvidenceExtrasProvider>
      </ImportProvider>
      <SessionGuard session={shown} signedOut={!session.data?.authenticated} />
    </ListPreferences>
  );
}

/** The sidebar and the page (header row and main area) every screen renders into. */
function Frame({ username, children }: { username: string; children: React.ReactNode }) {
  const code = useActiveCode();
  const counts = useInboxCounts(code);
  // Inside a case, every screen's right panel offers the ✦ AI view (AI in context).
  const { pathname } = useLocation();
  const inCase = !!code && pathname.startsWith("/c/");
  // AI activity in the sidebar → Open answer: show the ✦ AI view with that answer.
  const [aiRequest, setAiRequest] = useState<{ key: string; seq: number; question?: number } | null>(null);
  const openAnswer = useCallback(
    (question: number) => setAiRequest((prev) => ({ key: "ai", seq: (prev?.seq ?? 0) + 1, question })),
    [],
  );
  // A screen's "✦ AI…" button beside its selection: show the ✦ AI view, which then asks about that selection.
  const openAi = useCallback(() => setAiRequest((prev) => ({ key: "ai", seq: (prev?.seq ?? 0) + 1 })), []);
  const extras = useMemo(
    () =>
      inCase && code
        ? [{ key: "ai", name: "AI", label: "AI", icon: <AiIcon />, popOut: { kind: "ai", code, id: "ask" }, children: <AiTab code={code} focus={aiRequest} waiting={<AiWaitingTray code={code} />} /> }]
        : [],
    [inCase, code, aiRequest],
  );
  return (
    <AiHereProvider open={openAi}>
    <FloatLayer>
    <PopOuts username={username}>
    <div className="app-frame">
      <ConnectionBanner />
      <KeyboardShortcuts />
      <Rail
        code={code}
        counts={counts}
        top={(a) => <SidebarTop {...a} proceedingDestination={proceedingDestination} search={(x) => <CommandBox {...x} />} />}
        status={(a) => <>
          {inCase && code ? <AiActivity {...a} key={code} code={code} onOpenAnswer={openAnswer} /> : null}
          <SyncLine {...a} />
          <SharedWindowLine {...a} username={username} />
        </>}
        account={(a) => <SidebarAccount {...a} username={username} />}
      />
      <RightPanelExtras.Provider value={extras}>
        <RightPanelRequest.Provider value={aiRequest}>
          <PageFrame>
            <CaseGuard>
              <PassageToolProvider createProposition={PropositionFromPassage}>
                <Suspense fallback={<FullPageSpin />}>{children}</Suspense>
              </PassageToolProvider>
            </CaseGuard>
          </PageFrame>
        </RightPanelRequest.Provider>
      </RightPanelExtras.Provider>
    </div>
    </PopOuts>
    </FloatLayer>
    </AiHereProvider>
  );
}

/** Notes and popped-out items: windows over the app, or separate ones. */
function PopOuts({ username, children }: { username: string; children: React.ReactNode }) {
  const bring = useRef<(item: PopItem) => boolean>(() => false);
  return (
    <PopOutProvider user={username} kinds={POP_KINDS} openWindow={openPopWindow}
      onBring={(item) => { closePopWindow(popUrl(item, "")); return bring.current(item); }}
      onGo={() => { if (isDesktopApp()) void showMainWindow().catch(() => undefined); }}>
      <NoteWindowProvider>
        <TakeNotesBack bring={bring} />
        {children}
      </NoteWindowProvider>
    </PopOutProvider>
  );
}

/** A note comes back to the note window rather than to a window of its own. */
function TakeNotesBack({ bring }: { bring: RefObject<(item: PopItem) => boolean> }) {
  const notes = useNoteWindow();
  bring.current = (item) => {
    if (item.kind !== "note" || !notes) return false;
    notes.openNote(item.code, Number(item.id));
    return true;
  };
  return null;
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
        {/* ✦ AI view: Find deadlines in the open email, or in the newest messages. */}
        <CorrespondenceDeadlineJobs />
      </SendToExtensionProvider>
    </CorrespondenceExtensionProvider>
  );
}

/** A case opens on its Overview. Old links to /c/:code (which showed the register) keep their query. */
function CaseHomeRedirect() {
  const { code = "" } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/c/${encodeURIComponent(code)}/case${search}`} replace />;
}

/** The single Case notes box became the list of notes. */
function OldNotesRedirect() {
  const { code = "" } = useParams();
  return <Navigate to={`/c/${encodeURIComponent(code)}/notes`} replace />;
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
