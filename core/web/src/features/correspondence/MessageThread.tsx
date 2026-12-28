import { PaperClipOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Skeleton } from "antd";
import { Fragment, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { messageMenuItems } from "./corrMenus";
import { useCorrActions } from "./useCorrActions";
import { useSendTo } from "./sendTo";
import type { ConversationView } from "./types";

type Link = ConversationView["links"][number];

/** Right panel, Thread tab: the conversation as rows, indented by reply depth, with missing parents shown. */
export function MessageThread({ code, label }: { code: string; label: string }) {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const actions = useCorrActions(code);
  const send = useSendTo(code);
  const conv = useQuery({
    queryKey: ["correspondence", code, label, "conversation"],
    queryFn: () => api<ConversationView>(`proceedings/${code}/correspondence/${label}/conversation`),
  });
  if (conv.isPending) return <Skeleton active className="corr-pad" />;
  if (conv.isError) return <Alert className="corr-notice" type="error" showIcon title={conv.error.message} />;
  const c = conv.data;

  const threadLinks = c.links.filter((e) => e.type !== "related");
  const outgoing = (l: string) => threadLinks.filter((e) => e.source === l);
  const replies = (l: string) => threadLinks.filter((e) => e.target === l);
  const depth = (l: string, seen = new Set<string>()): number => {
    if (seen.has(l)) return 0;
    seen.add(l);
    const parent = outgoing(l).find((e) => e.target)?.target;
    return parent ? 1 + depth(parent, seen) : 0;
  };

  return (
    <>
      <PanelSection title="Messages in this thread" count={c.messages.length}>
        {c.conversation_id && <div className="corr-side-pad">Search this thread with <code>thread:{c.conversation_id}</code>.</div>}
        <div className="corr-thread" role="list" aria-label="Messages in this thread">
          {menu}
          {c.messages.map((m) => {
            const out = outgoing(m.label);
            const reps = replies(m.label);
            const related = c.links.filter((e) => e.type === "related" && (e.source === m.label || e.target === m.label));
            const missing = out.filter((e) => !e.target);
            const secondary = joined([
              ...out.map((e, i) => <Relation key={i} code={code} e={e} />),
              reps.length > 0 && (
                <span key="replies">
                  replied to by{" "}
                  <span className="mono">
                    {reps.map((e, i) => (
                      <Fragment key={e.source}>
                        {i > 0 && ", "}
                        <MessageRef code={code} label={e.source} />
                      </Fragment>
                    ))}
                  </span>
                  {reps.length > 1 && " (branches)"}
                </span>
              ),
              ...related.map((e, i) => (
                <span key={`r${i}`} title={e.note}>
                  <span className="dot warn" /> same Message-ID as{" "}
                  <span className="mono">
                    {(e.source === m.label ? e.target : e.source) && (
                      <MessageRef code={code} label={(e.source === m.label ? e.target : e.source)!} />
                    )}
                  </span>
                </span>
              )),
              m.attachment_count > 0 && (
                <span key="att" className="num">
                  <PaperClipOutlined aria-hidden /> {m.attachment_count}
                </span>
              ),
            ]);
            return (
              <div
                role="listitem"
                key={m.label}
                {...bind(() =>
                  messageMenuItems(code, m, {
                    onOpen: () => navigate(`/c/${code}/correspondence/${m.label}`),
                    sendTo: send.submenu({ label: m.label, title: m.subject || m.label, emailLabel: m.label, isEmail: true }),
                    onDelete: () => actions.deleteItem(m.label, "The email"),
                    message,
                  }),
                )}
              >
                <ListRow
                  data-thread-label={m.label}
                  selected={m.current}
                  withLinks
                  className={`corr-depth-${Math.min(depth(m.label), 4)}`}
                  onClick={() => !m.current && navigate(`/c/${code}/correspondence/${m.label}`)}
                  aria-label={`${m.label}, ${m.from.map((p) => p.name || p.address).join(", ")}${missing.length ? ", missing parent" : ""}`}
                  title={m.from.map((p) => p.name || p.address).join(", ") || "(no sender)"}
                  meta={<span className="num">{formatDate(m.sent_at_reported.slice(0, 10), "No date")}</span>}
                  trailing={<span className="mono">{m.label}</span>}
                  secondary={secondary ?? <span className="muted">{m.subject || "(no subject)"}</span>}
                />
              </div>
            );
          })}
        </div>
      </PanelSection>
      {send.node}
      {c.missing.length > 0 && (
        <PanelSection title="Not in this case" count={c.missing.length}>
          {c.missing.map((m) => (
            <div key={m.reference} className="corr-missing">
              <span className="dot warn" /> <span className="mono corr-break">{m.reference}</span>
              {m.note && <div className="corr-note">{m.note}</div>}
            </div>
          ))}
        </PanelSection>
      )}
    </>
  );
}

/** Another message in the thread, as a link to it. */
function MessageRef({ code, label }: { code: string; label: string }) {
  return (
    <RefLink to={correspondenceUrl(code, label)} title="Open this message">
      {label}
    </RefLink>
  );
}

function Relation({ code, e }: { code: string; e: Link }) {
  const verb = e.type === "forward" ? "forwards" : "replies to";
  return (
    <span title={e.note || undefined}>
      {e.target ? (
        <>
          {verb}{" "}
          <span className="mono">
            <MessageRef code={code} label={e.target} />
          </span>
        </>
      ) : (
        <>
          <span className="dot warn" /> {verb} missing parent{" "}
          <span className="mono" title={e.missing_reference ?? undefined}>
            {truncate(e.missing_reference ?? "", 24)}
          </span>
        </>
      )}
      {e.basis === "heuristic" && " (proposed)"}
      {e.confidence < 1 && e.basis === "header" && " (candidate)"}
    </span>
  );
}

/** Items separated by a grey middle dot; null when there are none. */
function joined(items: (ReactNode | false)[]) {
  const shown = items.filter(Boolean) as ReactNode[];
  if (!shown.length) return null;
  return shown.map((x, i) => (
    <Fragment key={i}>
      {i > 0 && <span className="muted"> · </span>}
      {x}
    </Fragment>
  ));
}

function truncate(s: string, n: number) {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}
