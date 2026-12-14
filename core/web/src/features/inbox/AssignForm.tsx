import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { StatusDot } from "../evidence/StatusDot";
import { AUDIENCES, PURPOSES, RELEVANCE, type AssignResponse } from "./types";

interface Choice {
  proceedings: string[];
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
export function AssignForm({
  ids,
  assignedCodes = [],
  onDone,
  multiple = false,
}: {
  ids: number[];
  assignedCodes?: string[];
  onDone?: () => void;
  multiple?: boolean;
}) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const assignedSet = new Set(assignedCodes);
  const [choice, setChoice] = useState<Choice>({
    proceedings: [],
    purpose: "litigation",
    audience: "private",
    relevance: "potentially_relevant",
  });
  const [prepared, setPrepared] = useState<{ response: AssignResponse; body: string } | null>(null);
  const idKey = ids.join(",");

  useEffect(() => setPrepared(null), [idKey]);

  const { proceedings: selectedCases, ...options } = choice;
  const body = JSON.stringify({ ids, action: "assign", ...options,
    ...(multiple ? { proceedings: selectedCases } : { proceeding: selectedCases[0] }),
  });
  const preview = prepared?.body === body ? prepared.response : null;
  const run = (dryRun: boolean, payload: string) =>
    api<AssignResponse>(`inbox/bulk${dryRun ? "?dry_run=1" : ""}`, { method: "POST", body: payload });

  const previewMut = useMutation({
    mutationFn: (payload: string) => run(true, payload),
    onSuccess: (response, payload) => setPrepared({ response, body: payload }),
    onError: (e: Error) => message.error(e.message),
  });
  const apply = useMutation({
    mutationFn: (payload: string) => run(false, payload),
    onSuccess: (r) => {
      message.success(`${r.count} item(s) assigned to ${r.cases?.map((result) => result.proceeding).join(", ") ?? r.proceeding}`);
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["item-review"] });
      setPrepared(null);
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const update = (patch: Partial<Choice>) => {
    setChoice((c) => ({ ...c, ...patch }));
    setPrepared(null);
  };
  const plans = preview?.cases ?? (preview ? [{ proceeding: preview.proceeding, items: preview.items, count: preview.count }] : []);

  return (
    <div className="form-rows">
      {assignedCodes.length > 0 && (
        <p className="note" style={{ margin: 0 }}>
          Already in <span className="mono">{assignedCodes.join(", ")}</span>. Choose another proceeding only if you
          want to manually share this copy there.
        </p>
      )}
      <PropertyList labelWidth={84}>
        <Prop label={multiple ? "Cases" : "Proceeding"}>
          <Select
            size="small"
            aria-label={multiple ? "Cases" : "Proceeding"}
            style={{ width: "100%" }}
            mode={multiple ? "multiple" : undefined}
            maxCount={multiple ? 20 : undefined}
            showSearch={{ optionFilterProp: "label" }}
            placeholder={multiple ? "Select one or more cases" : "Choose…"}
            value={multiple ? selectedCases : selectedCases[0]}
            onChange={(v: string | string[]) => update({ proceedings: Array.isArray(v) ? v : [v] })}
            disabled={apply.isPending}
            options={(proceedings.data ?? []).map((p) => ({
              value: p.code,
              label: assignedSet.has(p.code) ? `${p.code} · ${p.title} (already assigned)` : `${p.code} · ${p.title}`,
            }))}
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
        Each chosen case receives access to the selected copies. Select attachments separately to assign them too.
      </p>

      {plans.map((plan) => (
        <div key={plan.proceeding} role="status" style={{ display: "grid", gap: 4 }}>
          <div style={{ fontWeight: 600 }}>
            {plan.proceeding} · {plan.items.filter((i) => i.action !== "already_approved").length} of {plan.count} items to add
          </div>
          {plan.items.map((i) => (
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
      ))}

      <div className="row-end">
        {preview ? (
          <>
            <Button size="small" disabled={apply.isPending} onClick={() => setPrepared(null)}>
              Back
            </Button>
            <Button size="small" type="primary" loading={apply.isPending} onClick={() => apply.mutate(body)}>
              {selectedCases.length === 1 ? `Assign to ${selectedCases[0]}` : `Assign to ${selectedCases.length} cases`}
            </Button>
          </>
        ) : (
          <Button
            size="small"
            type="primary"
            disabled={!selectedCases.length || apply.isPending}
            loading={previewMut.isPending}
            onClick={() => previewMut.mutate(body)}
          >
            Preview assignment
          </Button>
        )}
      </div>
    </div>
  );
}
