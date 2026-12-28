import { CloseOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { RELEVANCE, type ItemReview, type TagRow } from "../../inbox/types";
import { ImportanceRow } from "../EvidenceForCourt";
import type { ReviewActions } from "./reviewActions";
import { TagDot } from "./TagDot";

/** Relevance with its private reason, importance and tags. */
export function RelevanceSection({ review: d, actions, importance }: {
  review: ItemReview; actions: ReviewActions;
  /** Offer the item's importance in this case. */
  importance?: boolean;
}) {
  const { label, proceeding, where, post, onError, refresh, message } = actions;
  const tags = useQuery({ queryKey: ["tags"], queryFn: () => api<TagRow[]>("tags") });
  const current = d.relevance.find((r) => r.current && (r.proceeding ?? "") === (proceeding ?? ""));
  const [editing, setEditing] = useState(false);
  const [relevance, setRelevance] = useState("unreviewed");
  const [rationale, setRationale] = useState("");
  useEffect(() => {
    if (current) setRelevance(current.relevance);
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => post("review-decisions", { ...where, label, proceeding: proceeding ?? null, relevance, rationale }),
    onSuccess: () => {
      message.success("Relevance recorded");
      setRationale("");
      setEditing(false);
      refresh();
    },
    onError,
  });
  const addTag = useMutation({
    mutationFn: (value: string) => {
      const existing = tags.data?.find((t) => String(t.id) === value || t.name === value);
      return post(`items/${label}/tags`, { ...where, ...(existing ? { tag: existing.id } : { name: value }) });
    },
    onSuccess: refresh,
    onError,
  });
  const removeTag = useMutation({
    mutationFn: (id: number) => api(`items/${label}/tags/${id}`, { method: "DELETE" }).catch(() => null),
    onSuccess: refresh,
  });
  const recorded = current && current.relevance !== "unreviewed";
  return (
    <PanelSection title={importance ? "Relevance and importance" : "Relevance and tags"}>
      <PropertyList>
        {editing ? (
          <>
            <Prop label="Relevance">
              <Select autoFocus size="small" className="review-wide" aria-label="Relevance" value={relevance} onChange={setRelevance}
                options={RELEVANCE} />
            </Prop>
            <Prop label="Why">
              <div className="form-rows">
                <Input.TextArea aria-label="Why (private note, optional)" autoSize={{ minRows: 1, maxRows: 4 }}
                  placeholder="Private note, optional" value={rationale} onChange={(e) => setRationale(e.target.value)} />
                <div className="row-end">
                  <Button size="small" type="primary" loading={save.isPending} onClick={() => save.mutate()}>
                    Record relevance{proceeding ? ` for ${proceeding}` : ""}
                  </Button>
                  <Button size="small" onClick={() => setEditing(false)}>Cancel</Button>
                </div>
              </div>
            </Prop>
          </>
        ) : (
          <>
            <Prop label="Relevance">
              <button type="button" className="edit-prop" title="Change relevance" onClick={() => setEditing(true)}>
                <span className="sr-only">Relevance: </span>
                <StatusChip tone={recorded ? "ok" : "neutral"}>{recorded ? current.relevance_label : "Not reviewed"}</StatusChip>
              </button>
            </Prop>
            <Prop label="Why">
              <button type="button" className={`edit-prop${current?.rationale ? "" : " is-empty"}`} title="Change the private note"
                onClick={() => setEditing(true)}>
                <span className="sr-only">Why: </span>{current?.rationale || "Add a private note"}
              </button>
            </Prop>
          </>
        )}
        {importance && proceeding && <ImportanceRow code={proceeding} label={label} />}
        <Prop label="Tags">
          <div className="review-tags">
            {d.tags.map((t) => (
              <span key={t.id} className="ev-tag-chip">
                <TagDot color={t.color} />{t.name}{t.proceeding && <span className="muted"> ({t.proceeding})</span>}
                <Button type="text" size="small" icon={<CloseOutlined />} aria-label={`Remove tag ${t.name}`}
                  onClick={() => removeTag.mutate(t.id)} />
              </span>
            ))}
            <Select aria-label="Add tag" mode="tags" size="small" className="review-wide" value={[]} placeholder="Add a tag…"
              options={(tags.data ?? []).map((t) => ({ value: String(t.id), label: t.name }))}
              onSelect={(v: string) => addTag.mutate(v)} />
          </div>
        </Prop>
      </PropertyList>
    </PanelSection>
  );
}
