import { ArrowLeftOutlined, BulbOutlined, FileTextOutlined, PlusOutlined, RobotOutlined, ScanOutlined } from "@caseorg/ui/icons";
import { api, type Proceeding, type ProceedingParty } from "@caseorg/api-client/api";
import { agentRunsUrl } from "@caseorg/core-web/features/ai/aiLinks";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Grid, Skeleton } from "antd";
import { useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAsMenu, useCaseDetailFromText } from "../case/details/useCaseDetailFromText";
import { useMenuKit } from "../claims/menuKit";
import { detectVersionParagraphs, getRegisterFamily, listVersionParagraphs, paragraphEdits } from "./api";
import "./courtLists.css";
import { AddParagraphForm } from "./paragraphs/AddParagraphForm";
import { AnswerForm } from "./paragraphs/AnswerForm";
import { answerTabs, pleadingOutline, tabRows } from "./paragraphs/answers";
import { LinkClaimForm, type ClaimMode } from "./paragraphs/LinkClaimForm";
import { ParagraphList } from "./paragraphs/ParagraphList";
import { ParagraphOutline } from "./paragraphs/ParagraphOutline";
import { ParagraphPanel } from "./paragraphs/ParagraphPanel";
import "./paragraphs/paragraphs.css";
import { allegationWords, amendedWord, visibleWords, type MarksView } from "./paragraphs/paragraphText";
import { addSelectionAsParagraph, type PdfSelection } from "./paragraphs/selectionToParagraph";
import { SuggestedMatches } from "./paragraphs/SuggestedMatches";
import { useParagraphEdits } from "./paragraphs/useParagraphEdits";
import { useSuggestions } from "./paragraphs/useSuggestions";
import { paragraphMenu } from "./registerMenus";
import type { RegisterFamilyDetail, RegisterVersion } from "./types";
import "./register.css";

/** Three readings of an amended pleading, as Word offers for tracked changes. */
const MARKS_VIEWS: { value: MarksView; label: string }[] = [
  { value: "shown", label: "Shown" },
  { value: "now", label: "Hidden (as it now stands)" },
  { value: "before", label: "Before the amendment" },
];

/** Court case → Documents → a pleading → Paragraphs and answers (?paragraphs=1), for its current version. */
export function PleadingParagraphsPage({ code, familyId }: { code: string; familyId: number }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const doc = useQuery({ queryKey: ["register-detail", code, familyId], queryFn: () => getRegisterFamily(code, familyId) });
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const parties = proceedings.data?.find((p) => p.code === code)?.parties;
  const version = doc.data?.versions.find((v) => v.is_current) ?? doc.data?.versions[0];
  const back = () => {
    const next = new URLSearchParams(params);
    next.delete("paragraphs");
    navigate({ pathname: documentsUrl(code, familyId), search: next.toString() });
  };
  const compact = Grid.useBreakpoint().sm === false;
  const lead = <Button className="para-documents" type="text" icon={<ArrowLeftOutlined aria-hidden />} onClick={back}
    aria-label="Documents" title="Documents">{compact ? null : "Documents"}</Button>;
  if (doc.data && version && parties) {
    return <Paragraphs key={version.id} code={code} family={doc.data} version={version} parties={parties} lead={lead} compact={compact} />;
  }
  const error = doc.error ?? proceedings.error;
  return (
    <Workspace id="pleading-paragraphs">
      <PageHeader lead={lead} title="Paragraphs and answers" sub={doc.data?.display_label} />
      {error ? <Alert className="court-pad" type="error" showIcon title={error.message} />
        : doc.data && !version ? <p className="court-note">This document has no version yet, so it has no paragraphs.</p>
          : <Skeleton active className="court-pad" />}
    </Workspace>
  );
}

function Paragraphs({ code, family, version, parties, lead, compact }: {
  code: string;
  family: RegisterFamilyDetail;
  version: RegisterVersion;
  parties: ProceedingParty[];
  lead: React.ReactNode;
  compact: boolean;
}) {
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const kit = useMenuKit();
  const [answer, setAnswer] = useState("");
  const [answersBy, setAnswersBy] = useState<number | null>(null);
  const [panel, setPanel] = useState("paragraph");
  const [reveal, setReveal] = useState(0);
  const [listRequest, setListRequest] = useState(0);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [ticked, setSelectedIds] = useState<number[]>([]);
  const [claimMode, setClaimMode] = useState<ClaimMode>("each");
  const [sourcePage, setSourcePage] = useState(1);
  const [addOpen, setAddOpen] = useState(false);
  const [marksView, setMarksView] = useState<MarksView>("shown");
  const [detecting, setDetecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = useRef<HTMLDivElement>(null);

  const paraQuery = useQuery({
    queryKey: ["register-paragraphs", code, family.id, version.id],
    queryFn: () => listVersionParagraphs(code, family.id, version.id),
  });
  const paragraphs = useMemo(() => paraQuery.data?.paragraphs ?? [], [paraQuery.data]);
  const selectable = useMemo(() => new Set(paragraphs.filter((p) => !!allegationWords(p)).map((p) => p.id)), [paragraphs]);
  const selectedIds = ticked.filter((id) => selectable.has(id));
  /** The PDF prints strike-outs or underlines, so there is more than one way to read it. */
  const amended = useMemo(
    () => paragraphs.some((p) => amendedWord(p) || p.marks?.struck.length || p.marks?.underlined.length),
    [paragraphs],
  );
  const edits = useParagraphEdits(code, family.id, version.id);
  const useAs = useCaseDetailFromText(code);

  /** Leave every ticked paragraph out of the pleading's content (a title page, a backsheet). */
  async function leaveOutTicked() {
    for (const id of selectedIds) {
      if (!(await edits.send(paragraphEdits.patch(id, { left_out: true }), { preview: false }))) return;
    }
    message.success(`${selectedIds.length === 1 ? "1 paragraph" : `${selectedIds.length} paragraphs`} left out: kept here, but not searched or counted.`);
    setSelectedIds([]);
  }
  const suggest = useSuggestions(code, family, version, setError);
  // The count and the tabs are for one answering party at a time.
  const answers = paraQuery.data?.answers ?? null;
  const party = answers?.parties.find((x) => x.party_id === answersBy) ?? answers?.parties[0] ?? null;
  const partyId = party?.party_id ?? null;
  const tabs = useMemo(() => answerTabs(paragraphs, partyId), [paragraphs, partyId]);
  const outline = useMemo(() => pleadingOutline(paragraphs), [paragraphs]);
  const visible = useMemo(() => tabRows(paragraphs, answer, partyId), [paragraphs, answer, partyId]);
  const active = paragraphs.find((p) => p.id === activeId && visible.has(p.id)) ?? paragraphs.find((p) => visible.has(p.id)) ?? null;
  const evidence = version.evidence;

  const openPanel = (tab: string) => {
    setPanel(tab);
    setReveal((n) => n + 1);
  };
  const showPage = (page: number) => {
    setSourcePage(page);
    openPanel("page");
  };
  /** The chosen paragraph; with the Page tab open, its page comes with it. */
  const choose = (id: number) => {
    setActiveId(id);
    const page = paragraphs.find((p) => p.id === id)?.page;
    if (page && panel === "page") setSourcePage(page);
  };
  /** Open a form for the ticked paragraphs, or for the chosen one when none is ticked. */
  const openForm = (tab: string) => {
    if (!selectedIds.length && active && selectable.has(active.id)) setSelectedIds([active.id]);
    openPanel(tab);
  };
  /** Tick only this paragraph and open a form for it (from the paragraph's menu). */
  const onlyThen = (id: number, tab: string, mode?: ClaimMode) => {
    setSelectedIds([id]);
    if (mode) setClaimMode(mode);
    openPanel(tab);
  };
  const goTo = (id: number) => {
    setListRequest((n) => n + 1);
    if (!visible.has(id)) setAnswer("");
    choose(id);
    requestAnimationFrame(() =>
      list.current?.querySelector(`[data-para-id="${id}"]`)?.scrollIntoView({ block: "start" }));
  };

  async function handleDetect() {
    setError(null);
    setDetecting(true);
    try {
      const res = await detectVersionParagraphs(code, family.id, version.id);
      queryClient.setQueryData(["register-paragraphs", code, family.id, version.id], res);
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      void queryClient.invalidateQueries({ queryKey: ["pleadings", code] });
      message.success(
        res.created
          ? `Added ${res.created} paragraph${res.created === 1 ? "" : "s"}${res.skipped ? ` (${res.skipped} already recorded)` : ""}. Check them against the PDF.`
          : `No new paragraphs: all ${res.detected} found are already recorded.`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDetecting(false);
    }
  }

  // "Add as paragraph" on a PDF selection: placed by where it sits in the PDF, numbered automatically.
  // A printed label at the start ("9.", "(c)") is read off and kept as the printed number.
  async function addFromSelection(sel: PdfSelection) {
    const note = await addSelectionAsParagraph(paragraphs, sel, (call) => edits.send(call));
    if (note) (note.ok ? message.success : message.info)(note.text);
  }

  async function handleAddParagraph(body: Record<string, unknown>): Promise<boolean> {
    const res = await edits.send(paragraphEdits.add(body), { done: "Paragraph added." });
    if (res) setAddOpen(false);
    return !!res;
  }

  function checkWithAi() {
    // No label, title or version in the prompt or URL: the agent's destination has not been checked yet.
    const prompt =
      "Review the pleading I name below: " +
      `check the extracted text and numbered paragraphs across all pages, ` +
      `flag any missing or mis-numbered paragraphs, and summarize the key material facts and claims with page citations.`;
    navigate(agentRunsUrl(code, { prompt }));
  }

  const findLabel = paragraphs.length === 0 ? "Find paragraphs in the document" : "Find missing paragraphs";
  const findButton = (
    <Button type="primary" icon={<ScanOutlined aria-hidden />} loading={detecting} onClick={handleDetect}>{findLabel}</Button>
  );

  return (
    <Workspace
      id="pleading-paragraphs"
      left={paragraphs.length ? {
        title: "In this pleading",
        content: <ParagraphOutline outline={outline} activeId={active?.id ?? null} party={party}
          unit={answers?.unit ?? ""} total={answers?.total ?? 0} onGo={goTo} />,
      } : undefined}
      right={{
        label: "Paragraph details",
        activeTab: panel,
        onTabChange: setPanel,
        tabs: [
          {
            key: "paragraph", label: "Paragraph",
            children: active ? (
              <ParagraphPanel code={code} p={active} view={marksView} onPage={showPage} onAnswer={() => onlyThen(active.id, "answer")}
                onLink={() => onlyThen(active.id, "allegations")} />
            ) : <p className="court-note">Choose a paragraph to see its answers and claims.</p>,
          },
          {
            key: "allegations", label: "Claims",
            children: <LinkClaimForm code={code} family={family} versionId={version.id} paragraphs={paragraphs}
              selectedIds={selectedIds} claimMode={claimMode} setClaimMode={setClaimMode} onDone={() => setSelectedIds([])} />,
          },
          {
            key: "answer", label: "Answer",
            children: <AnswerForm code={code} familyId={family.id} versionId={version.id} parties={parties}
              selectedIds={selectedIds} onDone={() => setSelectedIds([])} />,
          },
          {
            key: "page", label: "Page",
            children: evidence?.label && evidence.version ? (
              <SourceViewer code={code} label={evidence.label} version={evidence.version} kind={evidence.kind ?? "pdf"}
                page={sourcePage} onPageChange={setSourcePage}
                selectionAction={{
                  label: "Add as paragraph", icon: <PlusOutlined />, onSelect: addFromSelection,
                  more: useAsMenu(useAs),
                }} />
            ) : (
              <p className="court-note">
                No digital file is attached to this version (paper-only record). You can still record paragraphs and link them to claims.
              </p>
            ),
          },
        ],
      }}
      reveal={{ right: reveal, centre: JSON.stringify([version.id, listRequest, answer, suggest.loading, addOpen]) }}
      limits={{ left: { def: 216, min: 180, max: 340 }, right: { def: 348, min: 300, max: 900 } }}
    >
      <PageHeader lead={lead} title="Paragraphs and answers" sub={`${family.display_label} · version ${version.version_number}`}
        actions={<>
          <Button icon={<BulbOutlined aria-hidden />} loading={suggest.loading} disabled={suggest.applyingKey !== null} onClick={suggest.find}
            aria-label="Suggest matches" title="Compare the wording on this computer">{compact ? "Suggest" : "Suggest matches"}</Button>
          <Button type="primary" disabled={!selectedIds.length && (!active || !selectable.has(active.id))} aria-label="Record an answer"
            onClick={() => openForm("answer")}>{compact ? "Answer" : "Record an answer"}</Button>
          <MoreMenu label="More actions for this pleading" items={[
            { key: "page", label: "Show page", icon: <FileTextOutlined />, onSelect: () => openPanel("page") },
            ...(evidence?.label ? [{ key: "find", label: findLabel, icon: <ScanOutlined />, disabled: detecting, onSelect: () => void handleDetect() }] : []),
            { key: "add", label: "Add a paragraph by hand", icon: <PlusOutlined />, onSelect: () => setAddOpen(true) },
            ...(evidence?.label ? [{ key: "ai", label: "Check with AI", icon: <RobotOutlined />, onSelect: checkWithAi }] : []),
          ]} />
        </>} />
      <PageTabs>
        <ViewTabs compact={compact} label="Paragraphs by answer" controls="pleading-paragraphs-list" active={answer} onSelect={setAnswer}
          tabs={tabs.map((t) => ({ ...t, count: paraQuery.data ? t.count : undefined }))}
          trailing={<>
            {amended && (
              <PickMenu label="Changes" value={marksView} onChange={(v) => setMarksView(v as MarksView)} options={MARKS_VIEWS} />
            )}
            {answers && answers.parties.length > 1 && (
              <PickMenu label="Answers by" value={String(partyId)} onChange={(id) => setAnswersBy(Number(id))}
                options={answers.parties.map((x) => ({ value: String(x.party_id), label: x.name }))} />
            )}
          </>} />
      </PageTabs>
      <div className="court-page">
        {error && <Alert type="error" showIcon title={error} closable={{ onClose: () => setError(null) }} />}
        {suggest.open && (
          <SuggestedMatches suggestions={suggest.suggestions} version={version.version_number}
            parties={parties} applyingKey={suggest.applyingKey} onEdit={suggest.edit}
            onApply={suggest.apply} onDismiss={suggest.dismiss} onClose={suggest.close} />
        )}
        <div className="para-list" id="pleading-paragraphs-list" ref={list} role="region" aria-label="Paragraphs">
          {addOpen && (
            <AddParagraphForm paragraphs={paragraphs} busy={edits.busy} onAdd={handleAddParagraph} onClose={() => setAddOpen(false)} />
          )}
          {paraQuery.isPending ? <Skeleton active className="court-pad" /> : paraQuery.isError ? (
            <Alert className="court-pad" type="error" showIcon title={paraQuery.error.message} />
          ) : paragraphs.length === 0 ? (
            <EmptyState title="No paragraphs recorded yet" actions={<>
              {evidence?.label && findButton}
              <Button icon={<PlusOutlined aria-hidden />} onClick={() => setAddOpen(true)}>Add by hand</Button>
            </>}>
              {evidence?.label ? "Find them in the document, or select wording on the Page tab and choose Add as paragraph." : "Add them by hand."}
            </EmptyState>
          ) : visible.size === 0 ? (
            <EmptyState title="No paragraphs with this answer" actions={<Button onClick={() => setAnswer("")}>Show all</Button>} />
          ) : (
            <ParagraphList code={code} paragraphs={paragraphs} visible={visible} activeId={active?.id ?? null} onActive={choose}
              onOpen={(id) => {
                choose(id);
                openPanel(panel === "page" ? "page" : "paragraph");
              }}
              styles={paraQuery.data.paragraph_styles ?? {}} selectedIds={selectedIds} setSelectedIds={setSelectedIds} showPage={showPage}
              send={edits.send}
              view={marksView}
              baseMenu={(p) => paragraphMenu(kit, code, navigate, family.display_label, p, {
                showPage, usable: selectable.has(p.id), wording: visibleWords(p, marksView),
                linkClaim: () => onlyThen(p.id, "allegations"),
                recordResponse: () => onlyThen(p.id, "answer"),
              })} />
          )}
          {selectedIds.length > 0 && (
            <div className="bulk-bar" role="group" aria-label="Ticked paragraphs">
              <span className="num">{selectedIds.length} selected</span>
              <Button size="small" onClick={() => openPanel("allegations")}>Create allegations</Button>
              <Button size="small" onClick={() => openPanel("answer")}>Record an answer</Button>
              <Button size="small" onClick={() => void leaveOutTicked()}>Leave out</Button>
              <Button size="small" onClick={() => setSelectedIds([])}>Clear</Button>
            </div>
          )}
        </div>
      </div>
    </Workspace>
  );
}
