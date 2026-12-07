import {
  BookOutlined,
  CheckSquareOutlined,
  FileAddOutlined,
  FilePdfOutlined,
  MailOutlined,
  PaperClipOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Segmented, Skeleton, Table, Tooltip } from "antd";
import { Fragment, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl, correspondenceUrl, evidenceUrl, registerEvidenceUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { ProcessingStatus } from "../evidence/ProcessingStatus";
import { TurnIntoTaskModal } from "../tasks/TurnIntoTaskModal";
import { attachmentMenuItems } from "./corrMenus";
import { PlaceFamilyModal } from "./PlaceFamilyModal";
import {
  bytes,
  reportedDate,
  type Attachment,
  type BinderLocationSummary,
  type FamilyView,
  type MessageDetail as Detail,
  type TextBlock,
} from "./types";

const ROLE_LABEL: Record<string, string> = { from: "From", sender: "Sender", to: "To", cc: "Cc", bcc: "Bcc", reply_to: "Reply-To" };

/** One message, shared by the centre and the right panel (same query key, one request). */
export function useMessage(code: string, label: string) {
  return useQuery({
    queryKey: ["correspondence", code, label],
    queryFn: () => api<Detail>(`proceedings/${code}/correspondence/${label}`),
    refetchInterval: (q) =>
      q.state.data?.attachments.some((a) => ["pending", "running"].includes(a.extraction?.status ?? "")) ? 3000 : false,
  });
}

export function messageError(error: Error, code: string, label: string) {
  return error instanceof ApiError && error.status === 404 ? `${label} is not available in ${code}` : error.message;
}

/** Centre of the correspondence workbench: header, body, attachments. */
export function MessageDetail({
  code,
  label,
  onOpenEvidence,
}: {
  code: string;
  label: string;
  onOpenEvidence: (label: string) => void;
}) {
  const navigate = useNavigate();
  const [view, setView] = useState<"text" | "html">("text");
  const [placing, setPlacing] = useState(false);
  const [taskOpen, setTaskOpen] = useState(false);
  const detail = useMessage(code, label);
  const { bind, menu } = useContextMenuAt();

  if (detail.isPending) return <Skeleton active style={{ padding: 16 }} />;
  if (detail.isError)
    return <Alert style={{ margin: 16 }} type="error" showIcon title={messageError(detail.error, code, label)} />;
  const d = detail.data;
  const people = (role: string) => d.participants.filter((p) => p.role === role);
  const derivedOnly = d.occurrences.some((o) => !o.native) && !d.occurrences.some((o) => o.native);

  return (
    <>
      <Toolbar>
        <span className="mono">{d.label}</span>
        <h1 className="corr-subject-title" title={d.subject}>
          {d.subject || <span className="muted">(no subject)</span>}
        </h1>
        {d.native.has_reading_copy && (
          <>
            <Button
              size="small"
              icon={<FilePdfOutlined />}
              onClick={() => navigate(`/c/${code}/read/${d.label}?v=${d.native.version}&page=1`)}
            >
              Fixed PDF{d.native.page_count ? ` (${d.native.page_count}p)` : ""}
            </Button>
            <Button size="small" icon={<BookOutlined />} onClick={() => setPlacing(true)}>
              Place in binder
            </Button>
          </>
        )}
        <Button
          size="small"
          icon={<FileAddOutlined />}
          onClick={() => navigate(registerEvidenceUrl(code, d.label, d.label))}
        >
          Register
        </Button>
        <Button size="small" icon={<CheckSquareOutlined />} onClick={() => setTaskOpen(true)}>
          Task
        </Button>
        <Segmented
          size="small"
          value={view}
          onChange={(v) => setView(v as "text" | "html")}
          aria-label="Body format"
          options={[
            { value: "text", label: "Plain text" },
            { value: "html", label: "Safe HTML", disabled: !d.has_html },
          ]}
        />
      </Toolbar>

      <div className="corr-scroll">
        <div className="corr-head">
          <div className="muted" style={{ fontSize: 12 }}>
            {d.type}
            {d.direction && ` · ${d.direction}`}
            {derivedOnly && (
              <Tooltip title="Extracted from an archive or a parent message, not received as its own file">
                <span> · derived copy</span>
              </Tooltip>
            )}
            {d.parse_status !== "parsed" && (
              <span style={{ color: "var(--c-text)" }}>
                {" · "}
                <span className={`dot ${d.parse_status === "partial" ? "warn" : "error"}`} /> {d.parse_status_label}
              </span>
            )}
          </div>
          {d.parse_message && d.parse_status !== "parsed" && (
            <Alert type={d.parse_status === "partial" ? "warning" : "error"} showIcon title={d.parse_message} />
          )}
          <PropertyList labelWidth={64}>
            {(["from", "sender", "to", "cc", "bcc", "reply_to"] as const)
              .filter((r) => people(r).length)
              .map((r) => (
                <Prop key={r} label={ROLE_LABEL[r]}>
                  {people(r).map((p, i) => (
                    <span key={i} className="corr-person">
                      {p.display_name && <span>{p.display_name} </span>}
                      <span className="muted">&lt;{p.address}&gt;</span>
                      {p.party && (
                        <Tooltip title="Suggested by name match; not verified">
                          <span className="muted"> · {p.party.name}?</span>
                        </Tooltip>
                      )}
                    </span>
                  ))}
                </Prop>
              ))}
            <Prop label="Date">
              <Tooltip
                title={
                  <div>
                    <div>Header: {d.sent_at_raw || "none"}</div>
                    <div>UTC: {d.sent_at ? new Date(d.sent_at).toISOString() : "—"}</div>
                    <div>Precision: {d.date_precision}</div>
                  </div>
                }
              >
                <span className="num">{reportedDate(d.sent_at_reported, d.sent_at_raw)}</span>
              </Tooltip>
              <span className="muted"> sender-reported</span>
            </Prop>
            {(d.binder_locations?.length ?? 0) > 0 && (
              <Prop label="Binder">
                <span className="num">
                  <BinderLocations code={code} locs={d.binder_locations!} />
                </span>
              </Prop>
            )}
          </PropertyList>
          <FamilyParents code={code} label={d.label} />
        </div>

        <div className="corr-centre-section">
          <PanelSection title="All headers, original order" count={d.headers.length} defaultOpen={false}>
            <Table
              size="small"
              pagination={false}
              rowKey="i"
              dataSource={d.headers.map(([name, value], i) => ({ i, name, value }))}
              columns={[
                { title: "Header", dataIndex: "name", width: 160 },
                {
                  title: "Value as received",
                  dataIndex: "value",
                  render: (v: string) => (
                    <span className="mono" style={{ wordBreak: "break-all" }}>
                      {v}
                    </span>
                  ),
                },
              ]}
            />
          </PanelSection>
        </div>

        <div className="corr-body">
          {view === "html" ? (
            <>
              <p className="muted corr-html-note">
                Sandboxed: no scripts, no remote images or links. Inline images come from stored parts only.
              </p>
              <iframe
                key={`${code}-${d.label}`}
                title={`Safe HTML view of ${d.label}`}
                sandbox=""
                referrerPolicy="no-referrer"
                src={`/api/proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(d.label)}/html`}
                className="corr-html"
              />
            </>
          ) : (
            <BodyText blocks={d.text.blocks} />
          )}
        </div>

        <div className="corr-centre-section">
          <PanelSection title="Attachments" count={d.attachments.length}>
            {d.attachments.length === 0 ? (
              <span className="muted">No attachments available in {code}.</span>
            ) : (
              d.attachments.map((a) => (
                <AttachmentRow
                  key={a.path}
                  code={code}
                  parentLabel={d.label}
                  a={a}
                  onOpenEvidence={onOpenEvidence}
                  bind={bind}
                />
              ))
            )}
          </PanelSection>
          {menu}
        </div>
      </div>
      <PlaceFamilyModal
        code={code}
        label={d.label}
        version={d.native.version}
        attachmentCount={d.attachments.length}
        open={placing}
        onClose={() => setPlacing(false)}
      />
      <TurnIntoTaskModal
        code={code}
        open={taskOpen}
        onClose={() => setTaskOpen(false)}
        defaults={{
          title: `Follow up: ${d.subject || d.label}`,
          source_kind: "correspondence",
          source_label: d.label,
          source_url: `/c/${code}/correspondence/${d.label}`,
          correspondence_label: d.label,
        }}
      />
    </>
  );
}

/** Binder places grouped by tab ("Brief Ed 2 Vol 1 Tab 3, leaves 12–14 · …"), each a link to its first leaf. */
function BinderLocations({ code, locs }: { code: string; locs: BinderLocationSummary[] }) {
  const byTab = new Map<string, BinderLocationSummary[]>();
  for (const l of locs) {
    const k = `${l.binder} Ed ${l.edition} Vol ${l.volume}${l.tab ? ` Tab ${l.tab}` : ""}`;
    const arr = byTab.get(k) ?? [];
    arr.push(l);
    byTab.set(k, arr);
  }
  return (
    <>
      {Array.from(byTab.entries()).map(([k, group], i) => {
        group.sort((a, b) => a.leaf - b.leaf);
        const first = group[0];
        const last = group[group.length - 1];
        const span = group.length === 1 ? `leaf ${first.leaf}` : `leaves ${first.leaf}–${last.leaf}`;
        return (
          <Fragment key={k}>
            {i > 0 && " · "}
            <RefLink
              to={binderLocationUrl(code, { edition: first.edition, volume: first.volume, tab: first.tab, leaf: first.leaf })}
              title="Open this place in the binder desk"
            >
              {`${k}, ${span}`}
            </RefLink>
          </Fragment>
        );
      })}
    </>
  );
}

function BodyText({ blocks }: { blocks: TextBlock[] }) {
  const [showQuotes, setShowQuotes] = useState(true);
  const body = blocks.filter((b) => b.segment !== "header");
  if (body.length === 0) return <p className="muted" style={{ margin: 0 }}>No body text.</p>;
  const hasQuote = body.some((b) => b.segment === "quote");
  return (
    <div className="corr-body-text">
      {hasQuote && (
        <Button size="small" type="link" style={{ paddingLeft: 0, marginBottom: 4 }} onClick={() => setShowQuotes((s) => !s)}>
          {showQuotes ? "Hide quoted text" : "Show quoted text"}
        </Button>
      )}
      {body.map((b) =>
        b.segment === "quote" && !showQuotes ? (
          <div key={b.id} className="muted" style={{ fontSize: 12 }}>
            … quoted text hidden ({b.text.length} characters)
          </div>
        ) : (
          <div key={b.id} data-block={b.id} data-segment={b.segment} className="corr-block">
            {b.text}
          </div>
        ),
      )}
    </div>
  );
}

function AttachmentRow({
  code,
  parentLabel,
  a,
  onOpenEvidence,
  bind,
}: {
  code: string;
  parentLabel: string;
  a: Attachment;
  onOpenEvidence: (label: string) => void;
  bind: ReturnType<typeof useContextMenuAt>["bind"];
}) {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const open = () => {
    if (a.kind === "pdf") navigate(`/c/${code}/read/${a.label}?v=${a.version}`);
    else if (a.kind === "email") navigate(`/c/${code}/correspondence/${a.label}`);
    else onOpenEvidence(a.label);
  };
  const role = a.role === "inline" ? "inline" : a.role === "embedded_message" ? "attached message" : a.kind;
  return (
    <div
      className="corr-att"
      {...bind(() => attachmentMenuItems(code, a, { onOpen: open, onDetails: () => onOpenEvidence(a.label), message }))}
    >
      {a.kind === "email" ? <MailOutlined aria-hidden /> : <PaperClipOutlined aria-hidden />}
      <RefLink
        to={a.kind === "email" ? correspondenceUrl(code, a.label) : evidenceUrl(code, a.label)}
        title={a.kind === "email" ? "Open this message" : "Open the evidence details"}
      >
        <span className="mono">{a.label}</span>
      </RefLink>
      <span className="corr-att-name" title={a.filename}>
        {a.filename}
      </span>
      <span className="muted num" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
        {role} · {bytes(a.size)} · #{a.occurrence}
        {(a.binder_locations?.length ?? 0) > 0 && (
          <>
            {" · "}
            <BinderLocations code={code} locs={a.binder_locations!} />
          </>
        )}
      </span>
      <ProcessingStatus run={a.extraction} code={code} label={a.label} version={a.version} compact />
      <Tooltip title="Register this attachment as a case document (e.g. served pleading, amendment, or order)">
        <Button
          size="small"
          icon={<FileAddOutlined />}
          onClick={() => navigate(registerEvidenceUrl(code, a.label, parentLabel))}
          aria-label={`Register ${a.filename}`}
        >
          Register
        </Button>
      </Tooltip>
      <Button size="small" onClick={open} aria-label={`Open ${a.filename}`}>
        Open
      </Button>
    </div>
  );
}

function FamilyParents({ code, label }: { code: string; label: string }) {
  const navigate = useNavigate();
  const family = useQuery({
    queryKey: ["correspondence", code, label, "family"],
    queryFn: () => api<FamilyView>(`proceedings/${code}/correspondence/${label}/family`),
  });
  const parents = family.data?.parents ?? [];
  if (!parents.length) return null;
  return (
    <div className="muted" style={{ fontSize: 12 }}>
      Part of a family:{" "}
      {parents.map((p) => {
        const to = p.role === "archive_member" ? `/c/${code}/evidence/${p.label}` : `/c/${code}/correspondence/${p.label}`;
        return (
          <span key={`${p.label}-${p.locator}`} style={{ marginRight: 10 }}>
            {p.role === "archive_member" ? "extracted from archive" : "attached to"}{" "}
            <a
              href={to}
              onClick={(e) => {
                e.preventDefault();
                navigate(to);
              }}
              className="mono"
            >
              {p.label}
            </a>{" "}
            ({p.locator})
          </span>
        );
      })}
    </div>
  );
}
