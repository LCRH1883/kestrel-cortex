import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { StatusDot } from "../evidence/StatusDot";
import { CasePick } from "./CasePick";
import { MAX_CASES } from "./caseHintWords";
import { Disclosure } from "./Disclosure";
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
 * File one or more inbox copies in a case, in the right panel:
 * choose, preview (dry run), confirm. Nothing changes until "File in …".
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
      message.success(`${r.count} item(s) filed in ${r.cases?.map((result) => result.proceeding).join(", ") ?? r.proceeding}`);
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
        <p className="note">
          Already in <span className="mono">{assignedCodes.join(", ")}</span>. Choose another proceeding only if you
          want to manually share this copy there.
        </p>
      )}
      <CasePick
        ids={ids}
        label={multiple ? "Cases" : "Proceeding"}
        multiple={multiple}
        value={selectedCases}
        onChange={(v) => update({ proceedings: multiple ? v.slice(0, MAX_CASES) : v })}
        disabled={apply.isPending}
        empty={proceedings.isPending ? "Loading cases…" : "No case yet. Start one from the case menu."}
        cases={(proceedings.data ?? []).map((p) => ({ ...p, note: assignedSet.has(p.code) ? "already assigned" : undefined }))}
      />
      <Disclosure label="Filing options" hint="Purpose, who may see it">
      <PropertyList labelWidth={84}>
        <Prop label="Purpose">
          <Select
            size="small"
            aria-label="Purpose"
            className="full-width"
            value={choice.purpose}
            onChange={(v) => update({ purpose: v })}
            options={PURPOSES}
          />
        </Prop>
        <Prop label="Audience">
          <Select
            size="small"
            aria-label="Audience"
            className="full-width"
            value={choice.audience}
            onChange={(v) => update({ audience: v })}
            options={AUDIENCES}
          />
        </Prop>
        <Prop label="Relevance">
          <Select
            size="small"
            aria-label="Relevance when assigned"
            className="full-width"
            value={choice.relevance}
            onChange={(v) => update({ relevance: v })}
            options={RELEVANCE}
          />
        </Prop>
      </PropertyList>
      </Disclosure>
      <p className="note">
        Each chosen case receives access to the selected copies. Select attachments separately to file them too.
      </p>

      {plans.map((plan) => (
        <div key={plan.proceeding} role="status" className="inbox-plan">
          <strong>
            {plan.proceeding} · {plan.items.filter((i) => i.action !== "already_approved").length} of {plan.count} items to add
          </strong>
          {plan.items.map((i) => (
            <div key={i.acquisition_id}>
              <div className="inbox-plan-item">
                <span className="mono">{i.label}</span>
                <span className="cell-ellipsis">
                  {i.title}
                </span>
                <StatusDot tone={i.action === "already_approved" ? "neutral" : "ok"}>{ACTION_TEXT[i.action] ?? i.action}</StatusDot>
              </div>
              {i.warnings.map((w, k) => (
                <div key={k} className="note inbox-warn">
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
            <Button disabled={apply.isPending} onClick={() => setPrepared(null)}>
              Back
            </Button>
            <Button type="primary" loading={apply.isPending} onClick={() => apply.mutate(body)}>
              {selectedCases.length === 1 ? `File in ${selectedCases[0]}` : `File in ${selectedCases.length} cases`}
            </Button>
          </>
        ) : (
          <Button
            block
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
