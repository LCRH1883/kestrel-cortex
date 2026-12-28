import { keepOpenRow } from "@caseorg/core-web/features/keepOpenRow";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ExportOutlined, FileSearchOutlined, PlusOutlined, SendOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import type { ArgumentRow } from "../claims/legalApi";
import "@caseorg/core-web/features/chronology/chronology.css";
import "./authorities.css";
import { ArgumentDetail, ArgumentsTable } from "./ArgumentsView";
import { AuthorityDetails } from "./AuthorityDetails";
import { AuthorityForm } from "./AuthorityForms";
import { AuthorityList } from "./AuthorityList";
import { CaseLawCentre } from "./CaseLawCentre";
import type { CitePlace } from "./decision/citing";
import { useNumberChecks } from "./decision/numberChecks";
import { useAuthorityMenu } from "./authorityMenus";
import { authorityTabs, type RightTab } from "./authorityTabs";
import { isProposalsView } from "./research/proposalParts";
import { ProposalReviewPanel } from "./research/ProposalReviewPanel";
import { ProposalsCentre } from "./research/Proposals";
import { isResearchView, leaveResearch } from "./research/researchParts";
import { ResearchSavePanel } from "./research/ResearchSavePanel";
import { ResearchCentre } from "./research/ResearchView";
import { TreatmentCentre } from "./research/Treatment";
import { isTreatmentView, TREATMENT_KEYS } from "./research/treatmentParts";
import type { AuthorityDetail, AuthorityRow } from "./types";

/** Nothing of the authority that was open before: its tab, pinpoint and paragraph. */
const NO_PLACE = { part: undefined, pin: undefined, para: undefined };

/*
 * Law: /c/:code/authorities
 *   ?tab=authorities|arguments   ?q=  search authorities   ?id=  open one authority   ?arg=  select one argument
 *   ?id=&pin=  open the authority with one of its pinpoints selected and scrolled into view (citation links)
 *   ?part=decision|pinpoints  the centre tab (the decision opens first when its text is saved)   ?para=15  go to that paragraph
 *   ?button=1  show how to add the "Send to Cortex Case" browser button (top of the left panel; captures land on /capture)
 *   ?view=research  "Find case law" (A2AJ search, reader, save); its own parameters are listed in research/ResearchView.tsx
 *   ?view=proposals  "AI suggestions": review authorities an AI proposed; parameters in research/Proposals.tsx
 *   ?view=treatment&id=  the cases citing that authority and how each treated it; parameters in research/Treatment.tsx
 * Authorities are shared by every proceeding; their uses (and imported copies) are shown per proceeding.
 *
 * Left: authorities (search) and arguments. Centre: the decision's text or your pinpoints on it, or the argument table.
 * Right: authority details, the add, edit and cite forms, and an unsure paragraph number. Page header: Find case law, Add pinpoint, and ⋯ for
 * New authority, Search CanLII and the browser button.
 */
export function AuthoritiesPage() {
  const { code = "" } = useParams();
  return <ArgumentsAndLaw key={code} code={code} />;
}

function ArgumentsAndLaw({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "arguments" ? "arguments" : "authorities";
  const authorityScope = params.get("scope") === "library" ? "library" : "case";
  const q = params.get("q") ?? "";
  const openId = Number(params.get("id")) || undefined;
  const argId = Number(params.get("arg")) || undefined;
  const pinId = Number(params.get("pin")) || undefined;
  const findCaseLaw = isResearchView(params);
  const proposals = isProposalsView(params);
  /** One of the side views (Find case law, AI suggestions) replaces the centre and right panels. */
  const research = findCaseLaw || proposals;
  /** The treatment list of the open authority (centre), with a Treatment tab on the right. */
  const treatment = !research && !!openId && isTreatmentView(params);
  const showButton = params.get("button") === "1";
  const [rightTab, setRightTab] = useState<RightTab>("details");
  const [citePin, setCitePin] = useState<number | undefined>();
  const [editing, setEditing] = useState(false);
  const [revealCount, setRevealCount] = useState(0);
  /** The authority the page opened by itself: its details panel is not forced open over the user's layout. */
  const [autoId, setAutoId] = useState<number>();
  /** "Add note…" from the list menu: the authority whose new-note box takes focus once it shows. */
  const [noteFor, setNoteFor] = useState<number>();
  /** ⋯ → Search CanLII: its box is open at the top of the left panel. */
  const [canlii, setCanlii] = useState(0);
  const checks = useNumberChecks();
  /** Pressed or selected in the decision: the Cite tab asks what it stands for. */
  const [place, setPlace] = useState<CitePlace | null>(null);
  const noteFocused = useCallback(() => setNoteFor(undefined), []);

  function update(next: Record<string, string | undefined>, replace = false) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace });
  }

  const list = useQuery({
    queryKey: ["authorities", code, q],
    queryFn: () => api<AuthorityRow[]>(`proceedings/${code}/authorities${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  });
  const allRows = list.data ?? [];
  const caseRows = allRows.filter((r) => r.use_count > 0 || r.case_note_count > 0 || !!r.copy || r.id === openId);
  const tools = useListTools(authorityScope === "library" ? allRows : caseRows, {
    Name: r => r.style_of_cause, Citation: r => r.neutral_citation || r.reporter_citation || r.citation,
    Court: r => r.court, Uses: r => r.use_count,
  }, "authorities");
  const args = useQuery({
    queryKey: ["arguments", code, "all"],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments`),
  });
  const detail = useQuery({
    queryKey: ["authority", code, openId],
    queryFn: () => api<AuthorityDetail>(`proceedings/${code}/authorities/${openId}`),
    enabled: !!openId,
  });
  const a = openId ? detail.data : undefined;
  const openAuthorityRow: AuthorityRow[] = a && !research && tab === "authorities"
    ? [{ ...a, case_note_count: a.case_notes.length, pinpoint_count: a.pinpoints.length }]
    : [];
  const visibleRows = keepOpenRow(openAuthorityRow, tools.rows, r => r.id === openId);
  const selectedArg = args.data?.find((x) => x.id === argId);

  function openAuthority(id: number) {
    setAutoId(undefined);
    update({ id: String(id), ...NO_PLACE, tab: undefined, ...leaveResearch() }, !research && !treatment);
    setCitePin(undefined);
    setEditing(false);
    setRightTab("details");
  }

  /** After a link to an authority (e.g. "Already saved") navigates: show its details. */
  function showDetails() {
    setCitePin(undefined);
    setEditing(false);
    setRightTab("details");
  }

  // Open the authority last used in this proceeding (else the first) instead of an index that repeats the list
  // on the left. Once per visit, so clearing the selection afterwards is respected.
  const autoOpened = useRef(false);
  useEffect(() => {
    if (openId) {
      autoOpened.current = true;
      try {
        localStorage.setItem(`caseorg:authority:${code}`, String(openId));
      } catch {
        /* storage unavailable: nothing to remember */
      }
      return;
    }
    if (autoOpened.current || research || tab !== "authorities" || q || !visibleRows.length) return;
    autoOpened.current = true;
    let last: number | undefined;
    try {
      last = Number(localStorage.getItem(`caseorg:authority:${code}`)) || undefined;
    } catch {
      last = undefined;
    }
    const target = visibleRows.find((r) => r.id === last) ?? visibleRows[0];
    setAutoId(target.id);
    update({ id: String(target.id) }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the list or the selection changes
  }, [openId, list.data, authorityScope, research, tab, q, code]);

  function openTab(t: RightTab) {
    setRightTab(t);
    setRevealCount((n) => n + 1);
  }

  /** Open an authority (if it is not the open one) and show one right-hand tab. */
  function openWith(id: number, t: RightTab, edit = false) {
    if (id !== openId || research || treatment || tab !== "authorities") openAuthority(id);
    setEditing(edit);
    openTab(t);
  }

  const authorityMenu = useAuthorityMenu(code, {
    open: openAuthority,
    edit: (id) => openWith(id, "details", true),
    addPinpoint: (id) => openWith(id, "pinpoint"),
    addNote: (id) => {
      openWith(id, "details");
      setNoteFor(id);
    },
    openTreatment: (r) => {
      update({
        id: String(r.id),
        ...NO_PLACE,
        tab: undefined,
        ...leaveResearch(),
        ...Object.fromEntries(TREATMENT_KEYS.map((k) => [k, undefined])),
        view: "treatment",
        tf: r.treatment?.new_count ? "new" : undefined,
      });
      setEditing(false);
    },
  });

  // ---------------------------------------------------------------- left
  const newAuthority = () => {
    if (research || treatment || tab !== "authorities") {
      update({ tab: undefined, ...leaveResearch() });
    }
    openTab("new");
  };
  // The page's one ⋯ menu, the same on every view of Case law.
  const pageItems: ContextMenuItem[] = [
    { key: "new", label: "New authority…", icon: <PlusOutlined />, onSelect: newAuthority },
    { key: "canlii", label: "Search CanLII…", icon: <ExportOutlined />, onSelect: () => setCanlii((n) => n + 1) },
    {
      key: "button", label: showButton ? "Hide the browser button steps" : "Browser button…", icon: <SendOutlined />,
      onSelect: () => update({ button: showButton ? undefined : "1" }),
    },
  ];
  const find = (
    <Button icon={<FileSearchOutlined />} onClick={() => update({ ...leaveResearch(), view: "research" })}>Find case law</Button>
  );
  const more = <MoreMenu label="More case law actions" items={pageItems} />;

  const setScope = (v: "case" | "library") => update({ scope: v === "library" ? "library" : undefined });
  const scopeMenu = (
    <PickMenu label="Show" value={authorityScope} onChange={setScope} options={[
      { value: "case", label: `This case (${caseRows.length})` },
      { value: "library", label: `Library (${allRows.length})` },
    ]} />
  );
  const left = (
    <AuthorityList
      code={code}
      scope={authorityScope}
      onScope={setScope}
      libraryCount={allRows.length}
      q={q}
      onSearch={(v) => update({ q: v || undefined })}
      listTools={tools.controls}
      list={list}
      rows={visibleRows}
      outsideFilters={visibleRows !== tools.rows}
      onClearFilters={() => { tools.clearFilters(); update({ q: undefined }); }}
      openId={!research && tab === "authorities" ? openId : undefined}
      onOpen={openAuthority}
      rowItems={authorityMenu}
      canlii={canlii > 0}
      onCloseCanlii={() => setCanlii(0)}
      button={showButton}
      onCloseButton={() => update({ button: undefined })}
      args={args}
      argId={!research && tab === "arguments" ? argId : undefined}
      allArgs={!research && tab === "arguments" && !argId}
      onArgument={(id) => update({ tab: "arguments", arg: id ? String(id) : undefined, ...leaveResearch() }, !research)}
      proposals={proposals}
      onProposals={() => update({ ...leaveResearch(), view: "proposals" })}
    />
  );

  // ---------------------------------------------------------------- centre
  let centre;
  if (proposals) {
    centre = <ProposalsCentre code={code} params={params} update={update} pageItems={pageItems} />;
  } else if (research) {
    centre = <ResearchCentre code={code} params={params} update={update} pageItems={pageItems} />;
  } else if (treatment) {
    centre = (
      <TreatmentCentre code={code} authority={a} authorityId={openId!} params={params} update={update} pageItems={pageItems}
        onSelect={() => setRightTab("treatment")} />
    );
  } else if (tab === "arguments") {
    centre = (
      <>
        <PageHeader title="Arguments" sub={args.data ? `${args.data.length} in this case · add them from an allegation's Arguments tab` : undefined}
          actions={<>{find}{more}</>} />
        <ArgumentsTable code={code} args={args} argId={argId} onSelect={(id) => update({ arg: String(id) }, true)} />
      </>
    );
  } else {
    centre = (
      <CaseLawCentre code={code} params={params} update={update} a={a} openId={openId} error={openId ? detail.error : list.error}
        caseCount={list.isSuccess ? caseRows.length : undefined} libraryCount={allRows.length} scope={authorityScope} listed={visibleRows.length}
        q={q} currentPin={rightTab === "cite" ? citePin : pinId} checks={checks} find={find} more={more}
        onAddPinpoint={() => openTab("pinpoint")} onNew={() => openTab("new")}
        onCiteText={(p) => { setPlace({ ...p, id: Date.now() }); openTab("cite"); }}
        onCite={(id) => {
          setPlace(null);
          setCitePin(id);
          if (pinId && pinId !== id) update({ pin: String(id) }, true);
          openTab("cite");
        }}
        onCheck={() => openTab("check")}
        onUseFile={() => { setEditing(true); openTab("details"); }} />
    );
  }

  // ---------------------------------------------------------------- right
  const needAuthority = (what: string) => <p className="u5-hint">Select an authority on the left to {what}.</p>;
  const details = a ? (
    editing ? (
      <div className="u5-pad">
        <AuthorityForm key={a.id} code={code} authority={a} onDone={() => setEditing(false)} onCancel={() => setEditing(false)}
          onOpenExisting={showDetails} />
      </div>
    ) : (
      <AuthorityDetails code={code} a={a} params={params} onEdit={() => setEditing(true)} focusNote={noteFor === a.id}
        onNoteFocused={noteFocused} />
    )
  ) : openId && detail.isPending ? (
    <div className="u5-pad">
      <Skeleton active />
    </div>
  ) : (
    needAuthority("see its details")
  );

  const right = research
    ? {
        label: "Find case law",
        activeTab: "save",
        tabs: [{ key: "save", label: "Save", children: <ResearchSavePanel code={code} params={params} /> }],
      }
    : tab === "arguments"
      ? {
          label: "Argument",
          title: "Argument",
          content: selectedArg ? (
            <ArgumentDetail code={code} arg={selectedArg} />
          ) : (
            <p className="u5-hint">Select an argument to see its details.</p>
          ),
        }
      : authorityTabs({
          code, a, openId, params, tab: rightTab, onTab: setRightTab, details, treatment, checks,
          citePin, onCitePin: setCitePin, place, onPlace: setPlace, onCreated: openAuthority, onOpenExisting: showDetails,
        });

  return (
    <Workspace
      id="authorities"
      reveal={{
        left: canlii || showButton ? `${canlii}-${showButton}` : undefined,
        right: research
          ? params.get(proposals ? "prop" : "sel") || undefined
          : (openId && openId !== autoId) || argId || revealCount || treatment
            ? `${openId ?? ""}-${argId ?? ""}-${revealCount}-${treatment ? (params.get("tsel") ?? "") : ""}`
            : undefined,
      }}
      left={{ title: scopeMenu, label: "Case law", content: left }}
      right={
        proposals
          ? {
              label: "AI suggestions",
              activeTab: "review",
              tabs: [{ key: "review", label: "Review", children: <ProposalReviewPanel code={code} params={params} /> }],
            }
          : right
      }
    >
      {centre}
    </Workspace>
  );
}
