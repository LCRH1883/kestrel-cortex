import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox } from "antd";
import { api } from "@caseorg/api-client/api";

type Settings = {
  enabled: boolean;
  disabled: boolean;
  queued: number;
  running: number;
  complete: number;
  cancelled: number;
  failed: number;
  recent: { id: number; state: string }[];
};

/** Machine-local consent. Opening the worksheet never starts a scan. */
export function LinkSettings({ code }: { code: string }) {
  const queryKey = ["link-settings", code];
  const root = `proceedings/${encodeURIComponent(code)}/intelligence`;
  const qc = useQueryClient();
  const settings = useQuery({
    queryKey, queryFn: () => api<Settings>(`${root}/link-settings`),
    refetchInterval: ({ state }) => state.data?.enabled ? 15000 : false,
  });
  const change = useMutation({
    mutationFn: (action: boolean | { id: number; operation: "retry" | "cancel" }) => typeof action === "object"
      ? api(`${root}/link-runs/${action.id}/${action.operation}`, { method: "POST" })
      : api(`${root}/link-settings`, { method: "PUT", body: JSON.stringify({ enabled: action }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  });
  const data = settings.data;
  return (
    <details className="cl-note">
      <summary>Automatic evidence matching{data && (data.disabled ? " · Unavailable" : data.enabled ? " · On" : " · Off")}</summary>
      {(settings.isError || change.isError) && <Alert type="error" message="Could not update matching settings. Refresh to check the current setting." />}
      {data && <>
        <Checkbox checked={data.enabled} onChange={(e) => change.mutate(e.target.checked)}
          disabled={change.isPending || (data.disabled && !data.enabled)}>
          Match new readings and changed facts in this case on this installation
        </Checkbox>
        <p>This checks permitted evidence for references and matching statements. New readings can suggest dated events. Links and events wait for review. Accepting an eligible ledger row can also suggest a credit event for separate review. Turning this off stops pending work and keeps decisions.</p>
        {data.enabled && !data.disabled && <ExistingReadings key={code} code={code} root={root} disabled={change.isPending} />}
        <div role="status">{data.queued} queued · {data.running} running · {data.complete} complete · {data.cancelled} cancelled · {data.failed} failed</div>
        {data.enabled && !data.disabled && data.recent.filter((job) => job.state === "failed").map((job) => (
          <Button key={job.id} size="small" disabled={change.isPending}
            onClick={() => change.mutate({ id: job.id, operation: "retry" })}>
            Retry failed search {job.id}
          </Button>
        ))}
        {data.recent.filter((job) => ["queued", "running"].includes(job.state)).map((job) => (
          <Button key={job.id} size="small" disabled={change.isPending} onClick={() => change.mutate({ id: job.id, operation: "cancel" })}>
            Cancel {job.state} search {job.id}
          </Button>
        ))}
      </>}
    </details>
  );
}

type Page = {
  ready: number;
  unavailable: number;
  next: number | null;
} & ({ token: string; labels: string[] } | { created: number });

function ExistingReadings({ code, root, disabled }: { code: string; root: string; disabled: boolean }) {
  const [selected, select] = useState<number[]>([]);
  const qc = useQueryClient();
  const scan = useMutation({
    mutationFn: (body: { after: number } | { token: string; selected: number[] }) =>
      api<Page>(`${root}/link-runs`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (page) => {
      select("labels" in page ? page.labels.map((_, i) => i) : []);
      if ("created" in page) void qc.invalidateQueries({ queryKey: ["link-settings"] });
    },
  });
  const page = scan.data;
  const busy = disabled || scan.isPending;
  return (
    <div>
      <p>Check existing evidence in groups of up to 20. Only permitted evidence with a current reading can be scanned. Court documents and correspondence are excluded. Previewing starts no jobs.</p>
      {scan.isError && <Alert type="error" message="Could not confirm this group. Refresh the preview and check job status." />}
      {!page && <Button disabled={busy} onClick={() => scan.mutate({ after: 0 })}>Preview existing evidence</Button>}
      {page && <div role="status">
        {"token" in page ? <>
          {page.ready} ready · {page.unavailable} without an eligible reading
          {page.ready > 0 && <>
            <div><Checkbox disabled={busy} checked={selected.length === page.ready}
              indeterminate={selected.length > 0 && selected.length < page.ready}
              onChange={(e) => select(e.target.checked ? page.labels.map((_, i) => i) : [])}>
              Select all readings in this group
            </Checkbox></div>
            {page.labels.map((label, i) => (
              <div key={label}>
                <Checkbox disabled={busy} aria-label={`Scan ${label}`} checked={selected.includes(i)}
                  onChange={(e) => select(e.target.checked ? [...selected, i] : selected.filter((id) => id !== i))} />
                {" "}<RefLink to={evidenceUrl(code, label)}>{label}</RefLink>
              </div>
            ))}
            <Button disabled={busy || !selected.length} onClick={() => scan.mutate({ token: page.token, selected })}>
              Scan {selected.length} for matches and events
            </Button>
          </>}
        </> : <>{page.created} newly queued · {page.ready - page.created} already requested</>}
        {page.next !== null && <Button disabled={busy} onClick={() => scan.mutate({ after: page.next! })}>
          {"token" in page && page.ready ? "Skip to next group" : "Preview next group"}
        </Button>}
        <Button disabled={busy} onClick={() => scan.reset()}>Close preview</Button>
      </div>}
    </div>
  );
}
