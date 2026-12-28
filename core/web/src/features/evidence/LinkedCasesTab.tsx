import { passageText } from "@caseorg/viewers/pdf/cite";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import type { ReactNode } from "react";
import { useShareEvidence } from "./alsoUseIn";
import {
  itemCopiesKey,
  itemInLinkedKey,
  linkedCasesApi,
  type LinkedCaseUse,
} from "@caseorg/api-client/linkedCases";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { readerHref } from "@caseorg/viewers/pdf/types";
import { DirectionDot } from "./StatusDot";

const caseName = (r: LinkedCaseUse) => r.case.label || r.case.title || r.case.code;

/**
 * Copies & linked cases: provenance when this item was copied from another case, independent copies sent
 * from this item to other cases, and read-only comparisons with linked cases. Each case keeps its own
 * vault files, item numbers, links, notes, and tags.
 */
export function LinkedCasesTab({ code, label }: { code: string; label: string }) {
  const copies = useQuery({
    queryKey: itemCopiesKey(code, label),
    queryFn: () => linkedCasesApi.itemCopies(code, label),
    staleTime: 0,
  });
  // Fetched fresh each time the tab opens: "Differs" compares with this case's uses, which change elsewhere.
  const rows = useQuery({
    queryKey: itemInLinkedKey(code, label),
    queryFn: () => linkedCasesApi.itemUse(code, label),
    staleTime: 0,
  });
  if (rows.isPending && copies.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (rows.isError) return <Alert type="error" title="Could not load linked cases" description={rows.error.message}
    action={<Button size="small" onClick={() => rows.refetch()}>Retry</Button>} />;
  const origin = copies.data?.origin ?? null;
  const sent = copies.data?.sent_copies ?? [];
  return (
    <>
      {(origin || sent.length > 0) && (
        <PanelSection title="Copies & provenance">
          <div className="pad linked-case">
            {origin && (
              <div className="linked-row">
                <div className="field-label">Copied from</div>
                <div>
                  {origin.case_exists ? (
                    <RefLink to={evidenceUrl(origin.case_code, origin.item_label)}>
                      <span className="mono">{origin.case_code}</span> · <span className="mono">{origin.item_label}</span>
                      {origin.version ? ` v${origin.version}` : ""}
                    </RefLink>
                  ) : (
                    <span>
                      <span className="mono">{origin.case_code}</span> · <span className="mono">{origin.item_label}</span>
                      {origin.version ? ` v${origin.version}` : ""}
                    </span>
                  )}
                  {origin.case_label && origin.case_label !== origin.case_code && (
                    <span className="linked-sub"> ({origin.case_label})</span>
                  )}
                </div>
              </div>
            )}
            {sent.length > 0 && (
              <Group title="Independent copies sent to other cases">
                {sent.map((c) => (
                  <li key={`${c.case_code}-${c.label}`}>
                    <RefLink to={evidenceUrl(c.case_code, c.label)}>
                      <span className="mono">{c.case_code}</span> · <span className="mono">{c.label}</span>
                    </RefLink>
                    <span className="linked-sub"> · {c.case_label || c.case_code}</span>
                  </li>
                ))}
              </Group>
            )}
            <p className="note" style={{ marginBottom: 0 }}>
              Each case stores its own independent file copy, item number, links, notes, and tags.
            </p>
          </div>
        </PanelSection>
      )}
      {!rows.data?.length ? (
        <div className="empty-line">
          This case isn't linked to another. <RefLink to={`/c/${code}/case/linked`}>Manage linked cases</RefLink>
        </div>
      ) : (
        <>
          {rows.data.map((row) => (
            <LinkedCase key={row.link_id} code={code} label={label} row={row} />
          ))}
          <p className="note" style={{ padding: "0 12px" }}>
            <RefLink to={`/c/${code}/case/linked`}>Manage linked cases</RefLink>. Each case keeps its own files, links, notes and tags.
          </p>
        </>
      )}
    </>
  );
}

function LinkedCase({ code, label, row }: { code: string; label: string; row: LinkedCaseUse }) {
  const { busy, run } = useShareEvidence(code);
  const other = row.case.code;
  const title = `${caseName(row)}${row.kind_label ? ` · ${row.kind_label}` : ""}`;

  if (!row.used)
    return (
      <PanelSection title={title}>
        <div className="pad">
          <div className="empty-line" style={{ padding: 0 }}>
            Send an independent copy of {label} into {caseName(row)}’s evidence storage (safeguards carried over).
          </div>
          <Button size="small" style={{ marginTop: 6 }} disabled={busy} onClick={() => run({ labels: [label], target: { code: other, name: caseName(row) } })}>
            Send copy there
          </Button>
        </div>
      </PanelSection>
    );

  const empty = !row.uses?.length && !row.arguments?.length && !row.events?.length && !row.notes?.length && !row.tags?.length;
  return (
    <PanelSection title={title} count={row.differs?.length ? undefined : row.uses?.length}>
      <div className="pad linked-case">
        {row.matches?.map((m) => (
          <div key={m.label}>
            {m.basis_label}: <span className="mono">{m.label}</span>
            {m.other_version && <span className="linked-sub"> · {other} has another version</span>}
          </div>
        ))}
        {!!row.differs?.length && (
          <div className="linked-differs" role="note">
            <strong>Differs</strong>
            <ul>
              {row.differs.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          </div>
        )}
        {empty && <div className="empty-line" style={{ padding: 0 }}>Used there, but nothing is linked to it yet.</div>}
        {row.uses?.map((u) => (
          <div key={u.id} className="linked-row">
            <div>
              <DirectionDot direction={u.direction} label={u.direction_label} /> {u.direction_label}{" "}
              <span className="mono">{u.target.local_id}</span> {u.target.title}
            </div>
            <div className="linked-quote">
              {u.quote && `“${passageText(u)}”`}{u.page ? <span className="mono"> p. {u.page}</span> : null}{" "}
              <RefLink to={`${readerHref(other, u.label, u.version, u.page, u.anchor_id)}&from=${encodeURIComponent(code)}`} title={`Read it in ${caseName(row)} (read-only)`}>
                Read there
              </RefLink>
            </div>
            {u.explanation && <div className="linked-sub">{u.explanation}</div>}
            {u.positions.length > 0 && (
              <div className="linked-sub">
                Positions: {u.positions.map((p) => `${p.party} ${p.stance_label.toLowerCase()}`).join("; ")}
              </div>
            )}
          </div>
        ))}
        {!!row.arguments?.length && (
          <Group title="Arguments citing it">
            {row.arguments.map((a) => (
              <li key={`${a.id}-${a.role}`}>
                <span className="mono">{a.claim}</span> {a.title}
                <span className="linked-sub">
                  {" "}
                  · {a.party || a.side} · {a.role.toLowerCase()} · {a.status.toLowerCase()}
                </span>
              </li>
            ))}
          </Group>
        )}
        {!!row.events?.length && (
          <Group title="Chronology">
            {row.events.map((e, i) => (
              <li key={i}>
                <span className="num">{e.date}</span> {e.event}
                {(e.party || e.wording) && <span className="linked-sub"> · {[e.party, e.wording].filter(Boolean).join(": ")}</span>}
              </li>
            ))}
          </Group>
        )}
        {!!row.notes?.length && (
          <Group title="Notes">
            {row.notes.map((n, i) => (
              <li key={i}>
                {n.category}
                {n.page ? ` (p. ${n.page})` : ""}: {n.body}
                {n.resolved && <span className="linked-sub"> · resolved</span>}
              </li>
            ))}
          </Group>
        )}
        {!!row.tags?.length && <div className="linked-sub">Tags there: {row.tags.join(", ")}</div>}
      </div>
    </PanelSection>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="linked-group">
      <div className="field-label">{title}</div>
      <ul>{children}</ul>
    </div>
  );
}
