import { InfoCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Modal, Table } from "antd";
import { useRef, useState, type ChangeEvent } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readImportText } from "../../../readImportText";
import type { ScopeKind } from "../api";
import {
  downloadArgdown,
  importArgdown,
  MAX_BYTES,
  type ArgdownImportResult,
  type ArgdownNotUnderstood,
  type ArgdownProposed,
} from "./api";
import "./argdown.css";

const KIND_WORDS: Record<string, string> = { inference: "Reasoning step", proposition: "Proposition" };

/**
 * Argdown on the proof map (its ⋯ menu). Export writes the visible scope as Argdown text; import only
 * proposes suggestions (origin "import") for the review queue — the database stays the one authority.
 */
export function useArgdown(code: string, scope: { kind: ScopeKind; id: string } | null) {
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const exporting = useMutation({
    mutationFn: () => downloadArgdown(code, scope!),
    onSuccess: (name) => message.success(`Downloaded ${name}.`),
    onError: (e: Error) => message.error(e.message || "The export could not be prepared."),
  });
  return {
    canExport: !!scope && !exporting.isPending,
    exportNow: () => exporting.mutate(),
    openImport: () => setOpen(true),
    dialog: open ? <ImportDialog code={code} onClose={() => setOpen(false)} /> : null,
  };
}

function ImportDialog({ code, onClose }: { code: string; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [reading, setReading] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ text: string; result: ArgdownImportResult } | null>(null);
  const [done, setDone] = useState<ArgdownImportResult | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const tooLarge = new Blob([text]).size > MAX_BYTES;

  const run = useMutation({
    mutationFn: ({ dryRun, text }: { dryRun: boolean; text: string }) => importArgdown(code, text, dryRun),
    onSuccess: (result, { dryRun, text }) => {
      if (dryRun) setPreview({ text, result });
      else {
        setDone(result);
        void qc.invalidateQueries({ predicate: (q) => JSON.stringify(q.queryKey).includes("suggestion") });
      }
    },
  });

  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f || reading || run.isPending) return;
    run.reset();
    setPreview(null);
    setFileError(null);
    setReading(true);
    try {
      if (f.size > 2 * MAX_BYTES + 2) throw new Error(`${f.name} is larger than 200 KB. Import it in parts.`);
      setText(await readImportText(f));
    } catch (err) {
      setFileError(err instanceof Error ? err.message : "The file could not be read.");
    } finally {
      setReading(false);
    }
  };

  const current = preview && preview.text === text ? preview.result : null;
  const toPropose = current?.proposed.filter((p) => !p.exists).length ?? 0;
  const suggestionsHref = `/c/${encodeURIComponent(code)}/analysis/suggestions?origin=import`;

  const footer = done
    ? [
        <Button key="close" onClick={onClose}>
          Close
        </Button>,
        <Button
          key="queue"
          type="primary"
          onClick={() => {
            onClose();
            navigate(suggestionsHref);
          }}
        >
          Review imported suggestions
        </Button>,
      ]
    : [
        <Button key="cancel" onClick={onClose}>
          Cancel
        </Button>,
        <Button
          key="preview"
          aria-label="Preview"
          aria-busy={run.isPending && run.variables?.dryRun}
          disabled={!text.trim() || tooLarge || run.isPending || reading || !!fileError}
          loading={run.isPending && run.variables?.dryRun}
          onClick={() => run.mutate({ dryRun: true, text })}
        >
          Preview
        </Button>,
        <Button
          key="submit"
          type="primary"
          aria-label={`Propose ${toPropose || ""} suggestion${toPropose === 1 ? "" : "s"}`}
          aria-busy={run.isPending && run.variables?.dryRun === false}
          disabled={!current || toPropose === 0 || run.isPending || reading || !!fileError}
          loading={run.isPending && run.variables?.dryRun === false}
          title={!current ? "Preview first" : toPropose === 0 ? "Nothing new to propose" : undefined}
          onClick={() => run.mutate({ dryRun: false, text })}
        >
          Propose {toPropose || ""} suggestion{toPropose === 1 ? "" : "s"}
        </Button>,
      ];

  return (
    <Modal open title="Import Argdown" onCancel={onClose} footer={footer} width={820} destroyOnHidden>
      <div className="ad-dialog">
        <p className="an-note">
          <InfoCircleOutlined aria-hidden /> An import only proposes suggestions for review. Nothing is added to your
          working analysis until you accept it, and accepting is not a finding.
        </p>
        {done ? (
          <ResultView result={done} href={suggestionsHref} onNavigate={onClose} code={code} />
        ) : (
          <>
            <label className="ad-label" htmlFor="ad-text">
              Argdown text
            </label>
            <Input.TextArea
              id="ad-text"
              value={text}
              disabled={reading || run.isPending}
              onChange={(e) => { setText(e.target.value); setFileError(null); }}
              autoSize={{ minRows: 8, maxRows: 16 }}
              spellCheck={false}
              className="ad-text"
              placeholder={"<Argument title>: what the step says\n\n(1) [P1]\n(2) [New statement]: its text\n----\n(3) [A12]"}
            />
            <div className="ad-row">
              <Button size="small" aria-label="Choose a file…" aria-busy={reading}
                loading={reading} disabled={run.isPending} onClick={() => fileInput.current?.click()}>
                Choose a file…
              </Button>
              <input ref={fileInput} type="file" accept=".argdown,.ad,.txt,.md,text/plain" hidden onChange={onFile} />
              <span className="cl-meta">Up to 200 KB and 100 arguments. Statements, arguments, premise-conclusion structures and support or attack relations are read; anything else is listed as not understood.</span>
            </div>
            {fileError && <Alert type="error" showIcon title={fileError} />}
            {tooLarge && <Alert type="error" showIcon title="This text is larger than 200 KB. Import it in parts." />}
            {run.isError && <Alert type="error" showIcon title={(run.error as Error).message} />}
            {preview && !current && <p className="cl-meta">The text changed since the preview. Preview again before proposing.</p>}
            {current && <PreviewView result={current} code={code} />}
          </>
        )}
      </div>
    </Modal>
  );
}

function StateCell({ p, preview, code }: { p: ArgdownProposed; preview: boolean; code: string }) {
  const words = p.exists ? "Already proposed" : preview ? "Will be proposed" : "Proposed";
  if (!p.local_id) return <>{words}</>;
  return (
    <>
      {words} as{" "}
      <RefLink to={`/c/${encodeURIComponent(code)}/analysis/suggestions?status=all&sel=${encodeURIComponent(p.local_id)}`}>
        {p.local_id}
      </RefLink>
    </>
  );
}

function ProposedTable({ rows, preview, code }: { rows: ArgdownProposed[]; preview: boolean; code: string }) {
  return (
    <Table<ArgdownProposed>
      size="small"
      pagination={false}
      rowKey={(r) => `${r.line}-${r.kind}-${r.title}`}
      dataSource={rows}
      columns={[
        { title: "Line", dataIndex: "line", width: 60 },
        { title: "Kind", dataIndex: "kind", width: 130, render: (k: string) => KIND_WORDS[k] ?? k },
        { title: "What", dataIndex: "title" },
        { title: "State", key: "state", width: 190, render: (_v, r) => <StateCell p={r} preview={preview} code={code} /> },
        {
          title: "Problems",
          key: "problems",
          width: 260,
          render: (_v, r) =>
            r.problems.length === 0 ? (
              <span className="warn-line">
                <span className="dot m-ok" aria-hidden />
                None
              </span>
            ) : (
              <span className="warn-line">
                <span className="dot m-warn" aria-hidden />
                <span>
                  {r.problems.length} problem{r.problems.length === 1 ? "" : "s"}: {r.problems.map((p) => p.message).join(" ")}
                </span>
              </span>
            ),
        },
      ]}
    />
  );
}

function NotUnderstood({ rows }: { rows: ArgdownNotUnderstood[] }) {
  if (rows.length === 0) return <p className="cl-meta">Every line was understood.</p>;
  return (
    <>
      <h3 className="ad-h">Not understood ({rows.length})</h3>
      <ul className="ad-list">
        {rows.map((r, i) => (
          <li key={`${r.line}-${i}`}>
            <span className="cl-meta">Line {r.line}:</span> <code>{r.text}</code>
            {r.reason && <div className="cl-meta">{r.reason}</div>}
          </li>
        ))}
      </ul>
    </>
  );
}

function PreviewView({ result, code }: { result: ArgdownImportResult; code: string }) {
  return (
    <div className="ad-preview" aria-live="polite">
      <h3 className="ad-h">What would be proposed ({result.proposed.length})</h3>
      {result.proposed.length === 0 ? (
        <p className="cl-meta">Nothing in this text can be proposed.</p>
      ) : (
        <ProposedTable rows={result.proposed} preview code={code} />
      )}
      <p className="cl-meta">
        A statement that matches no record (by its title, such as [P3], [A12] or [A12 · element]) is proposed as a new
        proposition; the reasoning step that uses it can be accepted only after that proposition is accepted and the
        step edited to use it. Attack and support relations become notes on the step.
      </p>
      <NotUnderstood rows={result.not_understood} />
    </div>
  );
}

function ResultView({ result, href, onNavigate, code }: {
  result: ArgdownImportResult; href: string; onNavigate: () => void; code: string;
}) {
  const created = result.proposed.filter((p) => p.created).length;
  return (
    <div className="ad-preview" aria-live="polite">
      <p role="status" className="warn-line">
        <span className="dot m-ok" aria-hidden />
        {created} new suggestion{created === 1 ? "" : "s"} proposed
        {result.proposed.length > created ? `; ${result.proposed.length - created} already in the queue` : ""}.{" "}
        <RefLink to={href} onClick={onNavigate}>
          Open the suggestions imported from Argdown
        </RefLink>
      </p>
      <ProposedTable rows={result.proposed} preview={false} code={code} />
      <NotUnderstood rows={result.not_understood} />
    </div>
  );
}
