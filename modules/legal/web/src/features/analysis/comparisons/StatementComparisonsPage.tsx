import { PlusOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Select, Skeleton } from "antd";
import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { copyLinkItem, useMenuKit } from "../../claims/menuKit";
import { choiceLabel, eventDate, saidOn, SourceLink, speaker, type Account } from "./accounts";
import { NewGroupModal } from "./NewGroupModal";
import { PairAnswerSection } from "./PairAnswerSection";
import type { PairAnswer, Suggested } from "./pairAnswers";
import "../../claims/claims.css";
import "../analysis.css";
import "../timeline/timeline.css";
import "./comparisons.css";

type Segment = { kind: "equal" | "insert" | "delete" | "replace"; left: string; right: string };
type Group = { id: number; title: string };
type GroupDetail =
  | { unavailable: true }
  | { unavailable?: false; rows: Account[]; explanation: string; pair: string[]; changes: Segment[] | null; answers: PairAnswer[]; suggested: Suggested[]; can_suggest: boolean };
type Side = "left" | "right";
const SIDES: { key: Side; label: string }[] = [{ key: "left", label: "Left statement" }, { key: "right", label: "Right statement" }];

/**
 * Statement comparisons: groups of recorded accounts, two of them side by side with the words that differ marked.
 * URL: /c/:code/analysis/statement-comparisons?group=&left=&right=
 */
export function StatementComparisonsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const kit = useMenuKit();
  const group = params.get("group");
  const left = params.get("left");
  const right = params.get("right");
  const base = `proceedings/${code}/analysis/statement-comparisons`;
  const groups = useQuery({ queryKey: [base], queryFn: () => api<Group[]>(base) });
  const detail = useQuery({
    queryKey: [base, group, left, right],
    queryFn: () => api<GroupDetail>(`${base}/${encodeURIComponent(group!)}?${new URLSearchParams({
      ...(left ? { left } : {}), ...(right ? { right } : {}),
    })}`),
    enabled: !!group,
  });
  const selected = groups.data?.find((row) => String(row.id) === group);
  const comparison = detail.isError || detail.data?.unavailable ? undefined : detail.data;
  const [first, second] = [0, 1].map((slot) => comparison?.rows.find((row) => String(row.id) === comparison.pair[slot]));
  const count = groups.data?.length;
  const show = (side: Side, id: string) => {
    if (!comparison) return;
    const next = new URLSearchParams(params);
    comparison.pair.forEach((current, slot) => next.set(slot === 0 ? "left" : "right", current));
    next.set(side, id);
    setParams(next);
  };

  return (
    <Workspace id="statement-comparisons" limits={{ left: { def: 260 } }} left={{
      label: "Comparison groups",
      title: "Comparison groups",
      content: (
        <>
          {groups.isError && <Alert type="error" showIcon banner title={groups.error.message} />}
          {count === 0 && <p className="u5-hint">No groups yet.</p>}
          {groups.data?.map((row) => (
            <ListRow key={row.id} className="cmp-group" selected={row.id === selected?.id} title={row.title}
              onClick={() => setParams({ group: String(row.id) })} />
          ))}
        </>
      ),
    }}>
      <div className="an-centre">
        <PageHeader title="Statement comparisons" sub={count !== undefined && `${count} ${count === 1 ? "group" : "groups"}`} actions={<>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>New comparison group</Button>
          <MoreMenu label="More for this view" items={[
            copyLinkItem(kit, `${window.location.pathname}${window.location.search}`, "Copy link to this view"),
          ]} />
        </>} />
        <div className="an-body">
          {!group && (
            <EmptyState title={count ? "Choose a comparison group" : "Compare what was said"}>
              A group holds 2 to 20 recorded accounts. Two at a time are shown side by side, with the words that differ marked.
            </EmptyState>
          )}
          {group && detail.isPending && <div className="u5-pad"><Skeleton active /></div>}
          {detail.isError && <Alert type="error" showIcon banner title={detail.error.message} />}
          {detail.data?.unavailable && <Alert type="warning" showIcon banner title="A statement in this group is no longer available." />}
          {comparison && (
            <>
              <header className="cmp-head">
                <h2>{selected?.title}</h2>
                {comparison.explanation && <p>{comparison.explanation}</p>}
                <p className="cmp-key"
                  title={comparison.changes ? "In passages over 8,000 characters the highlight runs from the first change to the last." : undefined}>
                  {comparison.changes ? "Highlighted words differ. Plain words are the same in both." : "Select two distinct statements."}
                </p>
              </header>
              <div className="cmp-columns">
                {SIDES.map(({ key, label }, index) => {
                  const id = comparison.pair[index];
                  const account = comparison.rows.find((row) => String(row.id) === id);
                  return (
                    <section key={key} aria-label={`${key} statement`}>
                      <label className="cmp-label">{label}
                        <Select aria-label={`${key} statement`} value={account ? id : undefined}
                          options={comparison.rows.map((row) => ({ value: String(row.id), label: choiceLabel(row) }))}
                          onChange={(value) => show(key, value)} />
                      </label>
                      {account && <Statement code={code} account={account} side={key} changes={comparison.changes} />}
                    </section>
                  );
                })}
              </div>
              {group && first && second && first.id !== second.id && (
                <PairAnswerSection key={[group, first.id, second.id].join("-")} base={base} group={group}
                  left={first} right={second} answers={comparison.answers}
                  suggested={comparison.suggested} canSuggest={comparison.can_suggest} />
              )}
              <AllStatements code={code} rows={comparison.rows} pair={comparison.pair} onShow={(id) => show("right", id)} />
            </>
          )}
        </div>
      </div>
      {adding && (
        <NewGroupModal code={code} base={base} onClose={() => setAdding(false)}
          onCreated={(id) => {
            setAdding(false);
            setParams({ group: String(id) });
          }} />
      )}
    </Workspace>
  );
}

function Statement({ code, account, side, changes }: { code: string; account: Account; side: Side; changes: Segment[] | null }) {
  return (
    <>
      <p className="cmp-who"><strong>{speaker(account)}</strong> {[account.kind, account.attribution].filter(Boolean).join(" · ")}</p>
      <blockquote className="cmp-quote">
        {changes ? changes.map((segment, n) =>
          segment.kind === "equal" ? <span key={n}>{segment[side]}</span>
            : segment[side] && <mark key={n} className="cmp-change">{segment[side]}</mark>,
        ) : account.quote}
      </blockquote>
      <PropertyList>
        <Prop label="Said on">{saidOn(account)}</Prop>
        <Prop label="Event">{account.event}</Prop>
        <Prop label="Event date">{eventDate(account)}</Prop>
        {!!account.recipients?.length && <Prop label="Event recipients">{account.recipients.join(", ")}</Prop>}
        <Prop label="Source">{account.source && <SourceLink code={code} source={account.source} />}</Prop>
        {!!account.binder?.length && (
          <Prop label="In binders">
            {account.binder.map((b) => (
              <div key={`${b.id}:${b.leaf}`}><RefLink to={`/c/${code}/binders?edition=${b.id}`}>{b.label}</RefLink></div>
            ))}
          </Prop>
        )}
      </PropertyList>
    </>
  );
}

function AllStatements({ code, rows, pair, onShow }: { code: string; rows: Account[]; pair: string[]; onShow: (id: string) => void }) {
  return (
    <section className="cmp-all">
      <h3 id="cmp-all">All statements in this group <span className="num">{rows.length}</span></h3>
      <table aria-labelledby="cmp-all">
        <thead>
          <tr><th scope="col">Speaker</th><th scope="col">Statement</th><th scope="col">Said on</th><th scope="col">Source</th><th scope="col">Shown</th></tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const at = pair.indexOf(String(row.id));
            return (
              <tr key={row.id}>
                <td>{speaker(row)}</td>
                <td>{row.attribution || row.kind}</td>
                <td className="num">{saidOn(row)}</td>
                <td>{row.source && <SourceLink code={code} source={row.source} />}</td>
                <td>
                  {at === 0 ? <strong>Left</strong> : at === 1 ? <strong>Right</strong> : (
                    <button type="button" className="tl-link" onClick={() => onShow(String(row.id))}
                      aria-label={`Show ${choiceLabel(row)} on the right`}>Show</button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
