import { useIsMutating, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { CheckChip } from "./CheckChip";
import { Decide } from "./Decide";
import { suggestionsKey } from "./suggestionsApi";
import { MADE_WORDS, madeBy, type SuggestionsResponse } from "./suggestionWords";
import { trayLine, trayRows, TRAY_SHOWN } from "./trayWords";
import "./aiWaitingTray.css";

/**
 * CF7: "Waiting for you" in the AI tab. The AI suggestions and proposals still waiting in this case, decided in
 * place with the same accept, edit and reject calls as Inbox → AI suggestions (the same Decide panel). The app
 * passes it to the core AI tab, so core never imports this module.
 */
export function AiWaitingTray({ code }: { code: string }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: [...suggestionsKey(code), "suggested", ""],
    queryFn: () => api<SuggestionsResponse>(`proceedings/${encodeURIComponent(code)}/inbox/suggestions?status=suggested`),
  });
  const [open, setOpen] = useState<string | null>(null);
  // A decision in an embedded panel ends a mutation: read the list again then (as the Inbox page does).
  const mutating = useIsMutating();
  const was = useRef(0);
  useEffect(() => {
    if (was.current > 0 && mutating === 0) void qc.invalidateQueries({ queryKey: suggestionsKey(code) });
    was.current = mutating;
  }, [mutating, qc, code]);

  const waiting = list.data?.counts.suggested ?? 0;
  const { shown, more } = trayRows(list.data?.results ?? [], TRAY_SHOWN);
  const refresh = () => {
    setOpen(null);
    void qc.invalidateQueries({ queryKey: suggestionsKey(code) });
  };

  return (
    <PanelSection title="Waiting for you" count={list.data ? waiting : undefined}>
      {list.isPending ? (
        <p className="ait-note">Loading…</p>
      ) : shown.length === 0 ? (
        <p className="ait-note">Nothing waiting. AI never changes the case by itself; what it suggests waits here.</p>
      ) : (
        <ul className="awt-list" aria-label="Suggestions waiting for you">
          {shown.map((r) => {
            const expanded = open === r.key;
            return (
              <li key={r.key} className={`awt-row${expanded ? " is-open" : ""}`}>
                <button type="button" className="awt-head" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : r.key)}>
                  <span className="awt-title">{r.title}</span>
                  {trayLine(r) && <span className="awt-line">{trayLine(r)}</span>}
                  <span className="awt-meta" title={r.by || undefined}>
                    {madeBy(r) === "ai" ? <AiMark plain>{r.kind_label || r.source_label}</AiMark> : <>{MADE_WORDS[madeBy(r)]} · {r.kind_label}</>}
                    {r.ref && <> · {r.ref}</>}{r.from && <> · from {r.from}</>}{r.for && <> · for {r.for}</>} · {formatDate(r.created_at)}
                  </span>
                  <CheckChip row={r} />
                </button>
                {expanded && (
                  <div className="awt-decide">
                    <Decide code={code} row={r} onDone={refresh} onOpenSource={() => navigate(r.open)} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <p className="ait-note ait-more">
        {more > 0 && <span>{more} more · </span>}
        <Link to={`/c/${encodeURIComponent(code)}/suggestions`}>Open all in Inbox</Link>
      </p>
    </PanelSection>
  );
}
