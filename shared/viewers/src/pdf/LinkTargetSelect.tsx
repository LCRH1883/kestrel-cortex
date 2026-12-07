import { useQuery } from "@tanstack/react-query";
import { Select } from "antd";
import { api, type ClaimRow } from "@caseorg/api-client/api";

/** A passage can be linked to an allegation or to a factual proposition (analysis workspace). */
export type LinkTarget = `claim:${string}` | `prop:${string}`;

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
  code,
  value,
  onChange,
  enabled = true,
  size,
}: {
  code: string;
  value?: LinkTarget;
  onChange: (t: LinkTarget) => void;
  enabled?: boolean;
  size?: "small" | "middle";
}) {
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled,
  });
  const props = useQuery({
    queryKey: ["propositions", code],
    queryFn: () => api<PropositionOption[]>(`proceedings/${code}/analysis/propositions`),
    enabled,
  });
  const options = [
    {
      label: "Allegations",
      options: (claims.data ?? []).map((c) => ({ value: `claim:${c.local_id}`, label: `${c.local_id} · ${c.title}` })),
    },
    ...(props.data?.length
      ? [
          {
            label: "Propositions",
            options: props.data.map((p) => ({ value: `prop:${p.local_id}`, label: `${p.local_id} · ${p.text}` })),
          },
        ]
      : []),
  ];
  return (
    <Select
      size={size}
      showSearch
      aria-label="Link to"
      placeholder="Choose an allegation or proposition"
      loading={claims.isPending}
      value={value}
      onChange={(v) => onChange(v as LinkTarget)}
      optionFilterProp="label"
      style={{ width: "100%" }}
      options={options}
    />
  );
}
