import { useQuery } from "@tanstack/react-query";
import { Checkbox, Spin } from "antd";
import { exApi, exKeys, exportUrl, isActive } from "../analysis/exports/api";
import type { ExportSummary } from "../analysis/exports/types";
import { RefLink } from "@caseorg/ui/links/RefLink";

export const PRIVATE_EXPORT_REASON = "Private exports go only into private packs";

/**
 * "Analysis exports" in the hearing pack dialog: this proceeding's READY analysis exports made against THIS frozen
 * edition, as checkboxes. The server re-checks every choice (ready, same edition, audience, live source policy).
 */
export function PackAnalysisExports({
  code,
  editionId,
  audience,
  selected,
  onChange,
}: {
  code: string;
  editionId: number;
  audience: "private" | "shareable";
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  const list = useQuery({
    queryKey: exKeys.list(code),
    queryFn: () => exApi.list(code),
    refetchInterval: (q) => (q.state.data?.some(isActive) ? 3000 : false),
  });

  const all = list.data ?? [];
  const mine = all.filter((e) => e.binder_edition?.id === editionId);
  const ready = mine.filter((e) => e.status === "ready");
  const preparing = mine.filter(isActive).length;
  const otherEditions = all.filter((e) => e.status === "ready" && e.binder_edition && e.binder_edition.id !== editionId).length;
  const noEdition = all.filter((e) => e.status === "ready" && !e.binder_edition).length;
  const blocked = (e: ExportSummary) => audience === "shareable" && e.audience !== "shareable";

  function toggle(id: string, on: boolean) {
    onChange(on ? [...selected, id] : selected.filter((x) => x !== id));
  }

  return (
    <section className="u4-pack-analysis" aria-labelledby="u4-pack-analysis-h">
      <h3 id="u4-pack-analysis-h" className="u4-pack-h">
        Analysis exports
        {ready.length > 0 && (
          <span className="muted num">
            {" "}
            · {selected.length} of {ready.length} included
          </span>
        )}
      </h3>
      <p className="muted u4-help u4-pack-help">
        Frozen exports prepared against this edition go into the pack under <span className="mono">analysis/</span>, with
        paper locations that match these leaves.
      </p>
      {list.isPending ? (
        <Spin size="small" />
      ) : list.isError ? (
        <p className="warn-line" role="status">
          <span className="dot m-warn" aria-hidden />
          <span>Could not load the analysis exports: {String((list.error as Error).message)}</span>
        </p>
      ) : ready.length === 0 ? (
        <p className="muted u4-pack-line">No ready analysis exports were made against this edition.</p>
      ) : (
        <ul className="u4-plain u4-pack-list" aria-label="Analysis exports for this edition">
          {ready.map((e) => {
            const off = blocked(e);
            return (
              <li key={e.local_id} className={off ? "u4-pack-off" : undefined} data-export={e.local_id}>
                <Checkbox
                  checked={!off && selected.includes(e.local_id)}
                  disabled={off}
                  onChange={(ev) => toggle(e.local_id, ev.target.checked)}
                  aria-label={`Include ${e.local_id} ${e.title}`}
                />
                <RefLink to={exportUrl(code, e.local_id)} title="Open this export">
                  <span className="id mono">{e.local_id}</span>
                </RefLink>
                <span className="u4-pack-title">{e.title}</span>
                <span className="muted u4-pack-meta">
                  {e.kind_label} · {e.audience_label}
                </span>
                {off && (
                  <span className="u4-pack-reason">
                    <span className="dot m-privileged" aria-hidden /> {PRIVATE_EXPORT_REASON}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {preparing > 0 && (
        <p className="muted u4-pack-line">
          {preparing === 1 ? "1 export for this edition is" : `${preparing} exports for this edition are`} still being
          prepared.
        </p>
      )}
      {(otherEditions > 0 || noEdition > 0) && (
        <p className="muted u4-pack-line" data-testid="pack-other-editions">
          {otherNote(otherEditions, noEdition)}
        </p>
      )}
    </section>
  );
}

function otherNote(other: number, none: number): string {
  const parts: string[] = [];
  if (other) parts.push(`${other} made against ${other === 1 ? "another edition" : "other editions"}`);
  if (none) parts.push(`${none} made without an edition`);
  const n = other + none;
  return `${n} other ready export${n === 1 ? "" : "s"} (${parts.join(", ")}) ${n === 1 ? "is" : "are"} not listed: a pack takes only exports made against its own edition.`;
}
