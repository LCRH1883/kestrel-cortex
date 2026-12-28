import { CheckOutlined, FilePdfOutlined, FileWordOutlined, PlusOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Modal, Spin } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { downloadSchedule, scheduleApi, scheduleKeys } from "./api";
import { PrivilegeGrid } from "./PrivilegeGrid";
import { PrivilegeRowPanel, ScheduleSummaryPanel } from "./PrivilegeRowPanel";
import type { ScheduleDetail } from "./types";
import { approveWords, scheduleControls, versionLine, type Control } from "./scheduleWords";
import { ProductionTabs } from "./ProductionTabs";
import { ReasonButton } from "./ReasonButton";

const num = (v: string | null) => (v && /^\d+$/.test(v) ? Number(v) : null);

/** Court case → Productions → Privilege list: the draft Form 22 Part 4 list, its versions, rows and descriptions. */
export function PrivilegeListView({ code }: { code: string }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [params, setParams] = useSearchParams();
  const [approving, setApproving] = useState(false);
  const [reveal, setReveal] = useState(0);
  const [panel, setPanel] = useState("item");
  const list = useQuery({ queryKey: scheduleKeys.list(code), queryFn: () => scheduleApi.list(code) });
  const versions = list.data ?? [];
  const asked = num(params.get("version"));
  const scheduleId = asked ?? versions[versions.length - 1]?.id ?? null;
  const rowId = num(params.get("row"));
  const detail = useQuery({
    queryKey: scheduleKeys.detail(code, scheduleId),
    queryFn: () => scheduleApi.detail(code, scheduleId as number),
    enabled: scheduleId !== null,
  });
  const schedule = detail.data;
  const show = (next: { version?: number | null; row?: number | null }) => {
    const p = new URLSearchParams(params);
    p.set("view", "privilege");
    if (next.version !== undefined) {
      if (next.version === null) p.delete("version"); else p.set("version", String(next.version));
      p.delete("row");
    }
    if (next.row !== undefined) {
      if (next.row === null) p.delete("row"); else p.set("row", String(next.row));
    }
    setParams(p);
  };
  // A row that has gone (removed, or another version chosen) clears the selection.
  useEffect(() => {
    if (schedule && rowId !== null && !schedule.rows.some((r) => r.id === rowId)) show({ row: null });
  }, [schedule, rowId]); // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = (id?: number) => {
    void qc.invalidateQueries({ queryKey: scheduleKeys.list(code) });
    if (id) void qc.invalidateQueries({ queryKey: scheduleKeys.detail(code, id) });
  };
  const start = useMutation({
    mutationFn: () => scheduleApi.start(code),
    onSuccess: (s: ScheduleDetail) => {
      qc.setQueryData(scheduleKeys.detail(code, s.id), s);
      refresh();
      show({ version: s.id });
      message.success(s.number === 1 ? "Privilege list started." : `Version ${s.number} started from version ${s.number - 1}.`);
    },
    onError: (err: Error) => message.error(err.message),
  });
  const exporting = useMutation({
    mutationFn: (fmt: "docx" | "pdf") => downloadSchedule(code, scheduleId as number, fmt),
    onSuccess: (res) => {
      if ("filename" in res && !res.verified) {
        message.warning(`Saved ${res.filename}. LibreOffice was not available, so this PDF is marked unverified: check it against the Word copy.`, 8);
      } else if ("filename" in res) message.success(`Saved ${res.filename} to your downloads.`);
      else message.error(res.detail);
    },
  });

  const controls = scheduleControls(schedule, versions);
  const startButton = (
    <Button type="primary" loading={start.isPending} onClick={() => start.mutate()}>Start the list</Button>
  );
  const exportItem = (fmt: "docx" | "pdf", label: string, icon: ReactNode, c: Control) => ({
    key: fmt, label, icon, ...(exporting.isPending ? { disabled: true, reason: "Saving…" } : c), onSelect: () => exporting.mutate(fmt),
  });

  return (
    <Workspace
      id="privilege-list-rows"
      right={schedule ? {
        label: "Row details",
        activeTab: rowId ? panel : "version",
        onTabChange: setPanel,
        tabs: [
          {
            key: "item", label: "Item",
            children: <PrivilegeRowPanel code={code} schedule={schedule} rowId={rowId} onRemoved={() => show({ row: null })} />,
          },
          { key: "version", label: "Version", children: <ScheduleSummaryPanel schedule={schedule} /> },
        ],
      } : { title: "Details", label: "Row details", content: <p className="court-note">Start the privilege list to see its documents.</p> }}
      reveal={{ right: rowId ? `${rowId}-${reveal}` : undefined }}
      limits={{ right: { def: 348, min: 300, max: 640 } }}
    >
      <PageHeader title="Productions" sub="Documents you keep back, for Part 4 of the list of documents (Form 22)" actions={versions.length > 0 && <>
        <PickMenu label="Version" hideLabel outlined value={String(scheduleId)} onChange={(id) => show({ version: Number(id) })}
          options={[...versions].reverse().map((s) => ({ value: String(s.id), label: versionLine(s) }))} />
        {schedule?.approved ? (
          <ReasonButton primary label="Export to Word" icon={<FileWordOutlined aria-hidden />} control={controls.word}
            loading={exporting.isPending && exporting.variables === "docx"} onClick={() => exporting.mutate("docx")} />
        ) : (
          <ReasonButton primary label="Approve…" icon={<CheckOutlined aria-hidden />} control={controls.approve} onClick={() => setApproving(true)} />
        )}
        <MoreMenu label="More privilege list actions" items={[
          exportItem("docx", "Export to Word", <FileWordOutlined />, controls.word),
          exportItem("pdf", "Export to PDF", <FilePdfOutlined />, controls.pdf),
          { type: "divider", key: "d-version" },
          { key: "new_version", label: "New version", icon: <PlusOutlined />, ...controls.newVersion, onSelect: () => start.mutate() },
        ]} />
      </>} />
      <ProductionTabs code={code} />
      <div className="court-page prd-centre">
        {schedule && (
          <p className="prd-line" role="status">
            {schedule.approved ? <><CheckOutlined aria-hidden /> Approved: never changes. Not filed or served.</>
              : schedule.problems.length > 0 ? <><WarningOutlined className="cell2-warn" aria-hidden /> {schedule.problems.length === 1
                ? "1 row needs" : `${schedule.problems.length} rows need`} attention before you can approve this version.</>
                : "Draft: follows your privilege reviews until you approve it."}
          </p>
        )}
        {list.isPending && <Spin />}
        {list.isError && <Alert type="error" title={list.error.message} />}
        {detail.isError && <Alert type="error" title={detail.error.message} />}
        {list.isSuccess && versions.length === 0 && (
          <EmptyState title="No privilege list yet" actions={startButton}>
            It lists the documents you keep back as privileged, for Part 4 of your affidavit of documents.
          </EmptyState>
        )}
        {schedule && (
          <PrivilegeGrid code={code} schedule={schedule} selectedId={rowId}
            onSelect={(id) => { show({ row: id }); setPanel("item"); setReveal((n) => n + 1); }} />
        )}
        {schedule && (
          <p className="court-note">
            Every copy is marked “DRAFT — not filed or served”. The list never shows your evidence numbers or private reasons.
          </p>
        )}
      </div>
      {approving && schedule && (
        <ApproveModal code={code} schedule={schedule} onClose={() => setApproving(false)}
          onApproved={() => { setApproving(false); refresh(schedule.id); }} />
      )}
    </Workspace>
  );
}

function ApproveModal({ code, schedule, onClose, onApproved }: {
  code: string; schedule: ScheduleDetail; onClose: () => void; onApproved: () => void;
}) {
  const [checked, setChecked] = useState(false);
  const { message } = App.useApp();
  const words = approveWords(schedule);
  const approve = useMutation({
    mutationFn: () => scheduleApi.approve(code, schedule.id),
    onSuccess: () => { message.success(`Version ${schedule.number} approved.`); onApproved(); },
  });
  return (
    <Modal open title={words.title} onCancel={onClose} okText="Approve" cancelText="Cancel"
      okButtonProps={{ disabled: !checked, loading: approve.isPending }} onOk={() => approve.mutate()}>
      {words.body.map((line) => <p key={line}>{line}</p>)}
      <Checkbox checked={checked} onChange={(e) => setChecked(e.target.checked)}>{words.tick}</Checkbox>
      {approve.isError && <Alert type="error" title={approve.error.message} style={{ marginTop: 12 }} />}
    </Modal>
  );
}
