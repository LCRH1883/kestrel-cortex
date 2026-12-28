import { Alert, Button, Spin } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { EvidenceDetailDrawer } from "../evidence/EvidenceDetailDrawer";
import { RecordLinks } from "../links/RecordLinks";
import { ReviewPanel } from "../inbox/ReviewPanel";
import { keepOpenRow } from "../keepOpenRow";
import { BackToList } from "./BackToList";
import { CorrSideList } from "./CorrSideList";
import { CorrTable } from "./CorrTable";
import { byDate, CORR_FIELDS, filteredMailRows, writtenCorrRow, type CorrRow } from "./corrRows";
import { useCorrespondenceExtension } from "./extension";
import { LetterDetail } from "./LetterDetail";
import {
  CORR_VIEWS, corrView, EMPTY_FILTERS as EMPTY, emptyListText, facetValue, FILTER_FIELDS, filterParams, hiddenForView, loadedText, textPills, viewCounts,
  withFacet, type CorrFilters as Filters, type CorrView,
} from "./listView";
import { MessageDetail } from "./MessageDetail";
import { MessageInspector } from "./MessageInspector";
import { MessageThread } from "./MessageThread";
import { useSendTo } from "./sendTo";
import { useCaseMail } from "./useCaseMail";
import { useCorrRowMenu } from "./useCorrRowMenu";
import "./correspondence.css";

const SEARCH_HINT =
  "Searches subject, people, number and text. Use from:, to:, cc:, bcc:, subject:, type:, has:attachment, -has:attachment, " +
  "before:YYYY-MM-DD, after:YYYY-MM-DD, privilege:claimed|possible|disputed|none, " +
  "thread:, messageid:, tag:, production:, binder:, bates:";
const REST: Record<CorrView, string> = {
  all: "Other correspondence", letters: "Other letters", email: "Other email", other: "Other correspondence",
};

/**
 * Case correspondence. With nothing open: one list of email, letters and the rest, with tabs, one filter bar and no left
 * panel. With an item open: its thread and the list on the left, the item in the centre, Thread · Details · Review on the
 * right. ← All returns to the list.
 */
export function CorrespondencePage() {
  const { code = "", label } = useParams();
  return <CaseMail key={code} code={code} label={label} />;
}

function CaseMail({ code, label }: { code: string; label?: string }) {
  const navigate = useNavigate();
  const [filters, setFilters] = useListSetting<Filters>("CorrespondencePage:filters", EMPTY);
  const [storedView, setView] = useListSetting<string>("CorrespondencePage:view", "all");
  const view = corrView(storedView);
  const hidden = hiddenForView(view);
  const [evidence, setEvidence] = useState<string>();
  const [tab, setTab] = useState("thread");
  // Send to ▸ on a row's context menu: court documents, calendar, task, evidence.
  const send = useSendTo(code);
  // The search box keeps what is typed; the list follows after a pause.
  const [q, setQ] = useState(filters.q);
  useEffect(() => setQ(filters.q), [filters.q]);
  useEffect(() => {
    if (q === filters.q) return;
    const t = setTimeout(() => setFilters((f) => ({ ...f, q })), 300);
    return () => clearTimeout(t);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const openKey = (key?: string) => navigate(`/c/${code}/correspondence${key ? `/${key}` : ""}`);
  // Letters written in the app (the legal app's addition): listed here too, with a screen of their own.
  const ext = useCorrespondenceExtension(code, openKey, filterParams(filters));
  const written = ext?.rows.some((r) => r.key === label) || !!(label && ext?.detail(label, { content: null }));
  const marked = filters.mark && ext?.markFilter ? ext.markFilter.find(filters.mark) : undefined;
  const mail = useCaseMail(code, filters, label, !written, hidden, marked?.messages);
  const { list, selected } = mail;

  const pending = list.isPending || ext?.pending;
  const everything = byDate([
    ...filteredMailRows(mail.listed, mail.type, !marked),
    ...(mail.notice ? [] : ext?.rows ?? []).filter((r) => !marked || marked.rows.includes(r.key)).map(writtenCorrRow),
  ], true);
  const tools = useListTools(everything, CORR_FIELDS, "correspondence");
  const inView = (rows: CorrRow[]) => mail.type ? rows : rows.filter((r) => !hidden.includes(r.section));
  const rows = keepOpenRow(inView(everything), inView(tools.rows), (r) => r.key === label);
  const counts = viewCounts(tools.rows.reduce<Record<string, number>>((n, r) => ({ ...n, [r.section]: (n[r.section] ?? 0) + 1 }), {}));

  // Before every page is loaded only the whole is known: a tab's number would be that of the loaded rows.
  const unloaded = Math.max(0, (mail.total ?? 0) - mail.rows.length);
  const tabCount = (key: CorrView) =>
    pending ? undefined : !unloaded ? counts[key] : key === "all" && tools.rows.length === everything.length ? counts.all + unloaded : undefined;

  const open = (r: CorrRow) => {
    if (r.kind !== "attached") openKey(r.key);
    else if (r.file.kind === "pdf") navigate(readerUrl(code, r.file.label, r.file.version));
    else setEvidence(r.file.label);
  };
  const menu = useCorrRowMenu(code, label, openKey, send.submenu);
  const clearAll = () => {
    setQ("");
    setFilters(EMPTY);
    tools.clearFilters();
  };
  const filtered = mail.filtered || tools.rows.length < everything.length;
  const narrowed = filtered || view !== "all";
  const more = list.hasNextPage && (
    <p className="corr-more">
      <Button loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
        Load more ({mail.rows.length} of {mail.total})
      </Button>
    </p>
  );
  const notices = (
    <>
      {mail.notice && <Alert type="info" showIcon title={mail.notice} />}
      {ext?.error && <Alert type="error" showIcon title={ext.error} />}
      {list.error && <Alert type="error" showIcon title={list.error.message} />}
    </>
  );
  const overlays = (
    <>
      {ext?.nodes}
      <EvidenceDetailDrawer key={evidence} code={code} label={evidence} onClose={() => setEvidence(undefined)} />
      {send.node}
    </>
  );

  if (!label) {
    const pills = [
      ...textPills(filters).map((p) => ({ ...p, onRemove: () => setFilters((f) => ({ ...f, [p.key]: "" })) })),
      ...(tools.rows.length < everything.length ? [{
        key: "tools", text: `List filter: ${tools.rows.length} of ${everything.length}`, onRemove: tools.clearFilters,
      }] : []),
    ];
    const fields = ext?.markFilter
      ? [...FILTER_FIELDS, { key: "mark", section: ext.markFilter.label, multiple: false, label: ext.markFilter.label, options: ext.markFilter.options }]
      : FILTER_FIELDS;
    const empty = pending ? <Spin className="corr-wait" /> : list.isError || ext?.error ? null : narrowed || !!everything.length ? (
      <p className="corr-none" role="status">{emptyListText(view, { more: !!list.hasNextPage, filtered })}</p>
    ) : (
      <EmptyState title="No correspondence yet">
        Add mail to this case from <RefLink to="/correspondence/inbox">Inbox → Mail</RefLink>{ext ? ", or write a letter here." : "."}
      </EmptyState>
    );
    return (
      <Workspace id="correspondence-list">
        <PageHeader title="Correspondence" actions={ext?.actions}
          sub={pending ? undefined : filtered ? `${counts.all} shown` : `${counts.all + unloaded} in this case`} />
        <PageTabs>
          <ViewTabs label={`Correspondence views · ${code}`} controls="corr-list" active={view}
            tabs={CORR_VIEWS.map((v) => ({ key: v.key, label: v.label, count: tabCount(v.key) }))}
            onSelect={setView} />
        </PageTabs>
        <div className="corr-listview">
          <FilterBar label="Correspondence filters"
            search={{ value: q, onChange: setQ, label: "Search correspondence", placeholder: "Search correspondence" }}
            fields={fields} value={facetValue(filters)}
            onChange={(next, key) => setFilters((f) => withFacet(f, key, next[key]))}
            pills={pills} onClearAll={clearAll}
            trailing={
              <>
                <RefLink to="/correspondence/inbox">Inbox → Mail</RefLink>
                {!pending && everything.every((r) => r.kind === "message") && (
                  <span className="muted num" role="status" title={SEARCH_HINT}>{loadedText(mail.rows.length, mail.total)}</span>
                )}
                {tools.controls}
              </>
            } />
          {notices}
          <div id="corr-list" className="corr-listbody">
            <CorrTable code={code} rows={rows} label={CORR_VIEWS.find((v) => v.key === view)?.section || "Correspondence"}
              heading={tools.heading} onOpen={open} menu={menu} empty={empty}
              marks={(key) => ext?.messageMarks?.[key] ?? ext?.rows.find((r) => r.key === key)?.marks} />
            {more}
          </div>
        </div>
        {overlays}
      </Workspace>
    );
  }

  const missing = !written && list.isSuccess && !mail.lookup.isFetching && !inView(everything).some((r) => r.key === label);
  const left: SidePanel = {
    title: view === "all" ? "Correspondence" : CORR_VIEWS.find((v) => v.key === view)?.label,
    label: "Messages",
    extra: tools.controls,
    content: (
      <>
        {!mail.type && hidden.includes("Letters") && !!selected?.attached_letters?.length && (
          <div className="corr-side-pad" role="status">
            This email has attached letters. They are on the Letters tab.{" "}
            <Button type="link" size="small" onClick={() => setView("all")}>Show all</Button>
          </div>
        )}
        {missing && (
          <div className="corr-side-pad" role="status">
            {label} is missing from {narrowed ? "the filtered list" : "the loaded list"}.{" "}
            {narrowed && <Button type="link" size="small" onClick={() => { clearAll(); setView("all"); }}>Clear filters</Button>}
          </div>
        )}
        {notices}
        {pending && <Spin size="small" className="corr-wait" />}
        <CorrSideList code={code} rows={rows} open={label} isEmail={selected?.type === "email"} restTitle={REST[view]}
          allTitle={view === "all" ? "Everything" : CORR_VIEWS.find((v) => v.key === view)!.label} onOpen={open} menu={menu} />
        {more}
      </>
    ),
  };
  const own = written ? ext?.detail(label, left) : null;
  if (own) return <>{own}{overlays}</>;

  const isEmail = selected?.type === "email";
  const day = selected?.sent_at_reported.slice(0, 10);
  const review = selected && (
    <>
      <ItemHead label={<RefLink to={correspondenceUrl(code, label)}>{label}</RefLink>} title={selected.subject || "(no subject)"}
        meta={[isEmail ? "Email" : "Letter", formatDate(day)].filter(Boolean).join(" · ")} />
      <ReviewPanel key={label} label={label} proceeding={code} headed />
    </>
  );
  const right: SidePanel | undefined = !selected ? undefined : {
    label: isEmail ? "Message details" : "Letter details",
    activeTab: isEmail ? tab : "review",
    onTabChange: setTab,
    popOut: isEmail ? { kind: "email", code, id: label } : undefined,
    extra: isEmail ? undefined : <RecordLinks code={code} source={`file:${label}`} />,
    tabs: [
      ...(isEmail ? [
        { key: "thread", label: "Thread", children: <MessageThread key={label} code={code} label={label} /> },
        {
          key: "details", label: "Details",
          children: <MessageInspector key={label} code={code} label={label} active={tab === "details"} onFilingHistory={() => setEvidence(label)} />,
        },
      ] : []),
      { key: "review", label: "Review", children: review },
    ],
  };
  let centre: ReactNode;
  if (!selected && (list.isPending || mail.lookup.isFetching)) centre = <Spin className="corr-wait" />;
  else if (!selected && mail.lookup.isError) {
    centre = <Alert type="error" showIcon title="Could not open correspondence" description={mail.lookup.error.message} />;
  } else if (selected && !isEmail) centre = <LetterDetail key={label} code={code} label={label} />;
  else centre = <MessageDetail key={label} code={code} label={label} onOpenEvidence={setEvidence} ext={ext} />;
  return (
    <Workspace id="correspondence" left={left} right={right}>
      {!selected && <PageHeader lead={<BackToList code={code} />} title={label} />}
      {centre}
      {overlays}
    </Workspace>
  );
}
