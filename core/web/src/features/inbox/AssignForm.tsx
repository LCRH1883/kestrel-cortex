import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { StatusDot } from "../evidence/StatusDot";
import { AUDIENCES, PURPOSES, RELEVANCE, type AssignResponse } from "./types";

interface Choice {
  proceeding?: string;
  purpose: string;
  audience: string;
  relevance: string;
}

const ACTION_TEXT: Record<string, string> = {
  create_grant: "Will be added",
  approve_existing: "Will be approved again",
  already_approved: "Already in this proceeding",
};

/**
 * Assign one or more inbox copies to a proceeding, in the right panel:
 * choose, preview (dry run), confirm. Nothing changes until "Assign".
 */
export function AssignForm({ ids, onDone }: { ids: number[]; onDone?: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [choice, setChoice] = useState<Choice>({
    purpose: "litigation",
    audience: "private",
    relevance: "potentially_relevant",
  });
  const [preview, setPreview] = useState<AssignResponse | null>(null);
  const idKey = ids.join(",");

  useEffect(() => setPreview(null), [idKey]);

  const body = () => JSON.stringify({ ids, action: "assign", ...choice });
  const run = (dryRun: boolean) =>
    api<AssignResponse>(`inbox/bulk${dryRun ? "?dry_run=1" : ""}`, { method: "POST", body: body() });

  const previewMut = useMutation({
    mutationFn: () => run(true),
    onSuccess: setPreview,
    onError: (e: Error) => message.error(e.message),
  });
  const apply = useMutation({
    mutationFn: () => run(false),
    onSuccess: (r) => {
      message.success(`${r.count} item(s) assigned to ${r.proceeding}`);
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
      queryClient.invalidateQueries({ queryKey: ["item-review"] });
      setPreview(null);
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const update = (patch: Partial<Choice>) => {
    setChoice((c) => ({ ...c, ...patch }));
    setPreview(null);
  };
  const adding = preview?.items.filter((i) => i.action !== "already_approved").length ?? 0;

  return (
    <div className="form-rows">
      <PropertyList labelWidth={84}>
        <Prop label="Proceeding">
          <Select
            size="small"
            aria-label="Proceeding"
            style={{ width: "100%" }}
            placeholder="Choose…"
            value={choice.proceeding}
            onChange={(v) => update({ proceeding: v })}
            options={(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
          />
        </Prop>
        <Prop label="Purpose">
          <Select
            size="small"
            aria-label="Purpose"
            style={{ width: "100%" }}
            value={choice.purpose}
            onChange={(v) => update({ purpose: v })}
            options={PURPOSES}
          />
        </Prop>
        <Prop label="Audience">
          <Select
            size="small"
            aria-label="Audience"
            style={{ width: "100%" }}
            value={choice.audience}
            onChange={(v) => update({ audience: v })}
            options={AUDIENCES}
          />
        </Prop>
        <Prop label="Relevance">
          <Select
            size="small"
            aria-label="Relevance when assigned"
            style={{ width: "100%" }}
            value={choice.relevance}
            onChange={(v) => update({ relevance: v })}
            options={RELEVANCE}
          />
        </Prop>
      </PropertyList>
      <p className="note" style={{ margin: 0 }}>
        Assigning makes these copies usable in the chosen proceeding only. Other proceedings still can&apos;t see them.
        Attachments and parent emails are not assigned automatically.
      </p>

      {preview && (
        <div role="status" style={{ display: "grid", gap: 4 }}>
          <div style={{ fontWeight: 600 }}>
            Preview: {adding} of {preview.count} item(s) will be added to {preview.proceeding}. Nothing has changed yet.
          </div>
          {preview.items.map((i) => (
            <div key={i.acquisition_id} style={{ lineHeight: "20px" }}>
              <div style={{ display: "flex", gap: 8, alignItems: "baseline", minWidth: 0 }}>
                <span className="mono">{i.label}</span>
                <span className="cell-ellipsis" style={{ flex: 1 }}>
                  {i.title}
                </span>
                <StatusDot tone={i.action === "already_approved" ? "neutral" : "ok"}>{ACTION_TEXT[i.action] ?? i.action}</StatusDot>
              </div>
              {i.warnings.map((w, k) => (
                <div key={k} className="note" style={{ margin: 0, color: "#8a5a00" }}>
                  {w}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}

      <div className="row-end">
        {preview ? (
          <>
            <Button size="small" onClick={() => setPreview(null)}>
              Back
            </Button>
            <Button size="small" type="primary" loading={apply.isPending} onClick={() => apply.mutate()}>
              Assign to {choice.proceeding}
            </Button>
          </>
        ) : (
          <Button
            size="small"
            type="primary"
            disabled={!choice.proceeding}
            loading={previewMut.isPending}
            onClick={() => previewMut.mutate()}
          >
            Preview assignment
          </Button>
        )}
      </div>
    </div>
  );
}
