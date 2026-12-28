import { Button } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { bytes, coverage, DATE_ORDER_OPTIONS, PlatformMark, plural, runStatusLabel, StatusMark, utc } from "./format";
import { IntegritySection } from "./integrity/IntegritySection";
import { ChangesModal } from "./profiles/ChangesModal";
import type { ChatDetail } from "./types";

const VIEWABLE = new Set(["ready", "needs_review"]);
const dateOrderLabel = (o: string) => DATE_ORDER_OPTIONS.find((d) => d.value === o)?.label ?? o;

/** Right panel, Source tab: the export, its original file, the parse shown, warnings, people, parses. */
export function SourcePanel({
  code,
  detail: d,
  onSender,
}: {
  code: string;
  detail: ChatDetail;
  onSender: (name: string) => void;
}) {
  const used = d.parse?.settings;
  const member = used?.member_name ?? d.member_name;
  const historical = d.parse?.current === false;
  const stats = (historical ? d.parse?.stats : d.stats) ?? {};
  const zone = used?.timezone ?? d.timezone;
  const [comparing, setComparing] = useState(false);
  // Compare the reading shown with the one before it, when there is one.
  const shown = d.parse?.generation ?? null;
  const canCompare = shown != null && d.parses.some((r) => VIEWABLE.has(r.status) && r.generation < shown);
  return (
    <>
      <PanelSection title="Chat">
        <PropertyList labelWidth={96}>
          <Prop label="Title">{d.title || d.item_title}</Prop>
          <Prop label="Platform">
            <PlatformMark platform={d.platform} label={d.platform_label} />
          </Prop>
          <Prop label={historical ? "Latest status" : "Status"}>
            <StatusMark status={d.status} label={d.pending ? "Reading a new parse" : d.status_label} running={d.pending} />
          </Prop>
          <Prop label="Evidence">
            <RefLink to={evidenceUrl(code, d.label)} title="Open in the evidence register">
              <span className="id">{d.label}</span>
            </RefLink>
            <span className="muted"> v{d.version}</span>
          </Prop>
          {d.flags.length > 0 && (
            <Prop label="Flags">
              {d.flags.map((f) => (
                <span key={f.code} className="chat-status chat-flag">
                  <span className={`dot ${f.code.startsWith("privilege") ? "m-privileged" : "m-warn"}`} aria-hidden /> {f.label}
                </span>
              ))}
            </Prop>
          )}
          <Prop label="Messages">{d.message_count.toLocaleString()}</Prop>
          <Prop label="Covers">{coverage(d.coverage_start, d.coverage_end)} (UTC)</Prop>
          <Prop label="Timezone">
            {zone}{" "}
            {!historical && zone === d.timezone && <span className="chat-status">
              <span className={`dot ${d.timezone_confirmed ? "m-ok" : "m-warn"}`} aria-hidden />{" "}
              {d.timezone_confirmed ? "confirmed" : "assumed"}
            </span>}
          </Prop>
        </PropertyList>
      </PanelSection>

      <PanelSection title="Original file">
        <PropertyList labelWidth={96}>
          <Prop label="Name">{d.original.name}</Prop>
          <Prop label="sha256">
            <span className="mono chat-hash">{d.original.sha256}</span>
          </Prop>
          <Prop label="Size">
            {bytes(d.original.size)} <span className="muted">· {d.original.media_type}</span>
          </Prop>
          {member && <Prop label="Chat file">{member}</Prop>}
          <Prop label="Working copy">
            {d.working_copy ? (
              <>
                <span className="mono chat-hash">{d.working_copy.sha256}</span>
                <span className="muted"> · {bytes(d.working_copy.size)}</span>
              </>
            ) : (
              <span className="muted">not built yet</span>
            )}
          </Prop>
          {d.attachments_linked > 0 && <Prop label="Attachments">{plural(d.attachments_linked, "linked file")}</Prop>}
        </PropertyList>
      </PanelSection>

      <PanelSection title={historical ? `Parse shown (older, generation ${shown})` : "Parse shown"}>
        {d.parse ? (
          <PropertyList labelWidth={96}>
            <Prop label="Generation">
              <span className="num">{d.parse.generation}</span>
              <span className="muted"> · {d.parse.current ? "current" : "older"}</span>
            </Prop>
            <Prop label={historical ? "Status of this reading" : "Status"}>
              <StatusMark status={d.parse.status} label={runStatusLabel(d.parse.status)} />
            </Prop>
            <Prop label="Finished">{utc(d.parse.finished_at) ?? "—"}</Prop>
            {used && (
              <>
                <Prop label="Parser">
                  <span className="mono">{used.parser_version}</span>
                </Prop>
                <Prop label="Format">
                  {d.profiles.find((p) => p.key === used.profile_key)?.label ?? used.profile_key}
                  {used.profile_version != null && <span className="muted"> · version {used.profile_version}</span>}
                </Prop>
                <Prop label="Timezone">{used.timezone}</Prop>
                <Prop label="Date order">{dateOrderLabel(used.date_order)}</Prop>
                <Prop label="Owner">{used.self_name || <span className="muted">not set</span>}</Prop>
                {used.member_name && <Prop label="Chat file">{used.member_name}</Prop>}
                <Prop label="Encoding">{used.encoding || "—"}</Prop>
                <Prop label="Format sha256">
                  <span className="mono chat-hash">{used.spec_sha256}</span>
                </Prop>
              </>
            )}
            {stats.companions && (
              <Prop label="Folder files">
                {stats.companions.imported} imported, {stats.companions.existing} already stored, {stats.companions.failed} failed
              </Prop>
            )}
            {stats.lines != null && <Prop label="Lines">{stats.lines.toLocaleString()}</Prop>}
            {!!stats.unrecognised && <Prop label="Unrecognised">{plural(stats.unrecognised, "line")}</Prop>}
            {stats.date_reason && <Prop label="Date reading">{stats.date_reason}</Prop>}
            {!!stats.media_referenced && (
              <Prop label="Media">
                {plural(stats.media_referenced, "file")} named
                {stats.media_missing ? `, ${stats.media_missing} not included` : ""}
              </Prop>
            )}
          </PropertyList>
        ) : (
          <p className="muted">{d.status === "failed" && !d.pending ? "Reading failed. See Warnings below." : "Not read yet."}</p>
        )}
      </PanelSection>

      <PanelSection title={historical ? "Warnings for the latest reading" : "Warnings"} count={d.warnings.length} defaultOpen={d.warnings.length > 0}>
        {d.warnings.length === 0 ? (
          <p className="muted">None.</p>
        ) : (
          <ul className="chat-warnings">
            {d.warnings.map((w, i) => (
              <li key={i}>
                <span className={`dot ${w.code === "failed" ? "m-err" : "m-warn"}`} aria-hidden />
                <span>
                  {w.message}
                  {w.count != null && w.count > 1 && <span className="muted"> ({w.count.toLocaleString()})</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <IntegritySection code={code} label={d.label} version={d.version} gen={shown ?? undefined} />

      {d.also_in.count > 0 && (
        <PanelSection title="Also in other chats" count={d.also_in.count}>
          <p className="muted chat-small">
            {d.also_in.count.toLocaleString()} of {plural(d.message_count, "message")} here{" "}
            {d.also_in.count === 1 ? "is" : "are"} also in other chats of this proceeding (the same Teams message in
            more than one file). Each file keeps its own copy.
          </p>
          <ul className="chat-people">
            {d.also_in.chats.map((c) => (
              <li key={c.label}>
                <RefLink to={chatUrl(code, c.label)} title={`Open ${c.label}`}>
                  {c.title || c.label}
                </RefLink>
                <span className="muted num chat-people-count">{plural(c.count, "message")}</span>
              </li>
            ))}
          </ul>
        </PanelSection>
      )}

      <PanelSection title="Participants" count={d.participants.length}>
        {d.participants.length === 0 ? (
          <p className="muted">None found.</p>
        ) : (
          <ul className="chat-people">
            {d.participants.map((p) => (
              <li key={`${p.name}|${p.phone}`}>
                <Button
                  type="link"
                  size="small"
                  className="chat-person"
                  title={`Show only messages from ${p.name}`}
                  onClick={() => onSender(p.name)}
                >
                  {p.name || "(no name)"}
                </Button>
                {p.phone && <span className="muted"> {p.phone}</span>}
                {p.handle && <span className="muted chat-hash"> {p.handle}</span>}
                {p.is_self && <span className="chat-owner"> · owner</span>}
                <span className="muted num chat-people-count">{p.message_count.toLocaleString()}</span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Parses" count={d.parses.length} defaultOpen={d.parses.length > 1}>
        <ul className="chat-parses">
          {d.parses.map((r) => {
            const viewing = r.id === d.parse?.id;
            const isCurrent = viewing ? d.parse?.current : false;
            return (
              <li key={r.id} aria-current={viewing ? "true" : undefined}>
                {VIEWABLE.has(r.status) && !viewing ? (
                  <RefLink to={chatUrl(code, d.label, { v: d.version, gen: r.generation })}>
                    Generation {r.generation}
                  </RefLink>
                ) : (
                  <span className={viewing ? "chat-parse-viewing" : undefined}>Generation {r.generation}</span>
                )}{" "}
                <StatusMark status={r.status} label={runStatusLabel(r.status)} running={r.status === "running"} />
                {viewing && <span className="muted"> · shown{isCurrent ? ", current" : ""}</span>}
                {r.finished_at && <div className="muted chat-small">{utc(r.finished_at)}</div>}
                {r.error && <div className="muted chat-small">{r.error}</div>}
              </li>
            );
          })}
        </ul>
        {canCompare && (
          <Button size="small" onClick={() => setComparing(true)}>
            What changed from the reading before…
          </Button>
        )}
        {historical && (
          <RefLink to={chatUrl(code, d.label, { v: d.version })}>Show the current parse</RefLink>
        )}
      </PanelSection>
      {comparing && (
        <ChangesModal
          chat={{ code, label: d.label, v: d.version }}
          version={d.version}
          to={shown}
          profiles={d.profiles}
          onClose={() => setComparing(false)}
        />
      )}
    </>
  );
}
