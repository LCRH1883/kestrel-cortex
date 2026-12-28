import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal, Select, Space } from "antd";
import { useState } from "react";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { downloadExport, productionApi, productionKeys, type ExportFailure, type ExportKind } from "./api";
import type { EditionDetail, ProductionRow } from "./types";
import { freezeWords, leakWords } from "./words";

/** "New production": a title and who it is for. Edition 1 starts as a draft. */
export function NewProductionModal({ code, open, onClose, onCreated }: {
  code: string; open: boolean; onClose: () => void; onCreated: (p: ProductionRow) => void;
}) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [recipient, setRecipient] = useState("");
  const create = useMutation({
    mutationFn: () => productionApi.create(code, title.trim(), recipient.trim()),
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
      setTitle("");
      setRecipient("");
      onCreated(p);
    },
  });
  return (
    <Modal open={open} title="New production" okText="Create" onCancel={onClose}
      okButtonProps={{ disabled: !title.trim(), loading: create.isPending }} onOk={() => create.mutate()} destroyOnHidden>
      <p>A production is a set of documents you give to the other side. It starts as a draft you can change.</p>
      <label className="field-label" htmlFor="prd-new-title">Title</label>
      <Input id="prd-new-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. First production"
        maxLength={200} autoFocus onPressEnter={() => title.trim() && create.mutate()} />
      <label className="field-label" htmlFor="prd-new-recipient">For (optional)</label>
      <Input id="prd-new-recipient" value={recipient} onChange={(e) => setRecipient(e.target.value)}
        placeholder="e.g. Defendant's counsel" maxLength={200} />
      {create.isError && <Alert type="error" title={create.error.message} style={{ marginTop: 8 }} />}
    </Modal>
  );
}

export interface DraftChoice {
  editionId: number;
  label: string;
}

/** "Add documents": evidence items into a draft edition (the latest version this case may use). */
export function AddDocumentsModal({ code, open, drafts, editionId, initial, version, existing, onClose, onAdded, onNewProduction }: {
  code: string;
  open: boolean;
  drafts: DraftChoice[];
  editionId: number | null;
  initial: string[];
  version?: { label: string; number: number };
  existing: (editionId: number) => string[];
  onClose: () => void;
  onAdded: (editionId: number) => void;
  onNewProduction: () => void;
}) {
  const qc = useQueryClient();
  const [target, setTarget] = useState<number | null>(editionId ?? drafts[0]?.editionId ?? null);
  const [labels, setLabels] = useState<string[]>(initial);
  const [errors, setErrors] = useState<string[]>([]);
  const evidence = useQuery({
    queryKey: ["evidence", code],
    queryFn: ({ signal }) => api<EvidenceRow[]>(`proceedings/${code}/evidence`, { signal }),
    enabled: open,
  });
  const already = new Set(target ? existing(target) : []);
  const options = (evidence.data ?? [])
    .filter((r) => !already.has(r.label))
    .map((r) => ({ value: r.label, label: `${r.label} · ${r.title}` }));
  const add = useMutation({
    mutationFn: async () => {
      const failed: string[] = [];
      for (const label of labels) {
        try {
          await productionApi.addEntry(code, target!, label, version?.label === label ? version.number : undefined);
        } catch (err) {
          failed.push(`${label}: ${(err as Error).message}`);
        }
      }
      return failed;
    },
    onSuccess: (failed) => {
      void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
      void qc.invalidateQueries({ queryKey: productionKeys.edition(code, target) });
      void qc.invalidateQueries({ queryKey: productionKeys.preflight(code, target) });
      for (const l of labels) void qc.invalidateQueries({ queryKey: productionKeys.item(code, l) });
      setErrors(failed);
      if (!failed.length) {
        setLabels([]);
        onAdded(target!);
      }
    },
  });
  return (
    <Modal open={open} title="Add documents to a production" okText="Add" onCancel={onClose} destroyOnHidden
      okButtonProps={{ disabled: !target || !labels.length, loading: add.isPending }} onOk={() => add.mutate()}>
      {drafts.length === 0 ? (
        <Space direction="vertical">
          <p>There is no draft production to add to. Start a new production first.</p>
          <Button onClick={onNewProduction}>New production…</Button>
        </Space>
      ) : (
        <>
          <label className="field-label" htmlFor="prd-add-target">Add to</label>
          <Select id="prd-add-target" style={{ width: "100%" }} value={target ?? undefined} onChange={setTarget}
            options={drafts.map((d) => ({ value: d.editionId, label: d.label }))} />
          <label className="field-label" htmlFor="prd-add-items">Evidence</label>
          <Select id="prd-add-items" mode="multiple" style={{ width: "100%" }} value={labels} onChange={setLabels}
            loading={evidence.isPending} options={options} optionFilterProp="label"
            placeholder="Type an EV label or part of a title" aria-describedby="prd-add-help" />
          <p id="prd-add-help" className="muted">
            {version && labels.includes(version.label)
              ? `${version.label} will be added as version ${version.number}. If it is already in the draft, remove that entry first. Other items use their latest available version.`
              : "The latest version this case may use is added. Press Check afterwards to see if anything stops it being produced."}
          </p>
          {errors.length > 0 && (
            <Alert type="error" title="Some documents were not added" description={<ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul>} />
          )}
        </>
      )}
    </Modal>
  );
}

/** Freeze: says in plain words that a frozen edition never changes. */
export function FreezeModal({ code, production, edition, open, onClose }: {
  code: string; production: ProductionRow; edition: EditionDetail; open: boolean; onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const words = freezeWords(production, edition);
  const freeze = useMutation({
    mutationFn: () => productionApi.freeze(code, edition.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
      void qc.invalidateQueries({ queryKey: productionKeys.edition(code, edition.id) });
      void qc.invalidateQueries({ queryKey: productionKeys.preflight(code, edition.id) });
      void qc.invalidateQueries({ queryKey: ["production-status", code] });
      message.success(`Edition ${edition.number} is frozen.`);
      onClose();
    },
    onError: () => void qc.invalidateQueries({ queryKey: productionKeys.preflight(code, edition.id) }),
  });
  return (
    <Modal open={open} title={words.title} okText={words.ok} cancelText="Not yet" onCancel={onClose}
      okButtonProps={{ loading: freeze.isPending }} onOk={() => freeze.mutate()} destroyOnHidden>
      {words.body.map((line) => <p key={line}>{line}</p>)}
      {freeze.isError && <Alert type="error" title={freeze.error.message}
        description="The list now shows what to fix." />}
    </Modal>
  );
}

/** Export: the production folder for the other side and, separately, your private log. */
export function ExportModal({ code, edition, open, initial, onClose }: {
  code: string; edition: EditionDetail; open: boolean; initial?: ExportKind; onClose: () => void;
}) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState<ExportKind | null>(null);
  const [failure, setFailure] = useState<ExportFailure | null>(null);
  async function run(kind: ExportKind) {
    setBusy(kind);
    setFailure(null);
    try {
      const res = await downloadExport(code, edition.id, kind);
      if ("filename" in res) message.success(`Saved ${res.filename}.`);
      else setFailure(res);
    } catch (err) {
      setFailure({ status: 0, detail: (err as Error).message });
    } finally {
      setBusy(null);
    }
  }
  const leak = failure?.findings?.length ? leakWords(failure.findings) : null;
  return (
    <Modal open={open} title={`Export edition ${edition.number}`} onCancel={onClose} footer={<Button onClick={onClose}>Close</Button>} destroyOnHidden>
      <section className="prd-export">
        <h3>Production folder</h3>
        <p>For the other side: the files named by production number, with an index. No evidence labels, notes or tags.</p>
        <Button type={initial === "private-log" ? "default" : "primary"} loading={busy === "folder"} disabled={!!busy}
          onClick={() => void run("folder")}>Download production folder</Button>
      </section>
      <section className="prd-export">
        <h3>Private log</h3>
        <p>For you only, marked PRIVATE: which evidence each production number is, and why. Never send it to the other side.</p>
        <Button type={initial === "private-log" ? "primary" : "default"} loading={busy === "private-log"} disabled={!!busy}
          onClick={() => void run("private-log")}>Download private log</Button>
      </section>
      {failure && (
        <Alert type="error" role="alert" style={{ marginTop: 12 }}
          title={leak ? leak.heading : failure.detail}
          description={leak ? <ul>{leak.lines.map((l) => <li key={l}>{l}</li>)}</ul>
            : failure.blocked?.length ? <ul>{failure.blocked.map((b) => <li key={b.production_number}>{b.message}</li>)}</ul>
            : undefined} />
      )}
    </Modal>
  );
}
