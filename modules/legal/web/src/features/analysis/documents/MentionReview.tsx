import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Space } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { MentionState, readingLabel } from "./MentionTable";
import { ReviewStamp } from "./ReviewStamp";
import { mentionsApi, type ReviewRequest } from "./mentionsApi";
import {
  mentionLocation,
  personUrl,
  precisionLabel,
  segmentLabel,
  unreadReasonLabel,
  type MentionRowData,
} from "./mentionsModel";

interface Props {
  code: string;
  jobId: string;
  row: MentionRowData;
  stale: boolean;
  namesChanged: boolean;
  onRefresh: () => Promise<unknown>;
  onDecided: (action: ReviewRequest["action"]) => void;
}

export function mentionSourceUrl(code: string, row: MentionRowData): string {
  const anchor = row.decision?.anchor ?? row.open?.anchor ?? null;
  return readerUrl(code, row.source.label, row.source.version, row.source.page, { anchor });
}

export function MentionReview({ code, jobId, row, stale, namesChanged, onRefresh, onDecided }: Props) {
  const qc = useQueryClient();
  const [ruleOut, setRuleOut] = useState<number[]>([]);
  const [withdrawNotice, setWithdrawNotice] = useState<string>();

  const decide = useMutation({
    mutationFn: (body: ReviewRequest) => mentionsApi.review(code, jobId, row.id, body),
    onSuccess: async (_res, body) => {
      setRuleOut([]);
      setWithdrawNotice(undefined);
      if (body.action === "create") {
        void qc.invalidateQueries({ queryKey: ["people-across"] });
      }
      await onRefresh();
      onDecided(body.action);
    },
  });

  const withdraw = useMutation({
    mutationFn: (party: number) => mentionsApi.withdraw(code, jobId, row.id, party),
    onSuccess: async (res) => {
      setWithdrawNotice(res.withdrawn ? "This name can be offered for this person again." : "No active name rule-out remained for this person.");
      await onRefresh();
    },
  });

  const busy = decide.isPending || withdraw.isPending;
  const terminal = row.status === "decided";
  const disabled = stale || terminal || busy;
  const segment = segmentLabel(row.segment);
  const activeRuleOut = ruleOut.filter((pid) => row.candidates.some((c) => c.id === pid));
  const toggleRuleOut = (id: number, checked: boolean) => {
    setRuleOut((prev) => (checked ? [...prev, id] : prev.filter((x) => x !== id)));
  };

  return (
    <div className="di-mention-pane">
      <Space vertical style={{ width: "100%" }} size={10}>
        <RefLink to={mentionSourceUrl(code, row)}>
          {row.source.label} · v{row.source.version} · {mentionLocation(row.source)}
        </RefLink>

        <div className="di-mention-meta">
          <span role="status"><MentionState status={row.status} /></span>
          {row.kind === "name" && <span> · Mentioned (dictionary match only)</span>}
          {segment && <span> · {segment}</span>}
        </div>

        {stale && (
          <Alert type="warning" title="A newer reading exists. Run a new scan before recording decisions." />
        )}
        {namesChanged && !stale && (
          <Alert type="info" title="Approved case names changed since this scan started. Start a new scan to match new names." />
        )}
        {row.seen_before && !terminal && (
          <Alert type="info" title="An earlier review used this location. Check the surrounding text before deciding." />
        )}
        {row.status === "changed" && row.decision && (
          <Alert
            type="warning"
            title="Previously linked person is no longer offered for this name. Review and record a new decision."
            description={
              <div className="di-mention-prior">
                Earlier decision: {row.decision.outcome_label}
                {row.decision.person && (
                  <> · <RefLink to={personUrl(code, row.decision.person.id)}>{row.decision.person.name}</RefLink></>
                )}
                <ReviewStamp reviewer={row.decision.reviewer} at={row.decision.reviewed_at} />
              </div>
            }
          />
        )}

        {row.kind === "unread" ? (
          <Alert type="warning" title="This block was not scanned" description={unreadReasonLabel(row.reason)} />
        ) : (
          <div className="di-snippet" aria-label="Source passage">
            <span>{row.snippet.before}</span>
            <mark>{row.snippet.text || row.written}</mark>
            <span>{row.snippet.after}</span>
          </div>
        )}

        {row.kind === "name" && (
          <>
            {terminal && row.decision ? (
              <dl className="di-decision">
                <div><dt>Decision</dt><dd>{row.decision.outcome_label}</dd></div>
                {row.decision.person && (
                  <div>
                    <dt>Person</dt>
                    <dd><RefLink to={personUrl(code, row.decision.person.id)}>{row.decision.person.name}</RefLink></dd>
                  </div>
                )}
                <div><dt>Written</dt><dd><bdi>{row.written}</bdi></dd></div>
              </dl>
            ) : (
              <>
                <PanelSection title={row.candidates.length ? "Offered people" : "No people offered"}>
                  <div className="an-pad">
                    {row.candidates.length > 0 ? (
                      <Space vertical style={{ width: "100%" }} size={6}>
                        {row.candidates.map((c) => {
                          const ruled = activeRuleOut.includes(c.id);
                          return (
                            <div key={c.id} className="di-candidate-row">
                              <Button
                                size="small"
                                type={row.candidates.length === 1 ? "primary" : "default"}
                                disabled={disabled || ruled}
                                title={ruled ? "Uncheck rule-out before linking to this person" : undefined}
                                onClick={() => decide.mutate({
                                  action: "link",
                                  party: c.id,
                                  ...(activeRuleOut.length ? { never_match: activeRuleOut } : {}),
                                })}
                              >
                                This is {c.name}
                              </Button>
                              <RefLink to={personUrl(code, c.id)}>Profile</RefLink>
                            </div>
                          );
                        })}
                      </Space>
                    ) : (
                      <span className="muted">
                        All earlier candidates were ruled out or removed from this case.
                      </span>
                    )}
                  </div>
                </PanelSection>

                {row.candidates.length > 0 && (
                  <PanelSection title="Rule out this name in this case" defaultOpen={false}>
                    <div className="an-pad">
                      <Space vertical size={4}>
                        <span className="muted">
                          Optional: tick people who should not match “<bdi>{row.written}</bdi>” in future scans when you
                          link another person or choose “None of these people”.
                        </span>
                        {row.candidates.map((c) => (
                          <Checkbox
                            key={c.id}
                            disabled={disabled}
                            checked={activeRuleOut.includes(c.id)}
                            onChange={(e) => toggleRuleOut(c.id, e.target.checked)}
                          >
                            Never match “<bdi>{row.written}</bdi>” to {c.name}
                          </Checkbox>
                        ))}
                      </Space>
                    </div>
                  </PanelSection>
                )}

                <Space wrap>
                  <Button
                    size="small"
                    disabled={disabled}
                    onClick={() => decide.mutate({
                      action: "none_of_them",
                      ...(activeRuleOut.length ? { never_match: activeRuleOut } : {}),
                    })}
                  >
                    None of these people
                  </Button>
                  <Button size="small" disabled={disabled} onClick={() => decide.mutate({ action: "not_person" })}>
                    Not a person's name
                  </Button>
                  <Button size="small" disabled={disabled} onClick={() => decide.mutate({ action: "create" })}>
                    Create new person
                  </Button>
                </Space>
                <span className="muted">
                  “Create new person” adds “<bdi>{row.written}</bdi>” to this case without merging anyone.
                </span>
              </>
            )}

            {row.excluded.length > 0 && (
              <PanelSection title="Ruled out or no longer offered" count={row.excluded.length}>
                <div className="an-pad">
                  <Space vertical style={{ width: "100%" }} size={6}>
                    {row.excluded.map((p) => (
                      <div key={p.id} className="di-candidate-row">
                        <RefLink to={personUrl(code, p.id)}>{p.name}</RefLink>
                        <Button
                          size="small"
                          disabled={stale || busy}
                          onClick={() => withdraw.mutate(p.id)}
                        >
                          Allow again
                        </Button>
                      </div>
                    ))}
                  </Space>
                </div>
              </PanelSection>
            )}
          </>
        )}

        {row.kind === "date" && (
          <>
            <dl className="di-decision">
              <div><dt>Written</dt><dd><bdi>{row.written}</bdi></dd></div>
              {row.precision && <div><dt>Precision</dt><dd>{precisionLabel(row.precision)}</dd></div>}
              {terminal && row.decision && (
                <>
                  <div><dt>Decision</dt><dd>{row.decision.outcome_label}</dd></div>
                  {row.decision.reading && <div><dt>Reading</dt><dd>{readingLabel(row.decision.reading)}</dd></div>}
                </>
              )}
            </dl>

            {row.open && !terminal && (
              <Alert
                type="info"
                title="Wording kept to decide later"
                description={<ReviewStamp reviewer={row.open.reviewer} at={row.open.reviewed_at} />}
              />
            )}

            {!terminal && (
              <>
                {row.readings.length > 1 && (
                  <Alert
                    type="warning"
                    title="Ambiguous date wording. Pick the intended reading or keep the wording to decide later."
                  />
                )}
                <Space wrap>
                  {row.readings.map((reading) => (
                    <Button
                      key={reading}
                      size="small"
                      type={row.readings.length === 1 ? "primary" : "default"}
                      disabled={disabled}
                      onClick={() => decide.mutate({ action: "date_reading", reading })}
                    >
                      Use {readingLabel(reading)}
                    </Button>
                  ))}
                  {!row.open && (
                    <Button size="small" disabled={disabled} onClick={() => decide.mutate({ action: "keep_readings" })}>
                      Keep wording, decide later
                    </Button>
                  )}
                  <Button size="small" disabled={disabled} onClick={() => decide.mutate({ action: "not_date" })}>
                    Not a date
                  </Button>
                </Space>
              </>
            )}
          </>
        )}

        {terminal && row.decision && (
          <ReviewStamp reviewer={row.decision.reviewer} at={row.decision.reviewed_at} />
        )}

        {withdrawNotice && <Alert type="info" title={withdrawNotice} />}

        {(decide.error || withdraw.error) && (
          <Alert
            type="error"
            title={(decide.error || withdraw.error)?.message}
            action={<Button size="small" onClick={() => { decide.reset(); withdraw.reset(); void onRefresh(); }}>Refresh</Button>}
          />
        )}
      </Space>
    </div>
  );
}
