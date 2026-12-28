import { BookOutlined, DownloadOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Select } from "antd";
import { useRef } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { EditProp, ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { excerptsApi, linksKey, refreshExcerpts, transcriptsApi, type Transcript } from "./api";
import { CitesTab } from "./CitesTab";
import { ExcerptList } from "./ExcerptList";
import { LayoutState } from "./TranscriptTable";
import { saveFile } from "@caseorg/core-web/features/downloads/saveFile";

const enc = encodeURIComponent;

/**
 * The right panel of the list and of an open transcript: Excerpts for court, Cites and Exhibits, with the CSV actions.
 * `onOpen` and `onCheck` are given by the list only: they add the transcript's head above its excerpts.
 */
export function useTranscriptTabs({ code, transcript, onGo, onOpen, onCheck }: {
  code: string;
  transcript?: Transcript;
  onGo: (range: string) => void;
  onOpen?: () => void;
  onCheck?: () => void;
}) {
  const id = transcript?.id;
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const file = useRef<HTMLInputElement>(null);
  const excerpts = useQuery({ queryKey: ["excerpts", code, id], queryFn: () => excerptsApi.list(code, id!), enabled: !!id });
  const cites = useQuery({ queryKey: ["transcript-cites", code, id], queryFn: () => transcriptsApi.cites(code, id!), enabled: !!id });
  const links = useQuery({ queryKey: linksKey(code, id), queryFn: () => excerptsApi.links(code, id!), enabled: !!id });
  const exhibits = useQuery({ queryKey: ["transcript-exhibits", code, id], queryFn: () => excerptsApi.exhibits(code, id!), enabled: !!id });

  const onCsv = async (f?: File) => {
    if (!f || !id) return;
    try {
      const r = await excerptsApi.importCsv(code, id, f, "theirs");
      refreshExcerpts(qc, code, id);
      if (r.problems.length) {
        modal.warning({ title: `Imported ${r.imported}; ${r.problems.length} rows need a look`,
          content: <ul>{r.problems.map((p) => <li key={p.row}>Row {p.row}: {p.detail}</li>)}</ul> });
      } else message.success(`Imported ${r.imported} excerpts as theirs (read-only).`);
    } catch (err) {
      message.error((err as Error).message);
    } finally {
      if (file.current) file.current.value = "";
    }
  };
  const fileField = (
    <input ref={file} type="file" accept=".csv,text/csv" hidden aria-label="Excerpts for court CSV"
      onChange={(ev) => onCsv(ev.target.files?.[0])} />
  );
  if (!transcript) return { tabs: [] as PanelTab[], menu: undefined, csvItems: [] as ContextMenuItem[], fileField };

  const csvItems: ContextMenuItem[] = [
    { key: "import", label: "Import CSV", icon: <UploadOutlined />, onSelect: () => file.current?.click() },
    { key: "export", label: "Export CSV", icon: <DownloadOutlined />,
      onSelect: () => saveFile(excerptsApi.csvUrl(code, transcript.id)) },
  ];
  const menu: ContextMenuItem[] = [...csvItems, { key: "pdf", label: "Marked PDF", icon: <DownloadOutlined />,
    onSelect: () => saveFile(excerptsApi.pdfUrl(code, transcript.id)) }];
  const label = (text: string, n?: number) => ({ label: <>{text} <span className="tr-ct num">{n ?? "…"}</span></>, name: text });

  const about = (
    <PropertyList>
      <WitnessField code={code} transcript={transcript} />
      <Prop label="Taken on">{transcript.taken_on ? formatDate(transcript.taken_on) : undefined}</Prop>
      <Prop label="File"><RefLink className="id" to={evidenceUrl(code, transcript.evidence_label)}>{transcript.evidence_label}</RefLink></Prop>
    </PropertyList>
  );
  const tabs: PanelTab[] = [
    { key: "excerpts", ...label("Excerpts", excerpts.data?.length), name: "Excerpts for court", children: (
      <div className="tr-side">
        {onOpen && <ItemHead label={<span className="id">{transcript.label}</span>} meta={`${transcript.page_count} pages`}
          title={transcript.title} status={<LayoutState count={transcript.unexplained} />}
          actions={<>
            <Button icon={<BookOutlined aria-hidden />} onClick={onOpen}>Open transcript</Button>
            <Button onClick={onCheck}>Check lines</Button>
          </>} />}
        {onOpen && <div className="tr-about">{about}</div>}
        <PanelSection title="Excerpts for court" count={excerpts.data?.length} extra={<>
          <Button size="small" type="link" aria-label="Import CSV" onClick={() => file.current?.click()}>Import</Button>
          <Button size="small" type="link" aria-label="Export CSV" href={excerptsApi.csvUrl(code, transcript.id)} download>Export</Button>
        </>}>
          <ExcerptList code={code} transcript={transcript} rows={excerpts.data ?? []} onGo={onGo} />
        </PanelSection>
        {!onOpen && <PanelSection title="About this transcript">{about}</PanelSection>}
      </div>
    ) },
    { key: "cites", ...label("Cites", cites.data && links.data && cites.data.length + links.data.length), children: (
      <CitesTab code={code} cites={cites.data} links={links.data} failed={cites.isError || links.isError} onGo={onGo} />
    ) },
    { key: "exhibits", ...label("Exhibits", exhibits.data?.length), children: (
      <div className="tr-side">
        {(exhibits.data ?? []).length === 0 && <p className="muted">No exhibits are named in this testimony.</p>}
        {(exhibits.data ?? []).map((x) => (
          <div key={x.name} className="tr-item">
            <div><b>{x.name}</b>{" "}
              {x.evidence ? <><span className="muted">is</span>{" "}
                <RefLink className="id" to={evidenceUrl(code, x.evidence.label)}>{x.evidence.label}</RefLink> {x.evidence.title}</>
                : <StatusChip>Not matched to a court exhibit</StatusChip>}
            </div>
            <div className="tr-note">Named {x.count} {x.count === 1 ? "time" : "times"}:{" "}
              {x.at.slice(0, 6).map((r) => (
                <button key={`${r[0]}:${r[1]}`} type="button" className="tr-ref id" onClick={() => onGo(`${r[0]}:${r[1]}`)}>
                  {r[0]}:{r[1]}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    ) },
  ];
  return { tabs, menu, csvItems, fileField };
}

function WitnessField({ code, transcript }: { code: string; transcript: Transcript }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const proceeding = useQuery({
    queryKey: ["proceeding", code],
    queryFn: () => api<{ parties: { party_id: number; name: string; status: string; side_label?: string }[] }>(`proceedings/${enc(code)}`),
  });
  const people = (proceeding.data?.parties ?? []).filter((p) => p.status !== "removed");
  return (
    <EditProp label="Witness" empty="Choose the witness"
      value={transcript.witness && <StatusChip tone="info">{transcript.witness.name}</StatusChip>}
      edit={(done) => (
        <Select size="small" allowClear showSearch optionFilterProp="label" aria-label="Witness" placeholder="Choose the witness"
          style={{ width: "100%" }} value={transcript.witness?.id} autoFocus defaultOpen
          options={[...(transcript.witness && !people.some((p) => p.party_id === transcript.witness!.id)
            ? [{ value: transcript.witness.id, label: transcript.witness.name }] : []),
          ...people.map((p) => ({ value: p.party_id, label: p.name }))]}
          onChange={async (v) => {
            try {
              await transcriptsApi.update(code, transcript.id, { witness_id: v ?? null });
              qc.invalidateQueries({ queryKey: ["transcript", code, transcript.id] });
              qc.invalidateQueries({ queryKey: ["transcripts", code] });
              done();
            } catch (err) {
              message.error((err as Error).message);
            }
          }} />
      )} />
  );
}
