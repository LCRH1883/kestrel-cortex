import { DownloadOutlined, FileTextOutlined, LeftOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button } from "antd";
import { useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { excerptsApi, transcriptsApi } from "./api";
import { LayoutCheckView } from "./LayoutCheck";
import { TranscriptReader } from "./TranscriptReader";
import { useTranscriptTabs } from "./TranscriptSide";
import { TranscriptTable } from "./TranscriptTable";
import "@caseorg/core-web/features/evidence/dense.css";
import "./transcripts.css";

const RIGHT = { right: { def: 348, min: 300, max: 520 } };

/**
 * Evidence › Transcripts. With nothing open: view tabs, one filter bar and a table, the chosen transcript's excerpts
 * at the right. With one open: its pages (or the one-time layout check) and the same panel.
 * Address: ?t=<id>&at=45:12 opens a transcript at a line; ?check=EV-0001 opens the layout check for a file;
 * ?view=&q=&witness=&year=&excerpts= are the list's tab and filters.
 */
export function TranscriptsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const fileInput = useRef<HTMLInputElement>(null);
  const openId = Number(params.get("t")) || undefined;
  const checkLabel = params.get("check") ?? "";
  const at = params.get("at") ?? "";
  const [picked, setPicked] = useState<number>();
  const [tab, setTab] = useState("excerpts");

  const list = useQuery({ queryKey: ["transcripts", code], queryFn: () => transcriptsApi.list(code), enabled: !!code });
  // Counted apart: the list does not wait for them, and still works when they cannot be read.
  const counts = useQuery({ queryKey: ["excerpt-counts", code], queryFn: () => excerptsApi.counts(code), enabled: !!code });
  const detail = useQuery({
    queryKey: ["transcript", code, openId],
    queryFn: () => transcriptsApi.get(code, openId!),
    enabled: !!code && !!openId,
  });

  const go = (change: Record<string, string | undefined>, replace = false) =>
    setParams(() => {
      // Build on the address as it is now: a delayed search update must not bring back filters cleared since.
      const next = new URLSearchParams(window.location.search);
      for (const [k, v] of Object.entries(change)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      return next;
    }, { replace });

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    try {
      const made = await transcriptsApi.upload(code, file);
      message.success(`Added ${made.label} to the evidence. Check its layout next.`);
      qc.invalidateQueries({ queryKey: ["evidence"] });
      go({ check: made.label, t: undefined, at: undefined });
    } catch (err) {
      message.error((err as Error).message);
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const rows = list.data ?? [];
  const listing = !openId && !checkLabel;
  const open = openId ? detail.data : undefined;
  const selected = rows.find((t) => t.id === picked) ?? rows[0];
  const side = useTranscriptTabs({
    code,
    transcript: listing ? selected : checkLabel ? undefined : open,
    onGo: (range) => go({ t: String((listing ? selected : open)!.id), check: undefined, at: range }),
    onOpen: listing ? () => go({ t: String(selected!.id), check: undefined, at: undefined }) : undefined,
    onCheck: listing ? () => go({ check: selected!.evidence_label }) : undefined,
  });
  const fileField = (
    <input ref={fileInput} type="file" accept=".txt,.pdf,text/plain,application/pdf" hidden
      aria-label="Transcript file" onChange={(e) => onFile(e.target.files?.[0])} />
  );
  const add = () => fileInput.current?.click();
  const right = side.tabs.length ? {
    label: "Excerpts for court, cites and exhibits", tabs: side.tabs, activeTab: tab, onTabChange: setTab, menu: side.menu,
  } : undefined;

  if (listing) {
    return (
      <Workspace id="transcripts-list" limits={RIGHT} reveal={{ right: picked }} right={right}>
        {fileField}{side.fileField}
        <PageHeader title="Transcripts" sub={list.isSuccess && `${rows.length} in this case`}
          actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={add}>Add transcript</Button>} />
        <TranscriptTable code={code} rows={rows} loading={list.isPending} error={list.isError}
          excerpts={counts.data} excerptsFailed={counts.isError} params={params} go={go}
          onAdd={add} selected={selected?.id} onSelect={setPicked} />
      </Workspace>
    );
  }

  const back = (
    <Button type="text" size="small" icon={<LeftOutlined aria-hidden />} title="All transcripts"
      onClick={() => go({ t: undefined, check: undefined, at: undefined })}>Transcripts</Button>
  );
  const more = (
    <MoreMenu label="More transcript actions" items={[
      ...(open && !checkLabel ? side.csvItems : []),
      { key: "add", label: "Add transcript", icon: <PlusOutlined />, onSelect: add },
      ...rows.filter((t) => t.id !== openId).slice(0, 12).flatMap((t, i) => [
        ...(i === 0 ? [{ type: "divider" as const }] : []),
        { key: `t-${t.id}`, label: `Open ${t.label} ${t.title}`, icon: <FileTextOutlined />,
          onSelect: () => go({ t: String(t.id), check: undefined, at: undefined }) },
      ]),
    ]} />
  );
  return (
    <Workspace id="transcripts" limits={RIGHT} reveal={{ right: openId }} right={right}>
      {fileField}{side.fileField}
      {checkLabel ? (
        <PageHeader lead={back} title="Check the layout" sub={checkLabel} actions={more} />
      ) : (
        <PageHeader title={open?.title ?? "Transcript"}
          lead={<>{back}{open && <span className="id">{open.label}</span>}</>}
          sub={open?.taken_on && formatDate(open.taken_on)}
          actions={<>
            {open && <Button icon={<DownloadOutlined aria-hidden />} href={excerptsApi.pdfUrl(code, open.id)} download>Marked PDF</Button>}
            {more}
          </>} />
      )}
      {checkLabel ? (
        <LayoutCheckView code={code} label={checkLabel} onDone={(id) => go({ check: undefined, t: String(id) })}
          onCancel={() => go({ check: undefined })} />
      ) : open ? (
        <TranscriptReader key={open.id} code={code} transcript={open} at={at} onAt={(range) => go({ at: range })} />
      ) : detail.isError ? (
        <div className="tr-pad"><Alert type="error" showIcon title="This transcript is not in this case." /></div>
      ) : (
        <div className="tr-pad"><p className="muted">Loading…</p></div>
      )}
    </Workspace>
  );
}
