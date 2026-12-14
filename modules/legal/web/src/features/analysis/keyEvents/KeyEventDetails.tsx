import { DeleteOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Popconfirm, Select, Skeleton } from "antd";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { propositionUrl } from "@caseorg/ui/links/urls";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { api } from "@caseorg/api-client/api";
import { matrixQuery } from "../api";
import type { KeyEventDetail, KeyEventReviewPayload, KeyEventsResponse, Priority } from "../insights/types";
import { analysisHref } from "../selection";
import { NEEDS_RATIONALE, PRIORITIES, PRIORITY_TEXT, reviewApi } from "./api";
import { betweennessText, bridgesText, disputeText, MEANING, sourcesText } from "./format";
import { IssueCoverage } from "./KeyEventsTable";
import { appPath, PriorityMark } from "./ui";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

interface Props {
  code: string;
  detail?: KeyEventDetail;
  loading: boolean;
  error?: Error | null;
  list?: KeyEventsResponse;
  compare: string[];
  mode: "union" | "strict";
  onSelect: (id: number) => void;
}

/** Right panel "Details": the selected event's indicators (each with its plain meaning), its linked events, and the
 * user's priority review, which is stored and shown apart from every indicator. */
export function KeyEventDetails({ code, detail, loading, error, list, compare, mode, onSelect }: Props) {
  if (error) {
    const msg = error instanceof ApiError && error.status === 404 ? "This event is not visible in this case." : error.message;
    return <Alert type="error" showIcon banner title={msg} />;
  }
  if (loading) return <Skeleton active style={{ padding: 12 }} />;
  if (!detail) {
    return (
      <PanelSection title="How to read this page">
        <div className="an-pad">
          <p className="an-note">
            Select an event to see each indicator with what it means, the events it is joined to, and your priority.
          </p>
          {list && (
            <ul className="an-note ke-limits">
              {list.limits.map((l, i) => (
                <li key={i}>{l}</li>
              ))}
            </ul>
          )}
        </div>
      </PanelSection>
    );
  }
  const m = detail.metrics;
  const src = sourcesText(m.sources);
  const ctx = { compare, mode };
  return (
    <div className="ke-details">
      <PanelSection title="Event">
        <div className="an-pad">
          <div className="an-title">{detail.event.description}</div>
          <PropertyList labelWidth={92}>
            <Prop label="Date">{detail.event.date_label || "Unknown"}</Prop>
            <Prop label="Cases">
              <span className="mono">{detail.event.cases.join(" · ")}</span>
            </Prop>
            {detail.event.disputed && <Prop label="Dispute">Disputed</Prop>}
            <Prop label="Incidents">
              {detail.incidents.length
                ? detail.incidents.map((i, k) => (
                    <span key={i.local_id}>
                      {k > 0 && ", "}
                      <Link to={analysisHref(code, "incidents", { ...ctx, incident: i.local_id })}>
                        {i.local_id} · {i.label}
                      </Link>
                    </span>
                  ))
                : null}
            </Prop>
            <Prop label="Your priority">
              <PriorityMark priority={detail.review?.priority} />
            </Prop>
          </PropertyList>
          <p className="ke-explain" data-testid="ke-explanation">
            {detail.explanation}
          </p>
          <div className="an-actions">
            <Link to={appPath(detail.map_href)}>Open on the map</Link>
            <Link to={appPath(detail.timeline_href)}>Open on the timeline</Link>
          </div>
        </div>
      </PanelSection>

      <PanelSection title="Your priority">
        <ReviewForm
          key={`${detail.event.id}-${detail.review?.id ?? "new"}-${detail.review?.revision ?? 0}`}
          code={code}
          eventId={detail.event.id}
          review={detail.review}
          directClaims={m.issue_coverage.direct_claims}
        />
      </PanelSection>

      <PanelSection title="Indicators">
        <div className="an-pad">
          <p className="an-note">Each value is a separate indicator of this projection. None is a measure of importance or truth.</p>
          <PropertyList labelWidth={120}>
            <Indicator label="Issue coverage" meaning={MEANING.issue_coverage}>
              <IssueCoverage code={code} m={m} />
              {m.issue_coverage.direct_elements.length > 0 && (
                <span className="ke-sub">
                  {m.issue_coverage.direct_elements.map((e) => `${e.claim} ${e.label}`).join("; ")}
                </span>
              )}
              {!!m.issue_coverage.claim_level?.length && (
                <span className="ke-sub" data-testid="ke-claim-level">
                  Allegation-level links with no element (not counted as elements):{" "}
                  {m.issue_coverage.claim_level.map((x, i) => (
                    <Fragment key={x.claim}>
                      {i > 0 && "; "}
                      {x.claim} through{" "}
                      {x.propositions.map((p, j) => (
                        <Fragment key={p}>
                          {j > 0 && ", "}
                          <RefLink to={propositionUrl(code, p)}>
                            <span className="id">{p}</span>
                          </RefLink>
                        </Fragment>
                      ))}
                    </Fragment>
                  ))}
                </span>
              )}
            </Indicator>
            <Indicator label="Connected events" meaning={MEANING.degree}>
              {m.degree}
            </Indicator>
            <Indicator label="Betweenness" meaning={MEANING.betweenness}>
              {betweennessText(m.betweenness)}
            </Indicator>
            <Indicator label="Joins parts" meaning={MEANING.articulation}>
              {m.articulation ? "Yes, an articulation point" : "No"}
            </Indicator>
            <Indicator label="Connected part" meaning={MEANING.component}>
              {`Part ${m.component.id} · ${m.component.size} ${m.component.size === 1 ? "event" : "events"}`}
            </Indicator>
            <Indicator label="Incidents joined" meaning={MEANING.bridges}>
              {bridgesText(m) || "None"}
            </Indicator>
            <Indicator label="Sources" meaning={MEANING.sources}>
              {src.main}
              {src.sub && <span className="ke-sub">{src.sub}</span>}
            </Indicator>
            <Indicator label="Dispute" meaning={MEANING.dispute}>
              {disputeText(m)}
            </Indicator>
            <Indicator label="Cases" meaning={MEANING.cross_case}>
              {m.cross_case.cases.join(" · ") || "—"}
            </Indicator>
          </PropertyList>
        </div>
      </PanelSection>

      <PanelSection title="Gaps" count={m.gaps.length}>
        {m.gaps.length === 0 ? (
          <div className="an-pad an-none">No gaps listed for this event.</div>
        ) : (
          <ul className="an-pad an-gaps">
            {m.gaps.map((g) => (
              <li key={g.code}>
                <span className="dot warn" aria-hidden />
                <span>{g.message}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="an-pad">
          <Link to={analysisHref(code, "gaps", ctx)}>Open the gaps list</Link>
        </div>
      </PanelSection>

      <PanelSection title="Joined events" count={detail.neighbours.length}>
        {detail.neighbours.length === 0 && <div className="an-pad an-none">Not joined to another event in this projection.</div>}
        <div className="ke-neigh">
          {detail.neighbours.map((n) => (
            <ListRow
              key={n.event.id}
              title={n.event.description}
              meta={n.event.date_label}
              secondary={n.links.map((l) => `${l.label}${l.edge_ids.length > 1 ? ` (${l.edge_ids.length} links)` : ""}`).join(" · ")}
              onClick={() => onSelect(n.event.id)}
            />
          ))}
        </div>
      </PanelSection>
    </div>
  );
}

function Indicator({ label, meaning, children }: { label: string; meaning: string; children: React.ReactNode }) {
  return (
    <Prop label={label}>
      <span className="ke-ind">
        <span>{children}</span>
        <span className="ke-sub ke-ind-meaning">{meaning}</span>
      </span>
    </Prop>
  );
}

function ReviewForm({
  code,
  eventId,
  review,
  directClaims,
}: {
  code: string;
  eventId: number;
  review: KeyEventReviewPayload | null;
  directClaims: string[];
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [priority, setPriority] = useState<Priority | undefined>(review?.priority);
  const [explanation, setExplanation] = useState(review?.explanation ?? "");
  const [claim, setClaim] = useState<string | undefined>(review?.claim ?? directClaims[0]);
  const [elementIds, setElementIds] = useState<number[]>(review?.elements.map((e) => e.id) ?? []);
  const [tried, setTried] = useState(false);

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const matrix = useQuery({ ...matrixQuery(code, claim), enabled: !!claim });
  const elements = matrix.data?.claims.find((c) => c.local_id === claim)?.elements ?? [];
  // Keep elements already on the review selectable even when the matrix has not loaded.
  const elementOptions = [
    ...elements.map((e) => ({ value: e.id, label: e.label })),
    ...(review?.elements ?? [])
      .filter((e) => !elements.some((x) => x.id === e.id))
      .map((e) => ({ value: e.id, label: `${e.claim} ${e.label}` })),
  ];

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["key-events", code] });
    qc.invalidateQueries({ queryKey: ["key-event", code] });
    qc.invalidateQueries({ queryKey: ["analysis-overview", code] });
  };
  const save = useMutation({
    mutationFn: () => {
      const body = { priority, explanation: explanation.trim(), claim: claim ?? null, element_ids: elementIds };
      return review
        ? reviewApi.update(code, review.id, { ...body, revision: review.revision })
        : reviewApi.create(code, { ...body, event_id: eventId });
    },
    onSuccess: () => {
      message.success("Priority saved. No indicator changed.");
      refresh();
    },
    onError: (e: Error) => {
      if (e instanceof ApiError && e.status === 409) {
        message.error(
          review
            ? "This priority changed elsewhere. The latest version is now shown; make your change again."
            : "This event already has a priority. The existing one is now shown.",
        );
        refresh();
      } else message.error(e.message);
    },
  });
  const remove = useMutation({
    mutationFn: () => reviewApi.remove(code, review!.id),
    onSuccess: () => {
      message.success("Priority cleared.");
      refresh();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const needsRationale = !!priority && NEEDS_RATIONALE.has(priority);
  const missingRationale = needsRationale && !explanation.trim();
  const submit = () => {
    setTried(true);
    if (!priority || missingRationale) return;
    save.mutate();
  };
  const claimOptions = (claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }));

  return (
    <form
      className="ke-form"
      aria-label="Your priority for this event"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="an-note">
        Your own judgement, kept apart from the indicators. Saving it changes no indicator, event, date or evidence.
      </p>
      <label htmlFor="ke-priority">Priority</label>
      <Select
        id="ke-priority"
        size="small"
        placeholder="Choose a priority"
        value={priority}
        onChange={(v: Priority) => setPriority(v)}
        options={PRIORITIES.map((p) => ({ value: p, label: PRIORITY_TEXT[p].label }))}
        optionRender={(o) => <PriorityMark priority={o.value as Priority} />}
      />
      {tried && !priority && <span className="ke-form-err">Choose a priority.</span>}
      <label htmlFor="ke-explanation" className={needsRationale ? "ke-req" : undefined}>
        {needsRationale ? "Rationale (required for deferred or not material)" : "Explanation"}
      </label>
      <Input.TextArea
        id="ke-explanation"
        autoSize={{ minRows: 2, maxRows: 6 }}
        value={explanation}
        aria-invalid={tried && missingRationale}
        aria-required={needsRationale}
        placeholder={needsRationale ? "Why this event is deferred or not material" : "Why it matters to you (optional)"}
        onChange={(e) => setExplanation(e.target.value)}
      />
      {tried && missingRationale && <span className="ke-form-err">Write a rationale before saving.</span>}
      <label htmlFor="ke-claim">Allegation</label>
      <Select
        id="ke-claim"
        size="small"
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder="None"
        value={claim}
        onChange={(v: string | undefined) => {
          setClaim(v);
          setElementIds([]);
        }}
        options={claimOptions}
      />
      <label htmlFor="ke-elements">Elements</label>
      <Select
        id="ke-elements"
        size="small"
        mode="multiple"
        disabled={!claim}
        loading={matrix.isFetching}
        placeholder={claim ? "Choose elements of this allegation" : "Choose an allegation first"}
        optionFilterProp="label"
        value={elementIds}
        onChange={(v: number[]) => setElementIds(v)}
        options={elementOptions}
      />
      <div className="an-actions">
        <Button size="small" type="primary" htmlType="submit" loading={save.isPending}>
          {review ? "Save priority" : "Set priority"}
        </Button>
        {review && (
          <Popconfirm
            title="Clear your priority for this event?"
            description="Indicators are not changed."
            okText="Clear"
            onConfirm={() => remove.mutate()}
          >
            <Button size="small" type="text" icon={<DeleteOutlined />} loading={remove.isPending}>
              Clear priority
            </Button>
          </Popconfirm>
        )}
      </div>
      {review && (
        <p className="an-note">
          Set by {review.reviewed_by || "you"}
          {review.updated_at ? ` · ${formatDateTime(review.updated_at)}` : ""}
        </p>
      )}
    </form>
  );
}
