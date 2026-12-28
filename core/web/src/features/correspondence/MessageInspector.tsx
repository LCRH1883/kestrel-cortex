import { RecordLinks, personLink } from "../links/RecordLinks";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton, Typography } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { messageError, useMessage } from "./MessageDetail";
import { bytes, type MimePartRow } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

/** Parts in tree order (depth first), each with its depth, for an indented flat list. */
function ordered(parts: MimePartRow[], parent: string | null = null, depth = 0): [MimePartRow, number][] {
  return parts
    .filter((p) => p.parent === parent)
    .flatMap((p) => [[p, depth] as [MimePartRow, number], ...ordered(parts, p.path, depth + 1)]);
}

function MimePart({ code, p, depth }: { code: string; p: MimePartRow; depth: number }) {
  return (
    <div className={`corr-part corr-depth-${Math.min(depth, 4)}`}>
      <div>
        <span className="mono muted">{p.path}</span> <span className="mono">{p.content_type}</span>
      </div>
      <div className="muted corr-part-meta">
        {[p.role.replace("_", " "), p.filename, p.size != null ? bytes(p.size) : null].filter(Boolean).join(" · ")}
        {p.child && (
          <>
            {" → "}
            <RefLink
              to={p.child.kind === "email" ? correspondenceUrl(code, p.child.label) : evidenceUrl(code, p.child.label)}
              title={p.child.kind === "email" ? "Open this message" : "Open the evidence details"}
            >
              <span className="mono">{p.child.label}</span>
            </RefLink>
          </>
        )}
      </div>
      {p.content_type_detected && p.content_type_detected !== p.content_type && (
        <div className="corr-part-meta">
          <span className="dot warn" /> detected <span className="mono">{p.content_type_detected}</span>
        </div>
      )}
      {p.filename_raw && p.filename_raw !== p.filename && (
        <div className="corr-part-meta">
          <span className="dot warn" /> declared “{p.filename_raw}”
        </div>
      )}
      {p.note && (
        <div className="corr-part-meta">
          <span className="dot warn" /> {p.note}
        </div>
      )}
    </div>
  );
}

/** Right panel, Details tab (was the Inspector drawer): hashes, copies, MIME structure, parser problems, raw headers. */
export function MessageInspector({ code, label, active, onFilingHistory }: {
  code: string; label: string; active: boolean; onFilingHistory?: () => void;
}) {
  const detail = useMessage(code, label);
  const raw = useQuery({
    queryKey: ["correspondence", code, label, "headers"],
    queryFn: () => api<{ raw: string }>(`proceedings/${code}/correspondence/${label}/headers`),
    enabled: active,
  });
  if (detail.isPending) return <Skeleton active className="corr-pad" />;
  if (detail.isError)
    return <Alert className="corr-notice" type="error" showIcon title={messageError(detail.error, code, label)} />;
  const d = detail.data;

  return (
    <>
      <PanelSection title="Original" extra={<RecordLinks code={code} source={`mail:${label}`} links={
        d.participants.flatMap(p => p.party_verified && p.party ? [personLink(code, p.party.id, p.party.name)] : [])
      } />}>
        {onFilingHistory && <Button size="small" className="corr-history-button" onClick={onFilingHistory}>Open filing history</Button>}
        <PropertyList labelWidth={96}>
          <Prop label="File">{d.native.original_name}</Prop>
          <Prop label="Stored as">
            {d.native.media_type} · <span className="num">{bytes(d.native.size)}</span> · version {d.native.version}
          </Prop>
          <Prop label="SHA-256">
            <Typography.Text copyable={{ text: d.native.sha256 }} className="mono corr-break">
              {d.native.sha256}
            </Typography.Text>
          </Prop>
          <Prop label="Stored at">
            <span className="num">{formatDateTime(d.native.stored_at)}</span>
          </Prop>
          <Prop label="Parser">
            {d.parser_version} · {d.parse_status !== "parsed" && <span className={`dot ${d.parse_status === "partial" ? "warn" : "error"}`} />}{" "}
            {d.parse_status_label}
            {d.parse_message && <div className="muted">{d.parse_message}</div>}
          </Prop>
          <Prop label="Message-ID">
            {d.message_id_raw ? (
              <span className="mono">{d.message_id_raw}</span>
            ) : (
              <span>
                <span className="dot warn" /> none in headers
              </span>
            )}
          </Prop>
          <Prop label="Date as sent">{d.sent_at_raw || null}</Prop>
          <Prop label="Received">
            <span className="num">{formatDateTime(d.received_at, { fallback: "Not recorded" })}</span>
          </Prop>
        </PropertyList>
      </PanelSection>

      <PanelSection title="Where it came from" count={d.occurrences.length}>
        {d.occurrences.map((o) => (
          <div key={o.acquisition_id} className="corr-occ">
            <div>
              <span className={`dot ${o.native ? "ok" : "warn"}`} /> {o.native ? "Original" : "Derived copy"} · {o.derivation_label}
            </div>
            <div className="corr-note">
              {o.container_label ? (
                <>
                  <RefLink to={evidenceUrl(code, o.container_label)} title="Open the container's evidence details">
                    <span className="mono">{o.container_label}</span>
                  </RefLink>{" "}
                  · {o.archive_locator}
                </>
              ) : (
                o.original_filename
              )}
              {o.received_from && ` · from ${o.received_from}`}
              <div className="num">Imported {formatDateTime(o.imported_at)}</div>
            </div>
          </div>
        ))}
      </PanelSection>

      <PanelSection title="Parts of the message" count={d.parts.length}>
        {d.parts.length ? (
          <div role="list" aria-label="MIME parts">
            {ordered(d.parts).map(([p, depth]) => (
              <div role="listitem" key={p.path}>
                <MimePart code={code} p={p} depth={depth} />
              </div>
            ))}
          </div>
        ) : (
          <span className="muted">Not parsed.</span>
        )}
      </PanelSection>

      <PanelSection title="Reading problems" count={d.defects.length}>
        {d.defects.length === 0 ? (
          <span className="muted">None recorded.</span>
        ) : (
          d.defects.map((x) => (
            <div key={`${x.path}-${x.defect}-${x.detail}`} className="corr-defect">
              <span className="dot warn" /> <span className="mono">{x.path}</span> {x.defect}
              {x.detail && <div className="corr-note">{x.detail}</div>}
            </div>
          ))
        )}
      </PanelSection>

      <PanelSection title="Headers as received" defaultOpen={false}>
        <pre className="corr-raw">{raw.data?.raw ?? (raw.isError ? raw.error.message : "Loading…")}</pre>
      </PanelSection>
    </>
  );
}
