import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { languageList } from "../chats/languages/words";
import { MailAccountsModal } from "../correspondence/MailAccountsModal";
import { AccountCentre } from "./AccountSection";
import { ActivityCentre, ActivityHow } from "./ActivitySection";
import { AgentRuntimeCentre, useAgentRuntimeOverview } from "./AgentRuntimeSection";
import { AiProvidersCentre, useAiProfiles } from "./AiProvidersSection";
import { BackupsCentre } from "./BackupsSection";
import { ChatLanguagesCentre, useChatLanguageSetting } from "./ChatLanguagesSection";
import { CorrespondenceReceiptCentre, useCorrespondenceReceiptSettings } from "./CorrespondenceReceiptSection";
import { DemoDataCentre } from "./DemoDataSection";
import { DiagnosticsCentre, DiagnosticsHow, diagnosticsLine, useDiagnostics } from "./DiagnosticsSection";
import { McpTokensCentre, useMcpTokens } from "./McpTokensSection";
import { MeaningSearchCentre } from "./MeaningSearchCentre";
import { NumberingCentre } from "./NumberingSection";
import { sectionName, SettingsNav } from "./SettingsNav";
import { SectionHead } from "./SettingsParts";
import type { AccountInfo, AppMeta, BackupsOverview, DemoDataStatus, SectionKey } from "./settingsTypes";
import { isDesktopApp } from "./desktopBridge";
import { ShareCentre, useShareStatus } from "./ShareSection";
import { HOST_ONLY, offersSection, sectionHere, STATE } from "./shareWords";
import { SpeechModelsCentre, useSpeechModels } from "./SpeechModelsSection";
import { StorageCentre, useStorageOverview } from "./StorageSection";
import { pillLabel } from "./sync";
import { useSyncStatus } from "./syncApi";
import { SyncCentre } from "./SyncSection";
import { UpdatesCentre, type UpdatesStatusData } from "./UpdatesSection";
import { useSharedWindow } from "./useSharedWindow";
import "./settings.css";
import "./settingsForms.css";

const plural = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

/*
 * Application settings: /settings?section=… (and /settings/:section). Not tied to one case.
 * Left: the sections with their state. Centre: the open section. Longer explanations open from "How this works".
 */
export function SettingsPage() {
  const { section: pathSection } = useParams<{ section?: string }>();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const shared = useSharedWindow();
  const here = { desktop: isDesktopApp(), shared };
  const section = sectionHere(params.get("section") ?? pathSection, here);
  const own = !shared; // a window that shows another computer's app is refused most settings: do not ask for them

  const meta = useQuery({ queryKey: ["app-meta"], queryFn: () => api<AppMeta>("meta") });
  const account = useQuery({ queryKey: ["settings-account"], queryFn: () => api<AccountInfo>("settings/account"), enabled: own });
  const demo = useQuery({ queryKey: ["demo-data-status"], queryFn: () => api<DemoDataStatus>("settings/demo-data"), enabled: own });
  const backups = useQuery({ queryKey: ["settings-backups"], queryFn: () => api<BackupsOverview>("settings/backups"), enabled: own });
  const updates = useQuery({ queryKey: ["settings-updates"], queryFn: () => api<UpdatesStatusData>("settings/updates"), enabled: own });
  const syncStatus = useSyncStatus();
  const receipt = useCorrespondenceReceiptSettings();
  const aiProfiles = useAiProfiles(own);
  const mcpTokens = useMcpTokens(own);
  const agents = useAgentRuntimeOverview(own);
  const storage = useStorageOverview(own);
  const speech = useSpeechModels(own);
  const languages = useChatLanguageSetting(own);
  const diagnosing = section === "diagnostics" || section === "activity";
  const diagnostics = useDiagnostics(diagnosing && own);
  const share = useShareStatus(false);

  function select(next: SectionKey) {
    if (pathSection) navigate(`/settings?section=${next}`);
    else setParams({ section: next }, { replace: false });
  }

  const states: Partial<Record<SectionKey, ReactNode>> = {
    account: account.data?.username,
    backups: backups.data && (backups.data.schedule.enabled ? "Automatic" : "Manual"),
    storage: storage.data && plural(storage.data.drives.length, "drive"),
    sync: syncStatus.data?.peer ? (syncStatus.data.peer.pause ? "Sync paused" : pillLabel(syncStatus.data.peer.status)) : undefined,
    share: share.data && STATE[share.data.state].word,
    general: own && updates.data?.newer ? <StatusChip tone="info">Update</StatusChip> : meta.data && `v${meta.data.version}`,
    "ai-providers": aiProfiles.data && `${aiProfiles.data.filter((p) => p.enabled).length} enabled`,
    "mcp-tokens": mcpTokens.data && `${mcpTokens.data.filter((t) => t.active).length} active`,
    speech: speech.data && (speech.data.default ?? "No model"),
    "chat-languages": languages.data &&
      (languages.data.in_use.length > 2 ? `${languages.data.in_use.length} chosen` : languageList(languages.data.in_use)),
    numbering: "EV · CD · COR",
    "correspondence-receipt": receipt.data?.cutoff_time,
    "demo-data": demo.data && (demo.data.has_demo_data ? plural(demo.data.synthetic_proceedings.length, "case") : "None"),
  };

  /** Diagnostics and the activity log share one heading and one row of tabs; each keeps its own address. */
  const logHead = (
    <>
      <SectionHead
        title="Diagnostics and activity log"
        lead={section === "activity" ? "Who did what, newest first. Records are only ever added." : diagnosticsLine(diagnostics.data)}
        how={section === "activity" ? <ActivityHow /> : <DiagnosticsHow />}
      />
      <div className="set-tabs">
        <ViewTabs
          label="Diagnostics and activity log"
          active={section}
          onSelect={(key) => select(key as SectionKey)}
          tabs={[
            { key: "diagnostics", label: "Diagnostics", count: null },
            { key: "activity", label: "Activity log", count: null },
          ]}
        />
      </div>
    </>
  );

  const body: Record<SectionKey, () => ReactNode> = {
    account: () => <AccountCentre account={account.data} isPending={account.isPending} />,
    backups: () => <BackupsCentre data={backups.data} isPending={backups.isPending} />,
    storage: () => <StorageCentre data={storage.data} isPending={storage.isPending} />,
    sync: () => <SyncCentre />,
    share: () => <ShareCentre />,
    general: () => (
      <UpdatesCentre meta={meta.data} metaPending={meta.isPending} updates={updates.data} updatesPending={updates.isPending} />
    ),
    "ai-providers": () => <AiProvidersCentre data={aiProfiles.data} isPending={aiProfiles.isPending} error={aiProfiles.error} />,
    "ai-agents": () => <AgentRuntimeCentre data={agents.data} isPending={agents.isPending} />,
    "mcp-tokens": () => <McpTokensCentre data={mcpTokens.data} isPending={mcpTokens.isPending} error={mcpTokens.error} />,
    speech: () => <SpeechModelsCentre data={speech.data} isPending={speech.isPending} error={speech.error} />,
    "meaning-search": () => <MeaningSearchCentre />,
    "chat-languages": () => <ChatLanguagesCentre data={languages.data} isPending={languages.isPending} error={languages.error} />,
    numbering: () => <NumberingCentre />,
    "mail-accounts": () => (
      <>
        <SectionHead
          title="Mail accounts"
          lead="Collects mail from the folders you choose. Nothing is sent, moved or deleted in the mailbox."
        />
        <div className="set-gap"><MailAccountsModal code="" open inline onClose={() => undefined} /></div>
      </>
    ),
    "correspondence-receipt": () => (
      <CorrespondenceReceiptCentre data={receipt.data} isPending={receipt.isPending} error={receipt.error} />
    ),
    "demo-data": () => <DemoDataCentre data={demo.data} isPending={demo.isPending} />,
    diagnostics: () => <DiagnosticsCentre head={logHead} />,
    activity: () => <ActivityCentre head={logHead} />,
  };

  return (
    <>
      <PageHeader title="Settings" />
      <Workspace
        id="settings"
        left={{ title: "Settings", content: <SettingsNav section={section} states={states} offers={(key) => offersSection(key, here)} onSelect={select} /> }}
      >
        <div className="settings-scroll">
          <div key={diagnosing ? "log" : section} className={diagnosing ? "set-page set-page--wide" : "set-page"}>
            {offersSection(section, here) ? body[section]() : <SectionHead title={sectionName(section)} lead={HOST_ONLY} />}
          </div>
        </div>
      </Workspace>
    </>
  );
}
