import { Button, Pagination, Skeleton } from "antd";
import { CopyOutlined, EyeOutlined, FileTextOutlined, MailOutlined } from "@caseorg/ui/icons";
import type { SharedEvidenceRow, SharedUses } from "@caseorg/api-client/linkedCases";
import { DirectionDot } from "@caseorg/core-web/features/evidence/StatusDot";
import { ItemTable, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, evidenceUrl, propositionUrl } from "@caseorg/ui/links/urls";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { sharedLine, useWords } from "./sharedWords";
import type { SharedEvidenceView } from "./useSharedEvidence";
import "./shared.css";

type Use = SharedUses["uses"][number];

export const targetUrl = (code: string, target: Use["target"]) =>
  (target.kind === "claim" ? claimUrl : propositionUrl)(code, target.local_id);

/** The first use and how many more. Only this case's claims are links: the other case is read, not worked in, from here. */
function UseCell({ uses, more, code }: SharedUses & { code?: string }) {
  if (!uses.length) return <span className="muted">No links to show</span>;
  const [use] = uses;
  const id = <span className="id">{use.target.local_id}</span>;
  return (
    <span title={use.target.title}>
      <DirectionDot direction={use.direction} /> {useWords(use)}{" "}
      {code ? <RefLink to={targetUrl(code, use.target)}>{id}</RefLink> : id}
      {more > 0 && <span className="muted" title={`${more} more ${more === 1 ? "link" : "links"}`}> +{more}</span>}
    </span>
  );
}

const Differs = ({ row }: { row: SharedEvidenceRow }) => <StatusChip tone="warn" title={row.differs.join(" ")}>Differs</StatusChip>;

/** Overview → Linked cases: the evidence in this case and in the chosen linked one, and what each uses it for. */
export function SharedEvidence({ code, other, view }: { code: string; other: string; view: SharedEvidenceView }) {
  const { query, show, page, row: chosen } = view;
  const data = query.data;
  const columns: ItemColumn<SharedEvidenceRow>[] = [
    { key: "here", title: "In this case", width: 152, from: 600, render: (r) => <UseCell {...r.here} code={code} /> },
    { key: "there", title: `In ${other}`, width: 162, render: (r) => {
      const [first] = r.there;
      return (
        <div className="shared-there">
          <span>
            <RefLink to={evidenceUrl(other, first.label)}><span className="id">{first.label}</span></RefLink>
            {r.there.length > 1 && <span className="muted" title={r.there.slice(1).map((t) => t.label).join(", ")}> +{r.there.length - 1}</span>}
          </span>
          <UseCell uses={first.uses} more={first.more} />
        </div>
      );
    } },
    // Below 720 this column steps aside and shared.css shows the same mark beside the title.
    { key: "compare", title: "Compare", width: 100, from: 720, render: (r) => r.differs.length > 0 && <Differs row={r} /> },
  ];
  return (
    <section className="shared" aria-label="Evidence in both cases">
      <div className="sect-head">
        <h2>Evidence in both cases</h2>
        {data && <span className="muted">{data.total}</span>}
        <span className="shared-show">
          <PickMenu label="Show" value={show} onChange={view.setShow}
            options={[{ value: "all", label: "All" }, { value: "differs", label: "Differs" }]} />
        </span>
      </div>
      {query.isPending ? <div className="panel-pad"><Skeleton active /></div> : !data ? (
        <div className="shared-note" role="alert">
          Couldn't load shared evidence. <Button size="small" onClick={() => query.refetch()}>Retry</Button>
        </div>
      ) : !data.total ? (
        <p className="shared-note">{show === "differs" ? "No differences found in the links made so far." : (
          <>No evidence in both cases yet. Use <strong>Send copy to</strong> on a file to use it in both.</>
        )}</p>
      ) : (
        <>
          <ItemTable label="Evidence in both cases" className="shared-table" rows={data.rows} rowKey={(r) => r.label}
            nameTitle={<><span className="shared-label">Label</span>Title</>} selected={chosen?.label ?? null}
            icon={(r) => <RefLink className="shared-label" to={evidenceUrl(code, r.label)}><span className="id">{r.label}</span></RefLink>}
            name={(r) => <span title={r.title}>{r.title}</span>}
            sub={(r) => (
              <span title={sharedLine(r, other)}>
                {r.differs.length > 0 && <span className="shared-beside"><Differs row={r} /> </span>}
                {r.basis === "same_email" ? <MailOutlined aria-hidden /> : r.basis === "same_file" ? <FileTextOutlined aria-hidden /> : <CopyOutlined aria-hidden />} {sharedLine(r, other)}
              </span>
            )}
            columns={columns} onOpen={(r) => view.choose(r.label)} />
          <Pagination className="shared-pages" size="small" hideOnSinglePage showSizeChanger={false} current={page}
            pageSize={data.page_size} total={data.total} onChange={view.setPage} />
          <p className="case-foot"><EyeOutlined aria-hidden /> You can see how {other} uses an item. You can't change {other} from here.</p>
        </>
      )}
    </section>
  );
}
