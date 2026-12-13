import { BranchesOutlined, MailOutlined, PaperClipOutlined, SendOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, DatePicker, Input, Select, Spin, Tooltip } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { EvidenceDetailDrawer } from "../evidence/EvidenceDetailDrawer";
import { ReviewPanel } from "../inbox/ReviewPanel";
import { messageMenuItems } from "./corrMenus";
import { useCorrActions } from "./useCorrActions";
import { useCorrespondenceExtension } from "./extension";
import { MailAccountsModal } from "./MailAccountsModal";
import { useRemoveFromCase } from "./MoveToCase";
import { useSendTo } from "./sendTo";
import { LetterDetail } from "./LetterDetail";
import { MessageDetail } from "./MessageDetail";
import { MessageInspector } from "./MessageInspector";
import { MessageThread } from "./MessageThread";
import { personText, reportedDate, type MessagePage, type MessageRow } from "./types";
import "./correspondence.css";

interface Filters {
  q: string;
  from: string;
  to: string;
  after: string;
  before: string;
  has_attachment: boolean;
  privilege: string;
  type: string;
  /** "sent": mail you sent; "received": everything else. */
  direction: string;
}

const EMPTY: Filters = {
  q: "", from: "", to: "", after: "", before: "", has_attachment: false, privilege: "", type: "", direction: "",
};

/** Correspondence workbench: filters + messages · message · thread, details, review. */
export function CorrespondencePage() {
  const { code = "", label } = useParams();
  const navigate = useNavigate();
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [accountsOpen, setAccountsOpen] = useState(false);
  const [evidence, setEvidence] = useState<string>();
  const [tab, setTab] = useState("thread");
  // Send to ▸ on a row's context menu: court documents, calendar, task, evidence.
  const send = useSendTo(code);

  const params = useMemo(() => {
    const p = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v === true) p.set(k, "1");
      else if (typeof v === "string" && v.trim()) p.set(k, v.trim());
    });
    return p.toString();
  }, [filters]);

  const list = useQuery({
    queryKey: ["correspondence", code, "list", params],
    queryFn: ({ signal }) => api<MessagePage>(`proceedings/${code}/correspondence${params ? `?${params}` : ""}`, { signal }),
    placeholderData: keepPreviousData,
  });
  const rows = list.data?.results ?? [];

  // Open the newest message when the case's correspondence is entered without one, once per case (an empty
  // centre reached afterwards, e.g. from the rail, is left alone). The list runs oldest first; when it does not
  // fit on one page, the newest are read from its last page.
  const settled = useRef<string>(undefined);
  const firstPage = !params && !list.isPlaceholderData ? list.data : undefined;
  const tailOffset = firstPage && firstPage.count > firstPage.results.length ? firstPage.count - firstPage.limit : 0;
  const tail = useQuery({
    queryKey: ["correspondence", code, "tail", tailOffset],
    queryFn: () => api<MessagePage>(`proceedings/${code}/correspondence?offset=${tailOffset}&limit=${firstPage?.limit ?? 200}`),
    enabled: !label && settled.current !== code && tailOffset > 0,
  });
  useEffect(() => {
    if (label) settled.current = code;
    if (settled.current === code || !firstPage?.results.length) return;
    const pool = tailOffset > 0 ? tail.data?.results : firstPage.results;
    if (!pool) return; // the last page is still loading
    settled.current = code;
    const newest = newestMessage(pool.length ? pool : firstPage.results);
    navigate(`/c/${code}/correspondence/${newest.label}`, { replace: true });
  }, [label, code, firstPage, tailOffset, tail.data, navigate]);

  const open = (l: string) => navigate(`/c/${code}/correspondence/${l}`);
  // Letters written in the app (the legal app's addition): listed here too, opened in the centre.
  const ext = useCorrespondenceExtension(code, (key) => navigate(`/c/${code}/correspondence${key ? `/${key}` : ""}`));
  const extDetail = label && ext ? ext.detail(label) : null;
  const none = <p className="muted corr-side-pad">Select a message.</p>;
  const msgLabel = extDetail ? undefined : label;

  return (
    <Workspace
      id="correspondence"
      left={{
        label: "Messages",
        title: "Case correspondence",
        extra: (
          /* Icon only so the panel title keeps its room; mail is imported from the header's Import menu. */
          <Tooltip title="Mail accounts">
            <Button size="small" type="text" aria-label="Mail accounts" icon={<MailOutlined />} onClick={() => setAccountsOpen(true)} />
          </Tooltip>
        ),
        content: (
          <>
            <div className="corr-side-pad" style={{ display: "flex", flexWrap: "wrap", gap: "4px 12px", alignItems: "center" }}>
              {ext?.actions}
              <RefLink to="/correspondence/inbox">Correspondence inbox</RefLink>
            </div>
            {ext && ext.rows.length > 0 && (
              <PanelSection title={ext.title} count={ext.rows.length}>
                <div className="corr-list" role="list" aria-label={ext.title}>
                  {ext.rows.map((r) => (
                    <div role="listitem" key={r.key}>
                      <ListRow
                        selected={r.key === label}
                        onClick={() => open(r.key)}
                        title={r.title || "(no subject)"}
                        meta={<span className="num">{r.date ?? "No date"}</span>}
                        secondary={<span className="corr-subject">{r.secondary}</span>}
                      />
                    </div>
                  ))}
                </div>
              </PanelSection>
            )}
            <FilterSection filters={filters} onChange={setFilters} />
            <PanelSection title="Messages" count={list.data?.count}>
              <MessageList
                rows={rows}
                loading={list.isPending}
                error={list.error?.message}
                selected={msgLabel}
                onSelect={open}
                code={code}
                sendTo={send.submenu}
              />
            </PanelSection>
          </>
        ),
      }}
      right={{
        label: "Message details",
        activeTab: tab,
        onTabChange: setTab,
        tabs: [
          {
            key: "thread",
            label: "Thread",
            children: msgLabel ? <MessageThread key={msgLabel} code={code} label={msgLabel} /> : none,
          },
          {
            key: "details",
            label: "Details",
            children: msgLabel ? <MessageInspector key={msgLabel} code={code} label={msgLabel} active={tab === "details"} /> : none,
          },
          {
            key: "review",
            label: "Review",
            children: msgLabel ? (
              <div className="corr-side-pad">
                <ReviewPanel key={msgLabel} label={msgLabel} proceeding={code} />
              </div>
            ) : (
              none
            ),
          },
        ],
      }}
    >
      {extDetail ? (
        extDetail
      ) : label && rows.find((r) => r.label === label && r.type !== "email") ? (
        <LetterDetail key={label} code={code} label={label} />
      ) : label ? (
        <MessageDetail key={label} code={code} label={label} onOpenEvidence={setEvidence} />
      ) : (
        <p className="muted" style={{ padding: "12px 16px", margin: 0 }}>
          {list.data ? `${list.data.count} message${list.data.count === 1 ? "" : "s"} available in ${code}. ` : ""}
          Select a message on the left.
        </p>
      )}
      {ext?.nodes}
      <MailAccountsModal code={code} open={accountsOpen} onClose={() => setAccountsOpen(false)} />
      <EvidenceDetailDrawer code={code} label={evidence} onClose={() => setEvidence(undefined)} />
      {send.node}
    </Workspace>
  );
}

function FilterSection({ filters, onChange }: { filters: Filters; onChange: (f: Filters) => void }) {
  const set = (patch: Partial<Filters>) => onChange({ ...filters, ...patch });
  // The text box applies on Enter; the date picker is uncontrolled, so a reset remounts it.
  const [q, setQ] = useState(filters.q);
  const [resetKey, setResetKey] = useState(0);
  const active = Object.entries(filters).some(([k, v]) => v !== EMPTY[k as keyof Filters]);
  return (
    <PanelSection
      title="Filters"
      extra={
        active ? (
          <Button
            type="link"
            size="small"
            aria-label="Clear filters"
            onClick={() => {
              setQ("");
              setResetKey((n) => n + 1);
              onChange(EMPTY);
            }}
          >
            Clear
          </Button>
        ) : undefined
      }
    >
      <div className="corr-filters">
        <Input.Search
          className="corr-span"
          allowClear
          placeholder="Search or from: to: subject: has:attachment before: after: privilege:"
          title="Operators: from:, to:, subject:, has:attachment, -has:attachment, before:YYYY-MM-DD, after:YYYY-MM-DD, privilege:claimed|possible|disputed|none"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onSearch={(v) => set({ q: v })}
          aria-label="Search correspondence"
        />
        <label htmlFor="corr-from">From</label>
        <Input
          id="corr-from"
          allowClear
          placeholder="name or address"
          value={filters.from}
          onChange={(e) => set({ from: e.target.value })}
        />
        <label htmlFor="corr-to">To / Cc</label>
        <Input
          id="corr-to"
          allowClear
          placeholder="name or address"
          value={filters.to}
          onChange={(e) => set({ to: e.target.value })}
        />
        <label title="Sender-reported date, UTC">Sent</label>
        <DatePicker.RangePicker
          key={resetKey}
          allowEmpty={[true, true]}
          placeholder={["Sent from", "Sent to"]}
          onChange={(_, s) => set({ after: s?.[0] ?? "", before: s?.[1] ?? "" })}
          style={{ width: "100%" }}
        />
        <label htmlFor="corr-type">Type</label>
        <Select
          id="corr-type"
          value={filters.type}
          onChange={(type) => set({ type })}
          options={[
            { value: "", label: "All types" },
            { value: "email", label: "Email" },
            { value: "letter", label: "Letter" },
            { value: "chat", label: "Chat message" },
            { value: "fax", label: "Fax" },
            { value: "other", label: "Other" },
          ]}
        />
        <label htmlFor="corr-direction">Sent / received</label>
        <Select
          id="corr-direction"
          value={filters.direction}
          onChange={(direction) => set({ direction })}
          options={[
            { value: "", label: "All" },
            { value: "received", label: "Received" },
            { value: "sent", label: "Sent by you" },
          ]}
        />
        <label htmlFor="corr-priv">Privilege</label>
        <Select
          id="corr-priv"
          value={filters.privilege}
          onChange={(privilege) => set({ privilege })}
          options={[
            { value: "", label: "All" },
            { value: "claimed", label: "Privileged — not for court" },
            { value: "possible", label: "Possible privilege" },
            { value: "disputed", label: "Disputed privilege" },
            { value: "none", label: "For court (untagged)" },
          ]}
        />
        <span />
        <Checkbox checked={filters.has_attachment} onChange={(e) => set({ has_attachment: e.target.checked })}>
          Has attachment
        </Checkbox>
      </div>
    </PanelSection>
  );
}

/** The latest-sent message; undated ones only when none is dated (the list puts them last). */
function newestMessage(rows: MessageRow[]): MessageRow {
  let best: MessageRow | undefined;
  for (const r of rows) {
    const t = r.sent_at ? Date.parse(r.sent_at) : NaN;
    if (!Number.isNaN(t) && (!best || t >= Date.parse(best.sent_at!))) best = r;
  }
  return best ?? rows[rows.length - 1];
}

/** "2024-05-03T16:05:00-07:00" -> "2024-05-03": the sender's own calendar day. */
function shortDate(iso: string) {
  return iso ? iso.slice(0, 10) : "No date";
}

function MessageList({
  rows,
  loading,
  error,
  selected,
  onSelect,
  code,
  sendTo,
}: {
  rows: MessageRow[];
  loading: boolean;
  error?: string;
  selected?: string;
  onSelect: (label: string) => void;
  code: string;
  sendTo: ReturnType<typeof useSendTo>["submenu"];
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { message, modal } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const navigate = useNavigate();
  const remove = useRemoveFromCase();
  const actions = useCorrActions(code, (l) => {
    if (l === selected) navigate(`/c/${code}/correspondence`);
  });
  const index = rows.findIndex((r) => r.label === selected);
  const focusIndex = index < 0 ? 0 : index;

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>(`[data-label="${selected}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!rows.length) return;
    const next = index < 0 ? 0 : Math.min(rows.length - 1, Math.max(0, index + (e.key === "ArrowDown" ? 1 : -1)));
    onSelect(rows[next].label);
    ref.current?.querySelector<HTMLElement>(`[data-label="${rows[next].label}"]`)?.focus();
  }

  if (error) return <Alert type="error" showIcon title={error} style={{ margin: "0 12px" }} />;
  return (
    <div ref={ref} className="corr-list" role="list" aria-label="Messages, ↑↓ to move" onKeyDown={onKeyDown}>
      {menu}
      {loading && <Spin size="small" style={{ display: "block", margin: 16 }} />}
      {!loading && rows.length === 0 && <p className="muted corr-empty">No messages match.</p>}
      {rows.map((r, i) => {
        const sent = r.direction === "outgoing";
        const from = sent
          ? `To ${r.to.map(personText).join(", ") || "(no recipient)"}`
          : r.from.map(personText).join(", ") || "(no sender)";
        const date = reportedDate(r.sent_at_reported, r.sent_at_raw);
        return (
          <div
            role="listitem"
            key={r.label}
            {...bind(() =>
              messageMenuItems(code, r, {
                onOpen: () => onSelect(r.label),
                sendTo: sendTo({
                  label: r.label,
                  title: r.subject || r.label,
                  emailLabel: r.type === "email" ? r.label : undefined,
                  isEmail: r.type === "email",
                  attachmentCount: r.attachment_count,
                }),
                onRemove: () =>
                  modal.confirm({
                    title: `Remove ${r.label} from ${code}?`,
                    content: "It goes back to the Correspondence inbox (Unsorted) unless another case has it. Its attachments go with it.",
                    okText: "Remove",
                    onOk: () =>
                      remove.mutateAsync({ code, label: r.label }).then(() => {
                        if (r.label === selected) navigate(`/c/${code}/correspondence`);
                      }),
                  }),
                onDelete: () => actions.deleteItem(r.label, "The email"),
                message,
              }),
            )}
          >
            <ListRow
              data-label={r.label}
              id={`msg-${r.label}`}
              selected={r.label === selected}
              tabIndex={i === focusIndex ? 0 : -1}
              onClick={() => onSelect(r.label)}
              aria-label={`${from}, ${r.subject || "no subject"}, ${date}, ${r.label}`}
              title={from}
              meta={
                <span className="num" title={r.sent_at_raw || "No Date header"}>
                  {shortDate(r.sent_at_reported)}
                </span>
              }
              trailing={<span className="mono">{r.label}</span>}
              secondary={
                <>
                  <span className="corr-subject">{r.subject || <span className="muted">(no subject)</span>}</span>
                  <span className="corr-extra">
                    {sent && (
                      <span title="Sent by you">
                        <SendOutlined aria-hidden /> sent
                      </span>
                    )}
                    {r.attachment_count > 0 && (
                      <span className="num" title={`${r.attachment_count} attachment(s)`}>
                        <PaperClipOutlined aria-hidden /> {r.attachment_count}
                      </span>
                    )}
                    {r.thread_count > 1 && (
                      <span className="num" title={`${r.thread_count} messages in this thread here`}>
                        <BranchesOutlined aria-hidden /> {r.thread_count}
                      </span>
                    )}
                    {r.derived && <span title="Extracted from an archive or a parent message">derived</span>}
                    {r.parse_status && r.parse_status !== "parsed" && (
                      <span>
                        <span className={`dot ${r.parse_status === "partial" ? "warn" : "error"}`} /> {r.parse_status}
                      </span>
                    )}
                  </span>
                </>
              }
            />
          </div>
        );
      })}
    </div>
  );
}
