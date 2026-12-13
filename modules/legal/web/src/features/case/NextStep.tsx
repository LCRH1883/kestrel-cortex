import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type EvidenceRow, type Proceeding } from "@caseorg/api-client/api";
import { Prop } from "@caseorg/ui/shell/parts";
import { draftsKey, intakeApi, pleadingsKey } from "./intake/api";

/** Overview counts the plan asks for (evidence, pleadings) and one suggested next step, from what the case has. */
export function useCaseProgress(p: Proceeding) {
  const evidence = useQuery({ queryKey: ["evidence", p.code], queryFn: () => api<EvidenceRow[]>(`proceedings/${p.code}/evidence`) });
  const pleadings = useQuery({ queryKey: pleadingsKey(p.code), queryFn: () => intakeApi.pleadings(p.code) });
  const drafts = useQuery({ queryKey: draftsKey(p.code), queryFn: () => intakeApi.list(p.code) });
  const loaded = evidence.data && pleadings.data && drafts.data;
  return {
    evidence: evidence.data?.length,
    pleadings: pleadings.data?.length,
    /** Our own pleadings (drafts and filed), listed under Our pleadings. */
    ours: drafts.data?.length,
    next: loaded ? nextStep(p, evidence.data!.length, pleadings.data!, drafts.data!) : null,
  };
}

type Step = { text: string; to?: string };

function nextStep(
  p: Proceeding,
  evidence: number,
  pleadings: Awaited<ReturnType<typeof intakeApi.pleadings>>,
  drafts: Awaited<ReturnType<typeof intakeApi.list>>,
): Step {
  const c = `/c/${encodeURIComponent(p.code)}`;
  // A pleading added before the parties: its heading names them, so its suggestions come first.
  if (p.parties.length === 0 && pleadings.length > 0)
    return { text: `Check the suggestions from ${pleadings[0].label}: parties, court details and lawyers (below).` };
  const unanswered = pleadings.find((r) => r.can_answer && r.responses.length === 0);
  if (unanswered) return { text: `Start a response to ${unanswered.label} (below, under Pleadings in the case).` };
  // A response to a claim served on us comes before a new claim of our own.
  const open = [...drafts]
    .sort((a, b) => Number(a.form === "nocc") - Number(b.form === "nocc"))
    .find((d) => !d.filed && d.gaps.length > 0);
  if (open) return { text: `${open.title}: ${open.gaps.length} item${open.gaps.length === 1 ? "" : "s"} still missing (below).` };
  if (evidence === 0 && pleadings.length === 0) return { text: "Add evidence or a pleading to begin." };
  if (p.claim_count === 0) return { text: "Record claims while you review the evidence.", to: `${c}/evidence` };
  if (p.parties.length === 0) return { text: "Add the parties.", to: `${c}/case/parties` };
  if (!p.court_file_number && drafts.length === 0) return { text: "Draft our pleading from the case (below, under Our pleadings)." };
  return { text: "Nothing pressing. Keep linking evidence to claims.", to: `${c}/claims` };
}

export function NextStepRow({ step }: { step: Step | null }) {
  if (!step) return null;
  return <Prop label="Next step">{step.to ? <Link to={step.to}>{step.text}</Link> : step.text}</Prop>;
}
