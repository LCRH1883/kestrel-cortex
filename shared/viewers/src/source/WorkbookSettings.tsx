import { api } from "@caseorg/api-client/api";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Modal } from "antd";
import { useState } from "react";
import type { HiddenGroup, ReaderModel, WorkbookCounts } from "./types";

const labels: Record<HiddenGroup, string> = {
  rows: "Hidden rows", columns: "Hidden columns", sheets: "Hidden sheets", very_hidden: "Very Hidden sheets",
};
const groups = Object.keys(labels) as HiddenGroup[];
interface Props { code: string; model: ReaderModel }
interface Preview { include: HiddenGroup[]; counts: WorkbookCounts | null; preview: string }

function describeSelection({ include, counts }: Preview) {
  if (!counts || !include.length) return "Use visible cells only";
  return "Include " + include.map((group) => {
    const name = group === "very_hidden" ? labels[group] : labels[group].toLowerCase();
    return `${name} (${counts[group]})`;
  }).join(", ");
}

export function WorkbookSettings({ code, model }: Props) {
  const [open, setOpen] = useState(false);
  const busy = model.latest_run?.status === "pending" || model.latest_run?.status === "running";
  return <>
    <Button size="small" disabled={busy} onClick={() => setOpen(true)}>Workbook settings</Button>
    {open && !busy && <WorkbookDialog code={code} model={model} close={() => setOpen(false)} />}
  </>;
}

function WorkbookDialog({ code, model, close }: Props & { close: () => void }) {
  const { label, version, run } = model;
  const counts = run?.workbook_counts;
  const previous = counts ? run?.details.included_hidden ?? [] : [];
  const [include, setInclude] = useState<HiddenGroup[]>(previous);
  const [confirmed, confirm] = useState(false);
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const path = `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/workbook`;
  const readerKey = ["reader", code, label, version];
  const preview = useMutation({
    gcTime: 0,
    mutationFn: () => api<Preview>(path, { method: "POST", body: JSON.stringify({ include }) }),
    onError: () => { void qc.invalidateQueries({ queryKey: readerKey }); },
  });
  const apply = useMutation({
    gcTime: 0,
    mutationFn: (sample: Preview) => api(path, {
      method: "POST", body: JSON.stringify({ include: sample.include, preview: sample.preview, confirmed }),
    }),
    onSuccess: () => {
      close();
      message.info("New workbook reading queued.");
      void qc.invalidateQueries({ queryKey: ["evidence", code, label] });
    },
    onError: () => { preview.reset(); confirm(false); },
    onSettled: () => { void qc.invalidateQueries({ queryKey: readerKey }); },
  });
  const busy = preview.isPending || apply.isPending;
  const sample = preview.data;
  const changed = !counts || groups.some((group) => previous.includes(group) !== include.includes(group));
  const error = preview.error ?? apply.error;
  function toggle(group: HiddenGroup, checked: boolean) {
    setInclude(checked ? [...include, group] : include.filter((item) => item !== group));
    preview.reset();
    apply.reset();
    confirm(false);
  }
  return <Modal open title={`Workbook settings · ${label} · v${version}`} width={560}
    okText="Start new reading" onOk={() => { if (sample && confirmed && !busy) apply.mutate(sample); }}
    onCancel={() => { if (!apply.isPending) close(); }} confirmLoading={apply.isPending}
    okButtonProps={{ disabled: !sample || !confirmed || busy }} cancelButtonProps={{ disabled: apply.isPending }}>
    <div className="src-csv-settings">
      {counts ? <>
        <p>Choose which hidden cells to include in this reading. Each setting applies across the workbook.
          A hidden row on a hidden sheet requires both selections.</p>
        {groups.filter((group) => counts[group] > 0).map((group) =>
          <Checkbox key={group} checked={include.includes(group)} disabled={busy}
            onChange={(e) => toggle(group, e.target.checked)}>{labels[group]} ({counts[group]})</Checkbox>)}
      </> : <p>This reading lacks separate counts for hidden and Very Hidden sheets.
        Start a reading with visible cells only, then reopen Workbook settings to review the counts.</p>}
      <Alert type="warning" showIcon title="Applies to every case with access to this file version"
        description="Included text can appear in search, analysis, sync and permitted exports. Excluding it again changes current search results. Earlier readings, citations and copies remain available." />
      <Button disabled={busy || !changed} loading={preview.isPending}
        onClick={() => { confirm(false); apply.reset(); preview.mutate(); }}>Review selection</Button>
      {sample && <>
        <div role="status">{describeSelection(sample)}</div>
        <Checkbox checked={confirmed} disabled={busy} onChange={(e) => confirm(e.target.checked)}>
          I reviewed these settings and their effect on all cases with access.
        </Checkbox>
      </>}
      {error && <Alert type="error" showIcon title={error.message} />}
    </div>
  </Modal>;
}
