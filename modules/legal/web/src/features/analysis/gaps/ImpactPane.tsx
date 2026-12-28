import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { errorText, gapsApi, gapsKeys, type ImpactTarget } from "./api";

const KIND_WORDS: Record<string, string> = { prop: "Proposition", inference: "Reasoning step", use: "Evidence use" };

/**
 * "Review impact": which shown reasoning steps name the target as a premise, which steps rely on those,
 * their conclusions and arguments, and the challenges aimed at the target. A listing only — nothing is changed.
 */
export function ImpactPane({ code, target }: { code: string; target: ImpactTarget | null }) {
  const impact = useQuery({
    queryKey: target ? gapsKeys.impact(code, target) : ["analysis-gaps", code, "impact", "none"],
    queryFn: () => gapsApi.impact(code, target!),
    enabled: !!target,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

  if (!target) {
    return (
      <div className="an-pad gp-pane">
        <p className="an-none">
          Review impact lists the reasoning steps that rely on a proposition, an evidence use or a reasoning step. Select
          a gap about one of those.
        </p>
      </div>
    );
  }
  if (impact.isPending) return <Skeleton active className="gp-wait" />;
  if (impact.isError) return <Alert type="error" showIcon banner title={errorText(impact.error, "review impact")} />;
  const d = impact.data;
  return (
    <div className="gp-pane gp-impact">
      <div className="an-pad">
        <div className="an-title">
          {KIND_WORDS[d.target.kind] ?? d.target.kind} {d.target.label}
        </div>
        <p className="gp-listing-note" role="note">
          {d.note}
        </p>
      </div>
      <PanelSection title="Reasoning steps that rely on it" count={d.steps.length}>
        {d.steps.length === 0 ? (
          <div className="an-pad an-none">No shown reasoning step names it as a premise.</div>
        ) : (
          <ul className="gp-steps">
            {d.steps.map((s) => (
              <li key={`${s.local_id}-${s.depth}`} data-depth={Math.min(s.depth, 4)}>
                <div>
                  <Link to={s.href} className="id">
                    {s.local_id}
                  </Link>{" "}
                  <span className="gp-rel">{s.relation}</span>
                  {s.depth > 1 && <span className="cl-meta"> · indirect (level {s.depth})</span>}
                </div>
                <div className="gp-step-text">{s.reasoning}</div>
                <div className="cl-meta">
                  Concludes: {s.conclusion.label}
                  {s.argument ? ` · Argument: ${s.argument.title}` : ""}
                  {s.review_status ? ` · ${cap(s.review_status)}` : ""}
                </div>
                {s.flags.length > 0 && (
                  <ul className="gp-flags" aria-label={`Review prompts for ${s.local_id}`}>
                    {s.flags.map((f, i) => (
                      <li key={i}><span className="dot m-warn" aria-hidden /> Review prompt: {f.text}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
      <PanelSection title="Conclusions" count={d.conclusions.length}>
        {d.conclusions.length === 0 ? (
          <div className="an-pad an-none">None.</div>
        ) : (
          <ul className="gp-plain">
            {d.conclusions.map((c) => (
              <li key={`${c.kind}:${c.id}`}>
                <span className="cl-meta">{KIND_WORDS[c.kind] ?? cap(c.kind)}</span> {c.label}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
      <PanelSection title="Arguments" count={d.arguments.length}>
        {d.arguments.length === 0 ? (
          <div className="an-pad an-none">None.</div>
        ) : (
          <ul className="gp-plain">
            {d.arguments.map((a) => (
              <li key={a.id}>
                {a.title} <span className="cl-meta">· {cap(a.side)}</span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
      <PanelSection title="Challenges aimed at it" count={d.challenges.length}>
        {d.challenges.length === 0 ? (
          <div className="an-pad an-none">None recorded.</div>
        ) : (
          <ul className="gp-plain">
            {d.challenges.map((c) => (
              <li key={c.id}>
                <span className="gp-rel">{c.kind_label}</span> <span className="cl-meta">on {c.target}</span>
                <div className="gp-step-text">{c.reasoning}</div>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
    </div>
  );
}

function cap(s: string) {
  return s ? s[0].toUpperCase() + s.slice(1).replace(/_/g, " ") : s;
}
