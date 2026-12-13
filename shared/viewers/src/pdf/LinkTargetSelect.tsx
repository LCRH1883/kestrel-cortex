import { useQuery } from "@tanstack/react-query";
import { Button, Select } from "antd";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { passageTargets, type LinkTarget } from "./linkTargets";
import { sourceUses, type Anchor } from "./types";

export type { LinkTarget } from "./linkTargets";

/** Use the reader's cache so reopening a linked passage cannot preselect the same target again. */
export function usePassageTargets(code: string, anchor: Anchor | null, choice?: LinkTarget) {
  const uses = useQuery({
    queryKey: ["uses", code, anchor?.label, anchor?.version],
    queryFn: () => sourceUses(code, anchor!.label, anchor!.version),
    enabled: !!anchor,
  });
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!anchor,
  });
  const props = useQuery({
    queryKey: ["propositions", code],
    queryFn: () => api<PropositionOption[]>(`proceedings/${code}/analysis/propositions`),
    enabled: !!anchor,
  });
  const ready = !!anchor && uses.isSuccess && claims.isSuccess && props.isSuccess;
  const available = choice && (choice.startsWith("claim:")
    ? claims.data?.some((c) => choice === `claim:${c.local_id}`)
    : props.data?.some((p) => choice === `prop:${p.local_id}`));
  const failed = [uses, claims, props].filter((q) => q.isError);
  return {
    ...passageTargets(uses.data ?? [], anchor, ready && available ? choice : undefined),
    claims: claims.data ?? [],
    propositions: props.data ?? [],
    pending: uses.isPending || claims.isPending || props.isPending,
    error: uses.isError ? "Could not check existing links." : failed.length ? "Could not load link targets." : null,
    retry: () => Promise.all(failed.map((q) => q.refetch())),
  };
}

interface PropositionOption {
  local_id: string;
  text: string;
}

export function targetBody(t: LinkTarget): { claim?: string; proposition?: string } {
  const [kind, id] = [t.slice(0, t.indexOf(":")), t.slice(t.indexOf(":") + 1)];
  return kind === "claim" ? { claim: id } : { proposition: id };
}

export function claimTarget(localId?: string): LinkTarget | undefined {
  return localId ? `claim:${localId}` : undefined;
}

/** One grouped picker: Allegations, then Propositions. */
export function LinkTargetSelect({
  targets,
  onChange,
  size,
}: {
  targets: ReturnType<typeof usePassageTargets>;
  onChange: (t: LinkTarget) => void;
  size?: "small" | "middle";
}) {
  if (targets.error) {
    return (
      <div role="alert">
        {targets.error}{" "}
        <Button size="small" onClick={() => void targets.retry()}>Retry</Button>
      </div>
    );
  }
  function option(value: LinkTarget, id: string, title: string) {
    const disabled = targets.linked.has(value);
    return { value, disabled, label: `${id} · ${disabled ? "Already linked · " : ""}${title}` };
  }
  const options = [
    {
      label: "Allegations",
      options: targets.claims.map((c) => option(`claim:${c.local_id}`, c.local_id, c.title)),
    },
    ...(targets.propositions.length
      ? [
          {
            label: "Propositions",
            options: targets.propositions.map((p) => option(`prop:${p.local_id}`, p.local_id, p.text)),
          },
        ]
      : []),
  ];
  return (
    <Select
      size={size}
      showSearch={{ optionFilterProp: "label" }}
      aria-label="Link to"
      placeholder="Allegation or proposition"
      loading={targets.pending}
      disabled={targets.pending}
      value={targets.selected}
      onChange={(v) => onChange(v as LinkTarget)}
      popupMatchSelectWidth={420}
      styles={{ popup: { root: { maxWidth: "calc(100vw - 24px)" } } }}
      optionRender={(option) => (
        <span style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{option.label}</span>
      )}
      style={{ width: "100%" }}
      options={options}
    />
  );
}
