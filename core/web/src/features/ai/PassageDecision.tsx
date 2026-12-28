import { CheckOutlined, CloseOutlined, CopyOutlined, EditOutlined, ExportOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input } from "antd";
import { useState, type ReactNode } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { absoluteUrl, copyText, openInNewTab } from "@caseorg/ui/menus/copy";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { AiMark } from "./AiMark";
import { tagList } from "./decisionEdit";
import { changeChoices, editsChanged, historyRows, passageLink, passageStateWords } from "./decisionWords";
import type { Snippet } from "./types";
import { NEW_PLACE } from "../settings/newWindow";
import "./aiQuickDecision.css";

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));

type Decision = "approved" | "rejected";

/**
 * Accept or reject one passage AI picked out, as it stands or after "Edit first" (its note and tags; the quote itself
 * never changes). Once decided: the decision in words, "Change decision", "Edit note and topics" with "Save edits",
 * and the review history. `checks` may add what to look at first, above the buttons of a waiting passage.
 */
export function PassageDecision({ code, s, onDone, checks }: { code: string; s: Snippet; onDone: () => void; checks?: ReactNode }) {
  const { message } = AntApp.useApp();
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState<{ explanation: string; tags: string } | null>(null);
  const [changing, setChanging] = useState(false);
  const review = useMutation({
    // No status: only the note and topics are saved, and the decision stays as it is.
    mutationFn: (status: Decision | null) =>
      api(`proceedings/${code}/snippets/${s.id}/review`, {
        method: "POST",
        body: JSON.stringify({
          ...(status ? { status } : {}),
          explanation: editing ? editing.explanation : s.explanation,
          topic_tags: editing ? tagList(editing.tags) : s.topic_tags,
          note,
          expected_revision: s.revision,
        }),
      }),
    onSuccess: () => {
      setEditing(null);
      setChanging(false);
      setNote("");
      onDone();
    },
  });
  const open = s.status === "candidate";
  const busy = (v: Decision | null) => review.isPending && review.variables === v;
  const startEditing = () => setEditing({ explanation: s.explanation ?? "", tags: (s.topic_tags ?? []).join(", ") });
  const changed = !!editing && editsChanged({ explanation: s.explanation, tags: s.topic_tags }, {
    explanation: editing.explanation,
    tags: tagList(editing.tags),
  });
  const first = s.anchors[0];
  const sourceUrl = first ? readerUrl(code, first.label, first.version, first.page_start, { anchor: first.anchor_id }) : null;
  const more = (
    <MoreMenu
      label="More actions for this passage"
      items={[
        {
          key: "source-tab",
          label: `Open source in new ${NEW_PLACE}`,
          icon: <ExportOutlined />,
          disabled: !sourceUrl,
          reason: "This passage has no source",
          onSelect: () => sourceUrl && openInNewTab(sourceUrl),
        },
        { type: "divider" },
        { key: "copy-quote", label: "Copy quote", icon: <CopyOutlined />, onSelect: () => void copyText(message, s.verbatim_text, "Quote") },
        { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => void copyText(message, absoluteUrl(passageLink(code, s.id)), "Link") },
      ]}
    />
  );
  const noteBox = (
    <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} placeholder="Note (optional)" aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
  );
  const history = historyRows(s.reviews);
  return (
    <div className="aqd-detail">
      <ItemHead
        label={<AiMark>AI model</AiMark>}
        meta={`Passage · suggested ${formatDate(s.created_at)}`}
        title={open ? "Keep this passage?" : "A passage AI picked out"}
        status={open ? undefined : (
          <StatusChip tone={s.status === "approved" ? "ok" : s.status === "rejected" ? "bad" : "warn"}>{passageStateWords(s.status)}</StatusChip>
        )}
      />
      <section className="aqd-part">
      <h3 className="aqd-h">The words in the document</h3>
      <blockquote className="aqd-quote">{s.words || s.verbatim_text}</blockquote>
      <PropertyList labelWidth={110}>
        <Prop label="From">
          {s.anchors.map((a, i) => (
            <span key={a.anchor_id}>
              {i > 0 && ", "}
              <RefLink to={readerUrl(code, a.label, a.version, a.page_start, { anchor: a.anchor_id })}>
                {a.label}
                {a.page_start ? `, p. ${a.page_start}` : ""}
              </RefLink>
            </span>
          ))}
        </Prop>
        {editing ? (
          <>
            <Prop label="Note on it">
              <Input.TextArea aria-label="Note on the passage" autoSize={{ minRows: 2, maxRows: 6 }} value={editing.explanation}
                onChange={(e) => setEditing({ ...editing, explanation: e.target.value })} />
            </Prop>
            <Prop label="Topics">
              <Input aria-label="Topics, separated by commas" value={editing.tags}
                onChange={(e) => setEditing({ ...editing, tags: e.target.value })} />
            </Prop>
          </>
        ) : (
          <>
            {s.explanation && <Prop label="AI's note">{s.explanation}</Prop>}
            {(s.topic_tags ?? []).length > 0 && <Prop label="Topics">{s.topic_tags.join(", ")}</Prop>}
          </>
        )}
        {s.claim_local_id && <Prop label="For claim">{s.claim_local_id}</Prop>}
        {s.provider_name && <Prop label="Suggested by">{[s.provider_name, s.model_id].filter(Boolean).join(" · ")}</Prop>}
        {!open && s.reviewed_by && (
          <Prop label="Reviewed by">{[s.reviewed_by, formatDateTime(s.reviewed_at)].filter(Boolean).join(" · ")}</Prop>
        )}
      </PropertyList>
      </section>
      {history.length > 0 && (
        <section className="aqd-part">
          <h3 className="aqd-h">Review history</h3>
          <ul className="aqd-sources">
            {history.map((h) => (
              <li key={h.id}>
                {h.who} · {formatDateTime(h.at)} · {h.change}
                {h.note && <div className="muted">{h.note}</div>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {open && checks}
      {open ? (
        <div className="ai-decide">
          {noteBox}
          <div className="ai-decide-buttons">
            <Button type="primary" icon={<CheckOutlined aria-hidden />} loading={busy("approved")} onClick={() => review.mutate("approved")}>
              {editing ? "Accept as edited" : "Accept"}
            </Button>
            {editing ? (
              <Button type="text" onClick={() => setEditing(null)}>
                Undo edits
              </Button>
            ) : (
              <Button icon={<EditOutlined aria-hidden />} onClick={startEditing}>
                Edit first
              </Button>
            )}
            <Button icon={<CloseOutlined aria-hidden />} loading={busy("rejected")} onClick={() => review.mutate("rejected")}>
              Reject
            </Button>
            {more}
          </div>
          {review.error && <Alert type="error" showIcon title={errorText(review.error)} />}
        </div>
      ) : (
        <div className="ai-decide">
          {(changing || editing) && noteBox}
          <div className="ai-decide-buttons">
            {changing ? (
              <>
                {changeChoices(s.status).map((c) => (
                  <Button key={c.status} type={c.status === "approved" ? "primary" : "default"}
                    loading={busy(c.status)} onClick={() => review.mutate(c.status)}>
                    {c.label}
                  </Button>
                ))}
                <Button type="text" onClick={() => { setChanging(false); setNote(""); }}>
                  Keep decision
                </Button>
              </>
            ) : editing ? (
              <>
                <Button type="primary" disabled={!changed} loading={busy(null)} onClick={() => review.mutate(null)}>
                  Save edits
                </Button>
                <Button type="text" onClick={() => setEditing(null)}>
                  Undo edits
                </Button>
              </>
            ) : (
              <>
                <Button onClick={() => setChanging(true)}>
                  Change decision
                </Button>
                <Button type="text" onClick={startEditing}>
                  Edit note and topics
                </Button>
              </>
            )}
            {more}
          </div>
          {review.error && <Alert type="error" showIcon title={errorText(review.error)} />}
        </div>
      )}
    </div>
  );
}
