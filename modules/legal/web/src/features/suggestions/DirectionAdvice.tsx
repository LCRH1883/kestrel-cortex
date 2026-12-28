import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { AiBox } from "@caseorg/ui/shell/parts";
import type { Proposal } from "@caseorg/core-web/features/ai/types";
import { ADVICE_GIVE_UP_MS, adviceWords, pollAdvice, wantsAdvice, type Advice } from "./adviceWords";

/** Asks for the hint about a waiting evidence link, and looks again until it is there. */
export function useAdvice(code: string, p: Proposal): { advice: Advice | undefined; reading: boolean } {
  const [startedAt] = useState(() => Date.now());
  const { data } = useQuery({
    queryKey: ["link-advice", code, p.id],
    queryFn: ({ signal }) => api<Advice>(`proceedings/${encodeURIComponent(code)}/intelligence/link-advice/${p.id}`, { method: "POST", signal }),
    enabled: wantsAdvice(p),
    refetchInterval: (query) => pollAdvice(query.state.data, startedAt, Date.now()),
    retry: false,
    staleTime: 60_000,
  });
  return { advice: data, reading: data?.state === "waiting" && Date.now() - startedAt < ADVICE_GIVE_UP_MS };
}

/** What the AI on this computer makes of a waiting evidence link. A hint only: choosing it opens the edit fields. */
export function DirectionAdvice({ advice, reading, onUse }: ReturnType<typeof useAdvice> & { onUse: (role: string) => void }) {
  if (reading)
    return <p className="aqd-advice" role="status">The AI on this computer is reading the passage…</p>;
  if (advice?.state !== "ready" || !advice.direction) return null;
  const direction = advice.direction;
  return (
    <div className="aqd-advice" role="status">
      <AiBox title="AI suggestion, check it" note="Read the passage before you decide." actions={
        <Button onClick={() => onUse(direction)}>{direction === "supports" ? "Set to Supports" : "Set to Contradicts"}</Button>
      }>
        <span>{adviceWords(direction)}</span>
      </AiBox>
    </div>
  );
}
