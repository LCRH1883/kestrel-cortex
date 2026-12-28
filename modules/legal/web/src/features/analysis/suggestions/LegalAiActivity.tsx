import { useQuery } from "@tanstack/react-query";
import { AiActivity } from "@caseorg/core-web/features/ai/AiActivity";
import { sgApi, sgKeys } from "./api";
import { suggestionActivity } from "./proposalJobWords";

export function LegalAiActivity({ code, onOpenAnswer, collapsed }: {
  code: string;
  onOpenAnswer: (id: number) => void;
  collapsed?: boolean;
}) {
  const runs = useQuery({
    queryKey: sgKeys.runs(code),
    queryFn: () => sgApi.runs(code),
    refetchInterval: (q) => q.state.data?.some((r) => r.status === "running" || r.status === "queued") ? 3000 : 30_000,
  });
  const jobs = (runs.data ?? []).map((r) => suggestionActivity(code, r));
  return <AiActivity code={code} onOpenAnswer={onOpenAnswer} jobs={jobs} collapsed={collapsed} />;
}
