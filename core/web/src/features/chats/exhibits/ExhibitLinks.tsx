import { WarningOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { plural } from "../format";
import { sourceTarget, sourceWords, spansOf, type ExhibitAbout, type ExhibitRecord, type ExhibitWarning } from "./exhibit";
import "./exhibits.css";

/** What changed in a copy's sources since it was made: an icon and the words, never colour alone. */
function Warnings({ warnings }: { warnings: ExhibitWarning[] }) {
  if (!warnings.length) return null;
  return (
    <ul className="exhibit-warnings" role="status" aria-label="Changes since this copy was made">
      {warnings.map((w, i) => (
        <li key={i}>
          <WarningOutlined aria-hidden /> {w.detail}
        </li>
      ))}
    </ul>
  );
}

function MadeFrom({ code, copy }: { code: string; copy: ExhibitRecord }) {
  const labels = copy.made_from.flatMap((s) => (s.label ? [s.label] : []));
  return (
    <PanelSection title="Made from" count={copy.made_from.length}>
      <Warnings warnings={copy.warnings} />
      <ul className="exhibit-links">
        {copy.made_from.map((s, i) => {
          const at = sourceTarget(s);
          return (
            <li key={i}>
              {at && (
                <RefLink to={chatUrl(code, at.label, at)} title={`Open ${at.label} at ${s.span}`}>
                  Open chat <span className="mono">{at.label}</span> at {s.span}
                </RefLink>
              )}{" "}
              <span>{sourceWords(s)}</span>
            </li>
          );
        })}
        {copy.excerpt && (
          <li>
            {copy.excerpt.id != null && copy.excerpt.start && labels.length > 0 ? (
              <RefLink
                to={chatTimelineUrl(code, { sources: labels, at: copy.excerpt.start })}
                title="Open the chats side by side at the start of the excerpt"
              >
                Excerpt{copy.excerpt.title ? ` “${copy.excerpt.title}”` : ` ${copy.excerpt.id}`}
              </RefLink>
            ) : (
              <span>{copy.excerpt.words} (deleted since; the copy keeps what it printed)</span>
            )}
          </li>
        )}
      </ul>
      <p className="note">
        This copy was made in this app{copy.created_by ? ` by ${copy.created_by}` : ""} and never changes. A link opens the
        chat at the messages it printed.
      </p>
    </PanelSection>
  );
}

function Copies({ code, label, copies }: { code: string; label: string; copies: ExhibitRecord[] }) {
  return (
    <PanelSection title="Exhibit copies made from this chat" count={copies.length}>
      <ul className="exhibit-links">
        {copies.map((c) => (
          <li key={c.id}>
            <RefLink to={evidenceUrl(code, c.label!)} title={`Open ${c.label}`}>
              <span className="mono">{c.label}</span>
            </RefLink>{" "}
            <span>
              {spansOf(c, label)} · {plural(c.pages, "page")}
            </span>
            <div className="muted">{c.title}</div>
            <Warnings warnings={c.warnings} />
          </li>
        ))}
      </ul>
    </PanelSection>
  );
}

/** What an exhibit copy was made from, and the copies made from a chat. */
export function useExhibitAbout(code: string, label: string) {
  return useQuery({
    // Under "evidence", so making a copy (which refreshes evidence) refreshes this too.
    queryKey: ["evidence", code, label, "chat-exhibits"],
    queryFn: () => api<ExhibitAbout>(`proceedings/${code}/chat-exhibits/of/${encodeURIComponent(label)}`),
    retry: false,
  });
}

/**
 * In the evidence view of an item: what an exhibit copy of chat messages was made from, as links, and for a chat the
 * copies made from it. Both carry the warnings the server works out when a source was tagged or marked after the
 * copy was made. Shows nothing for other items, or where the product has no exhibit copies.
 */
export function ExhibitLinks({ code, label }: { code: string; label: string }) {
  const d = useExhibitAbout(code, label).data;
  if (!d) return null;
  return (
    <>
      {d.copy && <MadeFrom code={code} copy={d.copy} />}
      {d.copies.length > 0 && <Copies code={code} label={label} copies={d.copies} />}
    </>
  );
}
