import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, DatePicker, Form, Input, Select, Skeleton } from "antd";
import { useState } from "react";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { transcriptsApi } from "./api";

/**
 * The one-time layout check before a file is read as a transcript: what the page and line numbers look like,
 * lines that joined the line above, and every line that was neither (shown, never dropped).
 */
export function LayoutCheckView({ code, label, onDone, onCancel }: {
  code: string; label: string; onDone: (id: number) => void; onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [title, setTitle] = useState("");
  const [takenOn, setTakenOn] = useState<string | null>(null);
  const [witness, setWitness] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const check = useQuery({
    queryKey: ["transcript-check", code, label],
    queryFn: () => transcriptsApi.check(code, label),
    retry: false,
    // A PDF's text may still be on its way.
    refetchInterval: (q) => ((q.state.error as ApiError | null)?.status === 409 ? 4000 : false),
  });
  const proceeding = useQuery({
    queryKey: ["proceeding", code],
    queryFn: () => api<Proceeding>(`proceedings/${encodeURIComponent(code)}`),
  });

  if (check.isPending) return <div className="tr-pad"><Skeleton active /></div>;
  if (check.isError) {
    const waiting = (check.error as ApiError).status === 409;
    return (
      <div className="tr-pad">
        <Alert type={waiting ? "info" : "error"} showIcon title={check.error.message}
          description={waiting ? "This page checks again by itself." : undefined} />
        <Button style={{ marginTop: 12 }} onClick={onCancel}>Close</Button>
      </div>
    );
  }
  const c = check.data;
  const save = async () => {
    setSaving(true);
    try {
      const made = await transcriptsApi.create(code, { label, title: title || c.title, taken_on: takenOn, witness_id: witness });
      qc.invalidateQueries({ queryKey: ["transcripts", code] });
      message.success(`Saved as ${made.label}.`);
      onDone(made.id);
    } catch (err) {
      message.error((err as Error).message);
    } finally {
      setSaving(false);
    }
  };
  const people = (proceeding.data?.parties ?? []).filter((p) => p.status !== "removed");

  return (
    <div className="tr-pad tr-check">
      <p className="muted">
        Read from the {c.source === "pdf" ? "PDF's text" : "text file"}. Nothing is saved until you choose Read as
        transcript.
      </p>
      <PropertyList labelWidth={180}>
        <Prop label="Pages">{c.page_count} (printed {c.first_page ?? "–"} to {c.last_page ?? "–"})</Prop>
        <Prop label="Numbered lines">{c.line_count}, usually {c.lines_per_page} a page</Prop>
        <Prop label="Joined to the line above">{c.wrapped}</Prop>
        <Prop label="Not placed">{c.unexplained === 0
          ? <StatusChip tone="ok">None</StatusChip>
          : <StatusChip tone="warn">{c.unexplained} {c.unexplained === 1 ? "line" : "lines"}, listed below</StatusChip>}</Prop>
      </PropertyList>
      {c.warnings.filter((w) => w.code !== "unexplained").map((w) => (
        <Alert key={w.code + w.message} type="warning" showIcon title={w.message} style={{ marginBottom: 8 }} />
      ))}
      {c.already.length > 0 && (
        <Alert type="info" showIcon style={{ marginBottom: 8 }} title="This file was read as a transcript before."
          action={<Button size="small" onClick={() => onDone(c.already[0])}>Open it</Button>} />
      )}
      <h2 className="tr-h2">First lines</h2>
      <div className="tr-sample">
        {c.sample.map((s) => (
          <div key={`${s.page}:${s.line}`} className="tr-ln">
            <span className="tr-no">{s.page}:{s.line}</span><span />
            <span className="tr-text">{s.text}</span>
          </div>
        ))}
      </div>
      {c.unexplained_lines.length > 0 && (
        <>
          <h2 className="tr-h2">Lines that were not placed</h2>
          <p className="muted">Page headings, certificates and stray text. They stay in the file; they are not testimony lines.</p>
          <div className="tr-sample">
            {c.unexplained_lines.map((u) => (
              <div key={`${u.page_index}:${u.source_line}`} className="tr-ln">
                <span className="tr-no">sheet {u.page_index}</span><span /><span className="tr-text">{u.text}</span>
              </div>
            ))}
          </div>
        </>
      )}
      <Form layout="vertical" className="tr-form" onFinish={save}>
        <Form.Item label="Title" htmlFor="tr-title">
          <Input id="tr-title" placeholder={c.title} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Form.Item>
        <Form.Item label="Witness (optional)" htmlFor="tr-witness">
          <Select id="tr-witness" allowClear showSearch optionFilterProp="label" value={witness ?? undefined}
            onChange={(v) => setWitness(v ?? null)}
            options={people.map((p) => ({ value: p.party_id, label: p.name }))} />
        </Form.Item>
        <Form.Item label="Taken on (optional)" htmlFor="tr-taken">
          <DatePicker id="tr-taken" onChange={(d) => setTakenOn(d ? d.format("YYYY-MM-DD") : null)} />
        </Form.Item>
        <div className="tr-actions">
          <Button type="primary" htmlType="submit" loading={saving} disabled={c.line_count === 0}>
            Read as transcript
          </Button>
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </Form>
    </div>
  );
}
