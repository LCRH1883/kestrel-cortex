import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import type { SetURLSearchParams } from "react-router-dom";
import type { ClaimRow } from "@caseorg/api-client/api";
import { lastKeys, readLast } from "../../lastOpened";
import { proofApi, proofKeys, readRequest } from "./api";

/** Chooses the claim to start from when the map is opened without a scope or a saved view. */
export function useProofStart({ code, scoped, claims, setParams }: {
  code: string; scoped: boolean; claims?: ClaimRow[]; setParams: SetURLSearchParams;
}) {
  const qc = useQueryClient();
  // Entered with no scope (and no saved view to read): start from the allegation last opened in the claims
  // workbench, else the first with reasoning steps, else the first. Only once per case, so clearing the scope
  // later is respected.
  const settled = useRef<string>(undefined);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (scoped) settled.current = code;
    if (settled.current === code || !claims?.length) return;
    settled.current = code;
    const rows = claims;
    // Applied only if the user has not chosen a scope or view meanwhile (and the page is still open).
    const pick = (local: string) => {
      if (!mounted.current) return;
      setParams((prev) => (readRequest(prev).scope || prev.get("view") ? prev : withClaim(prev, local)), { replace: true });
    };
    const last = readLast(lastKeys.claim(code));
    if (last && rows.some((r) => r.local_id === last)) return pick(last);
    void (async () => {
      for (const r of rows.slice(0, 25)) {
        const found = await qc
          .fetchQuery({ queryKey: proofKeys.inferences(code, r.local_id), queryFn: () => proofApi.inferences(code, r.local_id) })
          .catch(() => []);
        if (found.length) return pick(r.local_id);
      }
      pick(rows[0].local_id);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scoped, claims, code]);
}

function withClaim(prev: URLSearchParams, claim: string) {
  const next = new URLSearchParams(prev);
  next.set("claim", claim);
  return next;
}
