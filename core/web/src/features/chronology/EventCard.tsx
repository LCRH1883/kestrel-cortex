import { ExclamationCircleOutlined, FilePdfOutlined, LinkOutlined } from "@ant-design/icons";
import { Button, Space, Tag, Tooltip, Typography } from "antd";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { RELATIONS, relationState, type ChronEvent, type EventAccount, type SourceRef } from "./types";

interface Props {
  event: ChronEvent;
  code: string;
  /** Several proceedings compared: show case badges on the event and on each account. */
  multiCase?: boolean;
  /** Show which claims the event is linked to (hidden on the claim's own worksheet). */
  showClaims?: boolean;
  highlight?: boolean;
  onOpenSource: (src: SourceRef, inCase: string) => void;
  actions?: ReactNode;
}

/** One event: date at its own precision, case badges, and every permitted account beneath it. */
export function EventCard({ event, code, multiCase, showClaims = true, highlight, onOpenSource, actions }: Props) {
  const border = event.kind === "core" ? "#2f5d8a" : "#b8c2cc";
  return (
    <article
      id={`event-${event.id}`}
      aria-label={`${event.date_label}: ${event.description}`}
      style={{
        background: highlight ? "#fff8e6" : "#fff",
        border: "1px solid #e5e8ec",
        borderLeftWidth: 4,
        borderLeftColor: border,
        borderRadius: 6,
        padding: "10px 14px",
      }}
    >
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6, marginBottom: 4 }}>
        <Typography.Text strong className="num">
          {event.date_label}
        </Typography.Text>
        {event.claim_role_label ? null : (
          <Tag style={{ margin: 0 }} color={event.kind === "core" ? "geekblue" : undefined}>
            {event.kind_label}
          </Tag>
        )}
        {event.claim_role_label && (
          <Tag style={{ margin: 0 }} color={event.claim_role === "core" ? "blue" : undefined}>
            {event.claim_role_label}
          </Tag>
        )}
        {event.disputed && (
          <Tag icon={<ExclamationCircleOutlined />} color="volcano" style={{ margin: 0 }}>
            {event.competing_count > 0
              ? `Competing version${event.competing_count > 1 ? "s" : ""}`
              : "Accounts give different dates"}
          </Tag>
        )}
        {event.later_account_count > 0 && (
          <Tag color="blue" style={{ margin: 0 }}>
            {event.later_account_count} later account{event.later_account_count > 1 ? "s" : ""}
          </Tag>
        )}
        {multiCase &&
          event.cases.map((c) => (
            <Tag key={c} color={c === code ? "processing" : "default"} style={{ margin: 0 }}>
              {c}
            </Tag>
          ))}
        {actions && <div style={{ marginLeft: "auto" }}>{actions}</div>}
      </div>
      <div style={{ fontSize: 15, lineHeight: 1.55 }}>{event.description}</div>

      {event.roles.length > 0 && (
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          {event.roles.map((r) => `${r.party.name} (${r.role_label.toLowerCase()})`).join(" · ")}
        </Typography.Text>
      )}

      {showClaims && event.claims.length > 0 && (
        <div style={{ marginTop: 4 }}>
          <Space size={4} wrap>
            {event.claims.map((c) => (
              <Link key={`${c.case}-${c.claim}`} to={`/c/${c.case}/claims/${c.claim}?tab=chronology`}>
                <Tag icon={<LinkOutlined />} style={{ margin: 0, cursor: "pointer" }}>
                  {multiCase ? `${c.case} ` : ""}
                  {c.claim} · {c.role_label}
                </Tag>
              </Link>
            ))}
          </Space>
        </div>
      )}

      {event.accounts.length > 0 && (
        <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
          {event.accounts.map((a) => (
            <AccountRow key={a.id} a={a} multiCase={multiCase} code={code} onOpenSource={onOpenSource} />
          ))}
        </div>
      )}

      {event.relations.length > 0 && (
        <div style={{ marginTop: 8, display: "grid", gap: 2 }}>
          {event.relations.map((r) => (
            <Typography.Text key={`${r.id}-${r.direction}`} style={{ fontSize: 13 }}>
              <Typography.Text type="secondary">
                {r.direction === "out" ? r.kind_label : `${r.kind_label} (from)`} →{" "}
              </Typography.Text>
              <span className="num">{r.other.date_label}</span>: {r.other.description}
              <Typography.Text type="secondary">
                {" "}
                ({relationState(r)}){r.explanation && ` — ${r.explanation}`}
              </Typography.Text>
            </Typography.Text>
          ))}
        </div>
      )}
    </article>
  );
}

function AccountRow({
  a,
  multiCase,
  code,
  onOpenSource,
}: {
  a: EventAccount;
  multiCase?: boolean;
  code: string;
  onOpenSource: (src: SourceRef, inCase: string) => void;
}) {
  const rel = RELATIONS.find((r) => r.value === a.relation);
  const accent = a.relation === "competing" ? "#d4380d" : a.relation === "later_account" ? "#1677ff" : "#d9dee5";
  return (
    <div style={{ borderLeft: `3px solid ${accent}`, paddingLeft: 10 }}>
      <Space size={6} wrap>
        <Tag color={rel?.color} style={{ margin: 0 }}>
          {a.relation_label}
        </Tag>
        <Typography.Text className="num" style={{ fontSize: 13 }}>
          {a.date_label}
        </Typography.Text>
        {a.differs_from_event && (
          <Tooltip title="This source dates the event differently">
            <Tag color="warning" style={{ margin: 0 }}>
              Different date
            </Tag>
          </Tooltip>
        )}
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          {[a.party?.name, a.source_text, a.recorded_on && `recorded ${a.recorded_on}`].filter(Boolean).join(" · ")}
        </Typography.Text>
        {a.this_case_only && <Tag style={{ margin: 0 }}>This case only</Tag>}
        {multiCase &&
          a.visible_in.map((c) => (
            <Tag key={c} color={c === code ? "processing" : "default"} style={{ margin: 0 }}>
              {c}
            </Tag>
          ))}
        {a.source && (
          <Button size="small" icon={<FilePdfOutlined />} onClick={() => onOpenSource(a.source!, a.visible_in.includes(code) ? code : a.visible_in[0])}>
            {a.source.label} p. {a.source.page_start}
          </Button>
        )}
      </Space>
      {a.wording && (
        <div className="quote" style={{ fontSize: 14, padding: "6px 10px", marginTop: 4 }}>
          {a.wording}
        </div>
      )}
      {a.source?.use?.explanation && (
        <Typography.Paragraph type="secondary" style={{ margin: "4px 0 0", fontSize: 13 }}>
          Linked to {a.source.use.target} ({a.source.use.direction}): {a.source.use.explanation}
        </Typography.Paragraph>
      )}
    </div>
  );
}
