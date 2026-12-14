import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { useEffect, useRef } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { getMeaningStatus, indexMeaningBatch } from "./searchApi";

export function MeaningIndexPanel({ code }: { code: string }) {
  const client = useQueryClient();
  const queryKey = ["meaning-index", code];
  const running = useRef<AbortController | null>(null);
  useEffect(() => () => running.current?.abort(), []);
  const status = useQuery({ queryKey, queryFn: () => getMeaningStatus(code) });
  const build = useMutation({
    mutationFn: async () => {
      const engine = new AbortController();
      running.current = engine;
      try {
        // Each request can index only a small batch. Stop if coverage stops advancing.
        do {
          const next = await indexMeaningBatch(code, engine.signal);
          client.setQueryData(queryKey, next);
          if (!next.added || next.indexed >= next.eligible) break;
        } while (!engine.signal.aborted);
      } catch (error) {
        if (!engine.signal.aborted) throw error;
      } finally {
        running.current = null;
      }
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey });
      void client.invalidateQueries({ queryKey: ["search", code] });
    },
  });
  const info = status.data;
  return (
    <PanelSection title="Meaning search index">
      {status.isPending && <p className="muted srch-hint">Checking local model and coverage…</p>}
      {status.error && <Alert type="warning" title={status.error.message} />}
      {info && !info.available && <p className="muted srch-hint">{info.detail} Ordinary search still works.</p>}
      {info?.available && (
        <>
          <p role="status" className="muted srch-hint">
            {info.indexed} of {info.eligible} eligible text windows indexed.
            {info.capped && " This proceeding exceeds the local pilot limit."}
          </p>
          {info.indexed < info.eligible && !build.isPending && (
            <Button size="small" onClick={() => build.mutate()}>Index permitted passages</Button>
          )}
        </>
      )}
      {build.isPending && <Button size="small" onClick={() => running.current?.abort()}>Stop indexing</Button>}
      {build.error && <Alert type="warning" title={build.error.message} />}
    </PanelSection>
  );
}
