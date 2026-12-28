import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Radio } from "antd";
import { useState } from "react";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { listStages, moveCase, stagesKey } from "./stagesApi";

/** Court case → Details: the case's stage on the All cases board. Saved at once and recorded in the activity log. */
export function CaseStageField({ proceeding: p }: { proceeding: Proceeding }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const stages = useQuery({ queryKey: stagesKey, queryFn: listStages });
  const current = p.stage ?? null;
  const options = [
    { value: 0, label: "No stage" },
    ...(stages.data ?? [])
      .filter((s) => !s.hidden || s.id === current)
      .map((s) => ({ value: s.id, label: s.hidden ? `${s.name} (hidden)` : s.name })),
  ];

  async function change(value: number) {
    setBusy(true);
    try {
      await moveCase(p.code, value === 0 ? null : value);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["proceeding", p.code] }),
        qc.invalidateQueries({ queryKey: ["proceedings"] }),
      ]);
      message.success("Stage changed.");
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't change the stage.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Radio.Group aria-label="Stage" disabled={busy || stages.isPending} value={current ?? 0} options={options}
      onChange={(e) => void change(e.target.value as number)} />
  );
}
