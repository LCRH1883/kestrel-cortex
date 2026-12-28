import { useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { Button, Skeleton } from "antd";
import { useState } from "react";
import { ManageLinks } from "@caseorg/core-web/features/links/ManageLinks";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { personUrl } from "../popout/urls";
import { Few } from "./Few";
import { peopleSummaryKey, personProfileKey, usePersonProfile, type SpeaksRecord } from "./summaryApi";
import { reasonWords, statementWords } from "./summaryWords";
import { plural } from "./words";

interface Props {
  code: string;
  partyId: number;
  name: string;
}

/** While a section's records load, or when they could not be read. */
export function ProfileWait({ found }: { found: Pick<UseQueryResult, "isError" | "isFetching" | "refetch"> }) {
  if (!found.isError) return <Skeleton active title={false} paragraph={{ rows: 2 }} />;
  return (
    <p className="pw-line">Could not load this.{" "}
      <Button type="link" size="small" className="pw-textlink" loading={found.isFetching} onClick={() => void found.refetch()}>Try again</Button>
    </p>
  );
}

/** The claims someone is tied to, each with the records that tie them. Nothing here says whether they help or hurt. */
export function SpeaksTo({ code, partyId, name, organization }: Props & { organization: boolean }) {
  const client = useQueryClient();
  const found = usePersonProfile(code, partyId);
  const [linking, setLinking] = useState(false);
  const data = found.data;
  return (
    <PanelSection title={organization ? "What they are tied to" : "What they can speak to"}
      extra={<Button type="link" size="small" className="pw-textlink" onClick={() => setLinking(true)}>Link a claim</Button>}>
      {!data ? <ProfileWait found={found} /> : (
        <>
          {!data.claims_records.length && !data.no_claim_records.length && (
            <p className="pw-line muted">Nothing linked yet. Add them to an event, or link a claim.</p>
          )}
          <Few items={data.claims_records} first={5} noun="claims">
            {(claims) => claims.map((c) => (
              <div key={c.local_id} className="pw-claim">
                <h4><RefLink to={claimUrl(code, c.local_id)}><span className="id">{c.local_id}</span> {c.title}</RefLink></h4>
                <Records records={c.records} />
              </div>
            ))}
          </Few>
          {data.no_claim_records.length > 0 && (
            <div className="pw-claim">
              <h4>No claim yet</h4>
              <Records records={data.no_claim_records} />
            </div>
          )}
          {data.party_claims > 0 && (
            <p className="pw-line muted">
              <RefLink to={`/c/${encodeURIComponent(code)}/claims`}>Party to {plural(data.party_claims, "claim")}</RefLink>
            </p>
          )}
        </>
      )}
      {linking && <ManageLinks code={code} source={`person:${partyId}`} startWith="claim" close={() => {
        setLinking(false);
        void client.invalidateQueries({ queryKey: personProfileKey(code, partyId) });
        void client.invalidateQueries({ queryKey: peopleSummaryKey(code) });
      }} />}
      <span className="sr-only" role="status">{found.isPending ? `Loading what is linked to ${name}` : ""}</span>
    </PanelSection>
  );
}

function Records({ records }: { records: SpeaksRecord[] }) {
  return (
    <Few items={records} first={4} noun="records">
      {(shown) => (
        <ul className="pw-records">
          {shown.map((r, i) => (
            <li key={`${r.url}-${i}`}>
              {r.title && <RefLink to={r.url} title={r.title} className="pw-cut">{r.title}</RefLink>}
              <span className="pw-under">{[reasonWords(r.reasons), r.date ? formatDate(r.date) : r.date_label].filter(Boolean).join(" · ")}</span>
            </li>
          ))}
        </ul>
      )}
    </Few>
  );
}

/** Their transcripts, and the accounts they gave that have a source. */
export function Statements({ code, partyId, name }: Props) {
  const found = usePersonProfile(code, partyId);
  const [task, setTask] = useState(false);
  const list = found.data?.statements;
  return (
    <PanelSection title="Statements">
      {!list ? <ProfileWait found={found} /> : list.length ? (
        <Few items={list} first={5} noun="statements">
          {(shown) => (
            <ul className="pw-records">
              {shown.map((s) => (
                <li key={s.url}>
                  <RefLink to={s.url}>{s.label}</RefLink>
                  <span className="pw-under">{statementWords(s, formatDate)}</span>
                </li>
              ))}
            </ul>
          )}
        </Few>
      ) : (
        <p className="pw-line muted">No statement yet.{" "}
          <Button type="link" size="small" className="pw-textlink" onClick={() => setTask(true)}>Make a task</Button>
        </p>
      )}
      <TurnIntoTaskModal code={code} open={task} onClose={() => setTask(false)}
        defaults={{ title: `Get a statement from ${name}`, source_label: name, source_url: personUrl(code, partyId) }} />
    </PanelSection>
  );
}
