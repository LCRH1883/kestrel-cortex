import { useQuery } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { chatKeys } from "../api";
import { plural } from "../format";

type FlagKind = "backwards" | "duplicate" | "silence";

interface IntegrityFlag {
  kind: FlagKind;
  label: string;
  /** The flagged message, and the earlier one it is compared with. */
  seq: number;
  earlier_seq: number;
  local: string;
  sender: string;
  detail: string;
}

interface IntegrityResult {
  label: string;
  version: number;
  generation: number;
  messages: number;
  flags: IntegrityFlag[];
  rules: { kind: FlagKind; label: string; checked: boolean; text: string }[];
  note: string;
  counts: Record<FlagKind, number>;
}

/** A shape for every kind of flag, always next to its words. */
const MARK: Record<FlagKind, string> = { backwards: "↩", duplicate: "⧉", silence: "⏸" };
const PAGE = 200;

/**
 * Source tab: checks inside this one export (times that go backwards, possible duplicates, unusually long
 * silences). Run on request; nothing is stored. Each flag links to its messages. They are places to look at, not
 * conclusions, and the rule behind each is written out.
 */
export function IntegritySection({ code, label, version, gen }: {
  code: string;
  label: string;
  version: number;
  /** ?gen= when an older parse is being viewed. */
  gen?: number;
}) {
  const [asked, setAsked] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  useEffect(() => (setAsked(false), setLimit(PAGE)), [code, label, version, gen]);
  const checks = useQuery({
    queryKey: [...chatKeys.source(code, label), "integrity", version, gen ?? null],
    queryFn: () => {
      const p = new URLSearchParams({ v: String(version) });
      if (gen != null) p.set("gen", String(gen));
      return api<IntegrityResult>(`proceedings/${code}/chats/${encodeURIComponent(label)}/integrity?${p}`);
    },
    enabled: asked,
    retry: false,
  });
  const d = checks.data;
  const open = (seq: number) => chatUrl(code, label, { v: version, gen, msg: seq });
  return (
    <PanelSection title="Integrity checks" count={d?.flags.length} defaultOpen={false}>
      {!asked && (
        <>
          <p className="muted chat-small">
            Looks inside this export for times that go backwards, possible duplicates and unusually long silences.
          </p>
          <Button size="small" onClick={() => setAsked(true)}>
            Run the checks
          </Button>
        </>
      )}
      {asked && checks.isPending && <p className="muted">Checking…</p>}
      {checks.isError && <Alert type="error" showIcon title={checks.error.message} />}
      {d && (
        <>
          <p className="chat-small" role="status">
            {d.flags.length ? `${plural(d.flags.length, "flag")} in ` : "Nothing flagged in "}
            {plural(d.messages, "message")} (reading {d.generation}). {d.note}
          </p>
          <ul className="chat-integrity">
            {d.flags.slice(0, limit).map((f) => (
              <li key={`${f.kind}:${f.seq}`}>
                <b>
                  <span aria-hidden>{MARK[f.kind]}</span> {f.label}
                </b>{" "}
                <RefLink to={open(f.earlier_seq)}>message {f.earlier_seq}</RefLink> →{" "}
                <RefLink to={open(f.seq)}>message {f.seq}</RefLink>
                <div className="chat-small">{f.detail}</div>
              </li>
            ))}
          </ul>
          {d.flags.length > limit && (
            <Button size="small" onClick={() => setLimit((n) => n + PAGE)}>
              Show more of {d.flags.length - limit}
            </Button>
          )}
          <h4 className="chat-prof-h">What is checked</h4>
          <ul className="chat-integrity">
            {d.rules.map((r) => (
              <li key={r.kind} className="chat-small">
                <span aria-hidden>{MARK[r.kind]}</span> {r.label} · {d.counts[r.kind]}
                {!r.checked && " (not checked)"}: {r.text}
              </li>
            ))}
          </ul>
        </>
      )}
    </PanelSection>
  );
}
