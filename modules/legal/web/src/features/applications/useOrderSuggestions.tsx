import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useEffect, useRef, useState } from "react";
import { sgApi, sgKeys } from "../analysis/suggestions/api";
import { decideOrderSuggestion, listOrderSuggestions } from "./api";
import type { OrderSuggestion } from "./orderSuggestion";

/** What AI found in this case's orders and nobody has decided yet, and whether it is still reading one. */
export function useOrderSuggestions(code: string, onAccepted: () => Promise<unknown>) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const query = useQuery({ queryKey: ["order-suggestions", code], queryFn: () => listOrderSuggestions(code), enabled: !!code,
    meta: { dependsOnEvidenceAccess: true } });
  const runs = useQuery({
    queryKey: sgKeys.runs(code), queryFn: () => sgApi.runs(code), enabled: !!code, retry: false,
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => r.status === "queued" || r.status === "running") ? 3000 : false),
  });
  const reading = (runs.data ?? []).some((r) => r.scope.kind === "order_terms" && (r.status === "queued" || r.status === "running"));
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !reading) void qc.invalidateQueries({ queryKey: ["order-suggestions", code] });
    was.current = reading;
  }, [reading, code, qc]);

  const refresh = () => Promise.all(["order-suggestions", "inbox-suggestions"].map((key) => qc.invalidateQueries({ queryKey: [key, code] })));
  async function decide(what: () => Promise<unknown>, added: boolean) {
    setBusy(true);
    try {
      await what();
      if (added) await onAccepted();
      void message.success(added ? "Added to the list." : "Dismissed. Nothing was added.");
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Could not save this.");
    } finally {
      await refresh(); // also when it failed: somebody else may have decided it
      setBusy(false);
    }
  }
  return {
    rows: query.data ?? [], reading, busy, refresh,
    accept: (s: OrderSuggestion) => void decide(() => decideOrderSuggestion(code, s.id, "accept", { title: s.title, payload: s.payload }), true),
    dismiss: (s: OrderSuggestion) => void decide(() => decideOrderSuggestion(code, s.id, "reject", {}), false),
  };
}
