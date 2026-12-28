import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Switch } from "antd";
import { api } from "@caseorg/api-client/api";
import { Block, SettingRow } from "./SettingsParts";

type Key = "facts" | "search";
type Models = { desktop: boolean } & Record<Key, { enabled: boolean; available: boolean }>;
const queryKey = ["embedded-models"];
const labels = { facts: "Find facts · Qwen 3.5 4B", search: "Meaning search · BGE-M3" };

export function EmbeddedModels() {
  const client = useQueryClient();
  const { data, error } = useQuery({
    queryKey, queryFn: () => api<Models>("settings/embedded-models"), retry: false,
  });
  const update = useMutation({
    mutationFn: (choice: { key: Key; enabled: boolean }) => api<Models>("settings/embedded-models", {
      method: "PATCH", body: JSON.stringify(choice),
    }),
    onSuccess: (result) => {
      client.setQueryData(queryKey, result);
      void client.invalidateQueries({ predicate: q => q.queryKey[0] !== queryKey[0] });
    },
  });
  if (error) return <Alert type="warning" title="On-device model settings unavailable" description={error.message} />;
  if (!data?.desktop) return null;
  return (
    <Block
      title="Built in to this app"
      hint="These use model files on this computer. Check what they propose against the original."
    >
      {(["facts", "search"] as const).map((key) => (
        <SettingRow
          key={key}
          label={labels[key]}
          hint={
            !data[key].available
              ? "Model or runtime unavailable"
              : key === "facts"
                ? "Suggests facts, and adds an “AI suggestion, check it” hint to some suggested evidence links."
                : "Prepare the search index again after switching this on."
          }
        >
          <span className="set-switch-word">{data[key].enabled ? "On" : "Off"}</span>
          <Switch
            aria-label={labels[key]}
            checked={data[key].enabled}
            loading={update.isPending && update.variables.key === key}
            disabled={update.isPending || (!data[key].available && !data[key].enabled)}
            onChange={(enabled) => update.mutate({ key, enabled })}
          />
        </SettingRow>
      ))}
      <p className="settings-note">Turning a model on runs a short check with made-up text.</p>
      {update.error && <Alert type="error" title={update.error.message} />}
    </Block>
  );
}
