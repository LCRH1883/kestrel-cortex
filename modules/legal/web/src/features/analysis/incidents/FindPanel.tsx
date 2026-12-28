import { FilePdfOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { sourceWhere } from "@caseorg/core-web/features/chronology/types";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import {
  dateParts,
  incidentApi,
  isCommon,
  roleLabel,
  writeError,
  type FindCommonRow,
  type FindEventRow,
  type FindKind,
  type IncidentRole,
} from "./api";

export const FIND_LABEL: Record<FindKind, string> = {
  earlier: "Find earlier context",
  later: "Find later accounts",
  common: "Find common evidence",
};

const INTRO: Record<FindKind, string> = {
  earlier:
    "Events visible in this case, dated before the first core event, that share a person, a source passage or a recorded relationship with a member. A shared link is a reason to look, not a finding of cause.",
  later:
    "Later accounts of the member events, and later events that share a person, source or relationship. Placed by the date each was recorded.",
  common:
    "Other incidents whose events share a visible source passage with this one. Open them together on the map to inspect each connection.",
};

interface Props {
  code: string;
  localId: string;
  kind?: FindKind;
  compare: string[];
  mode?: string;
  memberEventIds: Set<number>;
  selectedEvent?: number;
  onKind: (k: FindKind) => void;
  onSelectEvent: (id: number) => void;
  onAdded: () => void;
}

/** Right panel "Find": the chosen finder's results, each with its reasons and an "Add as …" button. */
export function FindPanel({ code, localId, kind, compare, mode, memberEventIds, selectedEvent, onKind, onSelectEvent, onAdded }: Props) {
  const { message } = AntApp.useApp();
  const src = useSourceParams();
  const result = useQuery({
    queryKey: ["incident-find", code, localId, kind, compare.join(","), mode ?? ""],
    queryFn: () => incidentApi.find(code, localId, kind!, compare, mode),
    enabled: !!kind,
    retry: false,
  });
  const add = useMutation({
    mutationFn: ({ eventId, role }: { eventId: number; role: IncidentRole }) =>
      incidentApi.addMember(code, localId, { event_id: eventId, role }),
    onSuccess: (_r, v) => {
      message.success(`Added as ${roleLabel(v.role).toLowerCase()}.`);
      onAdded();
    },
    onError: (e) => message.error(writeError(e)),
  });

  return (
    <div className="inc-find">
      <div className="an-pad">
        <PickMenu label="Find" outlined value={kind ?? ""} onChange={(v) => v && onKind(v as FindKind)}
          options={[
            ...(kind ? [] : [{ value: "", label: "Choose…" }]),
            { value: "earlier", label: "Earlier context" },
            { value: "later", label: "Later accounts" },
            { value: "common", label: "Common evidence" },
          ]} />
      </div>
      {!kind ? (
        <p className="an-pad an-note">Choose a finder. Results are suggestions to review; nothing is added until you choose to.</p>
      ) : (
        <PanelSection title={FIND_LABEL[kind]} count={result.data?.rows.length}>
          <p className="an-pad an-note">{INTRO[kind]}</p>
          {result.isPending ? (
            <div className="u5-pad"><Skeleton active paragraph={{ rows: 3 }} /></div>
          ) : result.isError ? (
            <Alert
              type={result.error instanceof ApiError && result.error.status === 501 ? "info" : "error"}
              showIcon
              banner
              title={
                result.error instanceof ApiError && result.error.status === 501
                  ? "This finder is not available on the server yet."
                  : (result.error as Error).message
              }
            />
          ) : result.data.rows.length === 0 ? (
            <p className="an-pad an-none">{result.data.message ?? "Nothing found within what this case may see."}</p>
          ) : (
            <ul className="inc-find-list">
              {result.data.rows.map((row, i) =>
                isCommon(row) ? (
                  <CommonRow key={`c-${row.incident.id}`} row={row} />
                ) : (
                  <EventRow
                    key={`e-${row.event?.id ?? "x"}-${row.account?.id ?? i}`}
                    row={row}
                    isMember={!!row.event && memberEventIds.has(row.event.id)}
                    selected={!!row.event && row.event.id === selectedEvent}
                    adding={add.isPending && add.variables?.eventId === row.event?.id}
                    onAdd={(eventId, role) => add.mutate({ eventId, role })}
                    onSelect={onSelectEvent}
                    onOpenSource={(s) => src.open({ label: s.label, v: s.version, page: s.page_start ?? 1, anchor: s.anchor_id })}
                  />
                ),
              )}
            </ul>
          )}
          {result.data?.truncated && <p className="an-pad an-note">Showing the first results only.</p>}
        </PanelSection>
      )}
    </div>
  );
}

function EventRow({
  row,
  isMember,
  selected,
  adding,
  onAdd,
  onSelect,
  onOpenSource,
}: {
  row: FindEventRow;
  isMember: boolean;
  selected: boolean;
  adding: boolean;
  onAdd: (eventId: number, role: IncidentRole) => void;
  onSelect: (id: number) => void;
  onOpenSource: (s: { label: string; version: number; page_start: number | null; anchor_id: number }) => void;
}) {
  const e = row.event;
  const a = row.type === "account" || (!e && row.account) ? row.account : undefined;
  const role = row.suggested_role ?? "context";
  const d = e ? dateParts(e) : null;
  const eventLine =
    e && d ? (
      <>
        <span className={`num inc-date${d.uncertain ? " is-uncertain" : ""}`}>{d.label}</span>{" "}
        {d.notes.map((n) => (
          <span key={n} className="inc-uncertain">
            {n}{" "}
          </span>
        ))}
        <button type="button" className="inc-link-text" onClick={() => onSelect(e.id)}>
          {e.description}
        </button>
        {e.disputed && <> <StatusChip tone="warn">Disputed</StatusChip></>}
      </>
    ) : null;
  return (
    <li className={`inc-find-row${selected ? " is-selected" : ""}`}>
      {a ? (
        <>
          <div>
            <span className="inc-strong">{a.relation_label ?? "Later account"}</span>
            {a.recorded_on && <span className="num"> · recorded {formatDate(a.recorded_on)}</span>}
            {a.party && <span> · {a.party.name}</span>}
            {a.source_text && <span className="cl-meta"> · {a.source_text}</span>}
          </div>
          {a.wording && <div className="inc-quote">“{a.wording}”</div>}
          {eventLine && (
            <div className="cl-meta">
              Describes {a.date_label ? <span className="num">{dateText(a.date_label)}</span> : null}
              {a.date_label && e && a.date_label !== e.date_label ? ` (the event is dated ${dateText(e.date_label)})` : ""}:{" "}
              {e && (
                <button type="button" className="inc-link-text" onClick={() => onSelect(e.id)}>
                  {e.description}
                </button>
              )}
            </div>
          )}
        </>
      ) : (
        <div>{eventLine}</div>
      )}
      {row.why?.length > 0 && (
        <ul className="inc-why" aria-label="Why it is suggested">
          {row.why.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <div className="inc-find-actions">
        {e &&
          !a &&
          (isMember ? (
            <span className="cl-meta">Already in this incident</span>
          ) : (
            <Button size="small" loading={adding} onClick={() => onAdd(e.id, role)}>
              Add as {roleLabel(role).toLowerCase()}
            </Button>
          ))}
        {a && isMember && <span className="cl-meta">An account of a member event</span>}
        {a?.source && (
          <button type="button" className="tl-link" onClick={() => onOpenSource(a.source!)}>
            <FilePdfOutlined aria-hidden /> {a.source.label} {sourceWhere(a.source)}
          </button>
        )}
      </div>
    </li>
  );
}

function CommonRow({ row }: { row: FindCommonRow }) {
  const href = row.map_href.replace(/^https?:\/\/[^/]+/, "");
  return (
    <li className="inc-find-row">
      <div>
        <span className="chr-cases">{row.incident.case}</span> <span className="id">{row.incident.local_id}</span>{" "}
        {row.incident.label}
      </div>
      <ul className="inc-why" aria-label="Shared sources">
        {row.shared.map((s) => (
          <li key={s.anchor_id}>
            Shares source {s.label}
            {s.pages ? ` ${s.pages}` : ""}
          </li>
        ))}
      </ul>
      <div className="inc-find-actions">
        <Link to={href}>Open both on the map</Link>
      </div>
    </li>
  );
}
