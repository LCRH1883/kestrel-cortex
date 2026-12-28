import {
  AuditOutlined, BookOutlined, DeleteOutlined, FileTextOutlined, FilePdfOutlined, MailOutlined, RollbackOutlined,
} from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton, Table, Tooltip } from "antd";
import { Fragment, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, apiUrl } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { AttachmentRow } from "./AttachmentRow";
import { BackToList } from "./BackToList";
import type { CorrespondenceExtension } from "./extension";
import { CustodianProp } from "./CustodianProp";
import { BinderLocations, BodyText, FamilyParents } from "./MessageBody";
import { useRemoveFromCase } from "./MoveToCase";
import { PlaceFamilyModal } from "./PlaceFamilyModal";
import { SendToButton, useSendTo } from "./sendTo";
import { reportedDate, type MessageDetail as Detail } from "./types";
import { useCorrActions } from "./useCorrActions";

const ROLE_LABEL: Record<string, string> = { from: "From", sender: "Sender", to: "To", cc: "Cc", bcc: "Bcc", reply_to: "Reply-To" };
const DIRECTION: Record<string, string> = { incoming: "received", outgoing: "sent", internal: "sent to self" };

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
  ext,
}: {
  code: string;
  label: string;
  onOpenEvidence: (label: string) => void;
  /** What the app adds to a message: a band above the text and more actions. */
  ext?: CorrespondenceExtension | null;
}) {
  const navigate = useNavigate();
  const { message, modal } = AntApp.useApp();
  const qc = useQueryClient();
  const [view, setView] = useState<"text" | "html">("text");
  const [placing, setPlacing] = useState(false);
  const detail = useMessage(code, label);
  const { bind, menu } = useContextMenuAt();

  const actions = useCorrActions(code, () => navigate(`/c/${code}/correspondence`));
  const send = useSendTo(code);
  const remove = useRemoveFromCase();

  const logCorrespondence = useMutation({
    mutationFn: () =>
      api<{ id: number }>(
        `proceedings/${encodeURIComponent(code)}/case-correspondence/from-email`,
        { method: "POST", body: JSON.stringify({ email_label: label }) },
      ),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
      message.success("Tracking this email");
      navigate(`/c/${code}/correspondence/letter-${created.id}`);
    },
    onError: (err: Error) => message.error(err.message),
  });

  if (detail.isPending) return <Skeleton active className="corr-pad" />;
  if (detail.isError)
    return <Alert className="corr-notice" type="error" showIcon title={messageError(detail.error, code, label)} />;
  const d = detail.data;
  const people = (role: string) => d.participants.filter((p) => p.role === role);
  const derivedOnly = d.occurrences.some((o) => !o.native) && !d.occurrences.some((o) => o.native);

  return (
    <>
      <PageHeader
        lead={<><BackToList code={code} /><RefLink to={correspondenceUrl(code, d.label)}>{d.label}</RefLink></>}
        title={d.subject || "(no subject)"}
        sub={
          <>
            {[d.type === "email" ? "Email" : d.type, DIRECTION[d.direction]].filter(Boolean).join(" · ")}
            {derivedOnly && (
              <Tooltip title="Extracted from an archive or a parent message, not received as its own file"><span> · derived copy</span></Tooltip>
            )}
          </>
        }
        actions={
          <>
        <SendToButton
          items={send.items(
            {
              label: d.label,
              title: d.subject || d.label,
              emailLabel: d.label,
              isEmail: true,
              attachmentCount: d.attachments.length,
            },
            d.native.has_reading_copy
              ? [{ key: "send-binder", label: "Binder…", icon: <BookOutlined />, onSelect: () => setPlacing(true) }]
              : [],
          )}
        />
        <MoreMenu
          label={`More actions for ${d.label}`}
          selectedKeys={[view]}
          items={[
            { key: "text", label: "Show as plain text", icon: <FileTextOutlined />, onSelect: () => setView("text") },
            {
              key: "html", label: "Show as safe HTML", icon: <MailOutlined />, disabled: !d.has_html,
              reason: "This email has no HTML version", onSelect: () => setView("html"),
            },
            { type: "divider" },
            ...(d.native.has_reading_copy
              ? [
                  {
                    key: "pdf",
                    label: `Open the fixed PDF${d.native.page_count ? ` (${d.native.page_count} ${d.native.page_count === 1 ? "page" : "pages"})` : ""}`,
                    icon: <FilePdfOutlined />,
                    onSelect: () => navigate(`/c/${code}/read/${d.label}?v=${d.native.version}&page=1`),
                  },
                ]
              : []),
            ...(ext?.messageActions?.(d) ?? []),
            {
              key: "track",
              label: "Track this email",
              icon: <AuditOutlined />,
              disabled: logCorrespondence.isPending,
              reason: "Starting to track it…",
              onSelect: () => logCorrespondence.mutate(),
            },
            { type: "divider" },
            {
              key: "remove",
              label: "Remove from case…",
              icon: <RollbackOutlined />,
              onSelect: () =>
                modal.confirm({
                  title: `Remove ${d.label} from ${code}?`,
                  content: "It goes back to Inbox → Mail (To file) unless another case has it. Its attachments go with it.",
                  okText: "Remove",
                  onOk: () => remove.mutateAsync({ code, label: d.label }).then(() => navigate(`/c/${code}/correspondence`)),
                }),
            },
            {
              key: "delete",
              label: "Delete…",
              icon: <DeleteOutlined />,
              danger: true,
              onSelect: () => actions.deleteItem(d.label, "The email"),
            },
          ]}
        />
          </>
        }
      />

      <div className="corr-scroll">
        <div className="corr-head">
          {d.parse_status !== "parsed" && (
            <Alert type={d.parse_status === "partial" ? "warning" : "error"} showIcon title={d.parse_status_label} description={d.parse_message || undefined} />
          )}
          <PropertyList labelWidth={88}>
            {(["from", "sender", "to", "cc", "bcc", "reply_to"] as const)
              .filter((r) => people(r).length)
              .map((r) => (
                <Prop key={r} label={ROLE_LABEL[r]}>
                  {people(r).map((p, i) => (
                    <span key={i} className="corr-person">
                      {p.display_name && <span className="chip chip--person">{p.display_name}</span>}
                      <span className="corr-address">{p.address}</span>
                      {p.party && p.party.name !== p.display_name && (
                        <Tooltip title="Suggested by name match; not verified">
                          <span className="corr-note">maybe {p.party.name}</span>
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
                    <div>In your time zone: {formatDateTime(d.sent_at, { seconds: true }) || "—"}</div>
                    <div>Precision: {d.date_precision}</div>
                  </div>
                }
              >
                <span className="num">{reportedDate(d.sent_at_reported, d.sent_at_raw)}</span>
              </Tooltip>
              <span className="corr-note"> sender's clock</span>
              {d.deemed_received_date && (
                <div className="corr-note">
                  Deemed received {formatDate(d.deemed_received_date)}
                  {d.deemed_received_note ? ` · ${d.deemed_received_note.replace(/\.$/, "")}` : ""}.{" "}
                  <Link to="/settings/correspondence-receipt">Cut-off settings</Link>
                </div>
              )}
            </Prop>
            {d.evidence_copies?.length ? (
              <Prop label="Evidence">
                {d.evidence_copies.map((ev, i) => (
                  <Fragment key={ev}>
                    {i > 0 && ", "}
                    <Button size="small" type="link" className="corr-inline-link" onClick={() => onOpenEvidence(ev)}>
                      {ev}
                    </Button>
                  </Fragment>
                ))}
                <span className="corr-note"> a copy; this email stays here</span>
              </Prop>
            ) : null}
            <CustodianProp code={code} label={d.label} custodian={d.custodian} direction={d.direction} />
            {(d.binder_locations?.length ?? 0) > 0 && (
              <Prop label="Binder">
                <span className="num">
                  <BinderLocations code={code} locs={d.binder_locations!} />
                </span>
              </Prop>
            )}
            <FamilyParents code={code} label={d.label} />
          </PropertyList>
          <PanelSection title="Message headers" count={d.headers.length} defaultOpen={false}>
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
                    <span className="mono corr-break">
                      {v}
                    </span>
                  ),
                },
              ]}
            />
          </PanelSection>
        </div>

        {ext?.messageBand?.(d)}

        <div className="corr-body">
          {view === "html" ? (
            <>
              <p className="corr-note">
                Sandboxed: no scripts, no remote images or links. Inline images come from stored parts only.
              </p>
              <iframe
                key={`${code}-${d.label}`}
                title={`Safe HTML view of ${d.label}`}
                sandbox=""
                referrerPolicy="no-referrer"
                src={apiUrl(`proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(d.label)}/html`)}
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
              <span className="muted">No attachments in this case.</span>
            ) : (
              d.attachments.map((a) => (
                <AttachmentRow
                  key={a.path}
                  code={code}
                  parentLabel={d.label}
                  a={a}
                  onOpenEvidence={onOpenEvidence}
                  bind={bind}
                  send={send}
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
      {send.node}
    </>
  );
}
