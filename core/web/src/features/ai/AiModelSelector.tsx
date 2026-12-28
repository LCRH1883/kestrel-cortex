import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@caseorg/api-client/api";
import { FALLBACK_EFFORTS, FALLBACK_MODELS, loadSavedModelChoice } from "./modelChoices";
import { ModelPicker } from "./ModelPicker";
import type { AgentRegistryEntry, AiProfile, ManagedAgentId, ReasoningEffort } from "./types";

export { loadSavedModelChoice, reasoningEffortLabel } from "./modelChoices";

export interface ProfilePickerValue {
  profileId: number | null;
  modelId: string;
  reasoningEffort: ReasoningEffort;
  fastMode?: boolean;
}

export interface AgentPickerValue {
  agentId: ManagedAgentId;
  modelId: string;
  reasoningEffort: ReasoningEffort;
  fastMode?: boolean;
}

export interface ProfileModelSelectorProps {
  mode: "profile";
  profiles?: AiProfile[];
  value: ProfilePickerValue;
  onChange: (next: ProfilePickerValue) => void;
  disabled?: boolean;
  size?: "small" | "middle";
}

export interface AgentModelSelectorProps {
  mode: "agent";
  agents: AgentRegistryEntry[];
  value: AgentPickerValue;
  onChange: (next: AgentPickerValue) => void;
  disabled?: boolean;
  size?: "small" | "middle";
}

export type AiModelSelectorProps = ProfileModelSelectorProps | AgentModelSelectorProps;

/** Which AI service or agent does a job, with which model: one button that opens a small form. */
export function AiModelSelector(props: AiModelSelectorProps) {
  return props.mode === "agent" ? <AgentSelector {...props} /> : <ProfileSelector {...props} />;
}

const agentState = (a: AgentRegistryEntry) =>
  !a.available ? "Not installed" : a.auth?.signed_in || a.has_api_key || a.api_key_present ? "Connected" : "Sign in first";

function AgentSelector({ agents, value, onChange, disabled, size = "middle" }: AgentModelSelectorProps) {
  const agent = agents.find((a) => a.id === value.agentId) ?? agents[0];
  const efforts = agent?.reasoning_efforts?.length ? agent.reasoning_efforts : (FALLBACK_EFFORTS[agent?.id ?? ""] ?? []);
  return (
    <ModelPicker
      scope={`agent:${value.agentId}`}
      kind={agent?.id ?? ""}
      name={agent?.display_name ?? value.agentId}
      services={agents.map((a) => ({ value: a.id, label: a.display_name, state: agentState(a) }))}
      service={value.agentId}
      onService={(id) => {
        const saved = loadSavedModelChoice(`agent:${id}`);
        onChange({
          agentId: id as ManagedAgentId,
          modelId: saved?.modelId ?? "",
          reasoningEffort: saved?.reasoningEffort ?? "",
          fastMode: saved?.fastMode ?? false,
        });
      }}
      models={agent?.models?.length ? agent.models : (FALLBACK_MODELS[agent?.id ?? ""] ?? [])}
      efforts={efforts}
      supportsReasoning={agent?.supports_reasoning ?? efforts.length > 0}
      fast={agent}
      value={{ modelId: value.modelId, reasoningEffort: value.reasoningEffort, fastMode: !!value.fastMode }}
      onChange={(next) => onChange({ agentId: value.agentId, ...next })}
      state={agent ? agentState(agent) : "Not installed"}
      disabled={disabled}
      size={size}
    />
  );
}

function ProfileSelector({ profiles, value, onChange, disabled, size = "middle" }: ProfileModelSelectorProps) {
  const query = useQuery({
    queryKey: ["ai", "profiles"],
    queryFn: () => api<AiProfile[]>("ai/profiles"),
    enabled: profiles === undefined,
  });
  const enabled = useMemo(() => (profiles ?? query.data ?? []).filter((p) => p.enabled), [profiles, query.data]);
  const chosen = enabled.find((p) => p.id === value.profileId) ?? enabled.find((p) => p.is_default) ?? enabled[0] ?? null;
  const kind = chosen?.kind ?? "";
  const known = chosen?.models?.length ? chosen.models : (FALLBACK_MODELS[kind] ?? []);
  const efforts = chosen?.reasoning_efforts?.length ? chosen.reasoning_efforts : (FALLBACK_EFFORTS[kind] ?? []);
  const where = (p: AiProfile) => (p.destination === "local_ai" ? "On this computer" : "Online");
  return (
    <ModelPicker
      scope={chosen ? `profile:${chosen.id}` : ""}
      kind={kind}
      name={chosen?.name ?? ""}
      services={enabled.map((p) => ({ value: p.id, label: p.name, state: where(p) }))}
      service={chosen?.id}
      onService={(id) => {
        const saved = loadSavedModelChoice(`profile:${id}`);
        onChange({
          profileId: Number(id),
          modelId: saved?.modelId ?? "",
          reasoningEffort: saved?.reasoningEffort ?? enabled.find((p) => p.id === id)?.reasoning_effort ?? "",
          fastMode: saved?.fastMode ?? false,
        });
      }}
      models={[...new Set([chosen?.model_id, ...known].filter((m): m is string => !!m))]}
      defaultModel={chosen?.model_id}
      efforts={efforts}
      defaultEffort={chosen?.reasoning_effort}
      supportsReasoning={chosen?.supports_reasoning ?? efforts.length > 0}
      fast={chosen ?? undefined}
      value={{ modelId: value.modelId, reasoningEffort: value.reasoningEffort, fastMode: !!value.fastMode }}
      onChange={(next) => onChange({ profileId: chosen?.id ?? value.profileId, ...next })}
      state={!chosen ? "No AI service is set up"
        : chosen.destination === "local_ai" ? "On this computer" : chosen.has_api_key ? "Key saved" : "Key missing"}
      empty={!chosen}
      disabled={disabled}
      size={size}
    />
  );
}
