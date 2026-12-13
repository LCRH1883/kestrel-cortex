import { Alert, App, Button, Input, Spin } from "antd";
import { useEffect, useId, useState } from "react";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { StatusDot } from "../../evidence/StatusDot";
import {
  percent,
  useCaseSuggestions,
  useFileChat,
  usePreviewFiling,
  type CaseSuggestion,
  type FileResponse,
} from "./suggestionsApi";

const STRENGTH = {
  strong: { tone: "ok", match: "Strong match", reason: "Strong" },
  weak: { tone: "neutral", match: "Weak match", reason: "Weak" },
} as const;

/**
 * Which case an unfiled chat may belong to, in the Inbox's right panel: reasons in words, a title to keep or
 * change, the scripts it is written in and who produced it. "File into …" first shows what filing would do and
 * its warnings; nothing changes until that is confirmed.
 */
export function CaseSuggestions({ acquisitionId, pending }: { acquisitionId: number; pending: boolean }) {
  const { message } = App.useApp();
  const fid = useId();
  const chat = useCaseSuggestions(acquisitionId, pending);
  const preview = usePreviewFiling(acquisitionId);
  const file = useFileChat(acquisitionId);
  const [title, setTitle] = useState<string>();
  const [plan, setPlan] = useState<FileResponse | null>(null);

  useEffect(() => {
    setTitle(undefined);
    setPlan(null);
  }, [acquisitionId]);

  if (chat.isPending) return <Spin size="small" aria-label="Loading suggestions" />;
  if (chat.isError) return <Alert type="error" showIcon title="The suggestions could not be loaded." />;
  const c = chat.data;
  if (!c) return <p className="note" style={{ margin: 0 }}>This chat is already in a case.</p>;

  const shownTitle = title ?? c.suggested_title.title;
  const body = (proceeding: string) => ({ proceeding, title: shownTitle.trim() });
  const fail = (e: Error) => message.error(e.message);
  const ask = (s: CaseSuggestion) => preview.mutate(body(s.proceeding), { onSuccess: setPlan, onError: fail });
  const confirm = () =>
    plan?.proceeding &&
    file.mutate(body(plan.proceeding), {
      onSuccess: (out) => {
        message.success(`${out.label ?? c.label} filed into ${out.proceeding}`);
        setPlan(null);
      },
      onError: fail,
    });
  const warnings = plan?.items.flatMap((i) => i.warnings) ?? [];

  return (
    <div className="form-rows">
      <PropertyList labelWidth={84}>
        <Prop label="Title">
          <Input
            id={`${fid}-title`}
            size="small"
            aria-label="Title for this chat"
            aria-describedby={`${fid}-title-note`}
            maxLength={300}
            value={shownTitle}
            onChange={(e) => {
              setTitle(e.target.value);
              setPlan(null);
            }}
          />
          <div id={`${fid}-title-note`} className="note" style={{ margin: 0 }}>
            Suggested: {c.suggested_title.basis_label.toLowerCase()}. Saved when you file the chat.
          </div>
        </Prop>
        <Prop label="Written in">
          {c.languages.length ? (
            c.languages.map((l) => (
              <div key={l.script}>
                {l.label} <span className="num muted">· {percent(l.share)} of the letters</span>
              </div>
            ))
          ) : (
            <span className="muted">{pending ? "Still being read" : "No text to count"}</span>
          )}
        </Prop>
        <Prop label="Produced by">
          {c.produced_by.label}
          <div className="note" style={{ margin: 0 }}>{c.produced_by.detail}</div>
        </Prop>
      </PropertyList>

      {c.suggestions.length === 0 && (
        <p className="note" role="status" style={{ margin: 0 }}>
          No suggestion: {pending ? "the chat is still being read." : "no sender, number, account or party name in this chat matches a case."}{" "}
          You can still choose a case under “Assign to proceeding”.
        </p>
      )}
      {c.suggestions.map((s) => (
        <section key={s.proceeding} aria-label={`Suggested case ${s.proceeding}`} style={{ display: "grid", gap: 4 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "baseline", minWidth: 0 }}>
            <span className="mono">{s.proceeding}</span>
            <span className="cell-ellipsis" style={{ flex: 1 }}>
              {s.proceeding_label}
              {s.proceeding_status === "closed" ? " (closed)" : ""}
            </span>
            <StatusDot tone={STRENGTH[s.strength].tone}>{STRENGTH[s.strength].match}</StatusDot>
          </div>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {s.reasons.map((r, i) => (
              <li key={i} style={{ lineHeight: "20px" }}>
                <strong>{STRENGTH[r.strength].reason}:</strong> {r.text}
              </li>
            ))}
          </ul>
          {plan?.proceeding === s.proceeding ? (
            <div role="status" style={{ display: "grid", gap: 4 }}>
              <div style={{ fontWeight: 600 }}>
                Nothing has changed yet. Filing makes this chat usable in {s.proceeding} only (litigation, private), as
                “{plan.title}”.
              </div>
              {warnings.length ? (
                <ul style={{ margin: 0, paddingLeft: 18 }} aria-label="Warnings before filing">
                  {warnings.map((w, i) => (
                    <li key={i} style={{ color: "#8a5a00" }}>Warning: {w}</li>
                  ))}
                </ul>
              ) : (
                <div className="note" style={{ margin: 0 }}>No warnings for this chat.</div>
              )}
              <div className="row-end">
                <Button size="small" onClick={() => setPlan(null)}>
                  Back
                </Button>
                <Button size="small" type="primary" loading={file.isPending} onClick={confirm}>
                  Confirm: file into {s.proceeding}
                </Button>
              </div>
            </div>
          ) : (
            <div className="row-end">
              <Button
                size="small"
                loading={preview.isPending && preview.variables?.proceeding === s.proceeding}
                onClick={() => ask(s)}
              >
                File into {s.proceeding}…
              </Button>
            </div>
          )}
        </section>
      ))}
      <p className="note" style={{ margin: 0 }}>
        Suggestions are worked out on this computer from senders, numbers, accounts and party names. No AI is asked,
        and nothing is filed until you confirm.
      </p>
    </div>
  );
}
