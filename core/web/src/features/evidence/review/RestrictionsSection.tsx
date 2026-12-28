import { PlusOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Popconfirm, Select } from "antd";
import { useState } from "react";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { resetChatAccess } from "../../chats/cache";
import { RESTRICTION_CATEGORIES, type ItemReview } from "../../inbox/types";
import { when, type ReviewActions } from "./reviewActions";

export function RestrictionsSection({ review: d, actions }: { review: ItemReview; actions: ReviewActions }) {
  const { label, proceeding, where, post, onError, said, refresh, queryClient } = actions;
  const [adding, setAdding] = useState(false);
  const [category, setCategory] = useState<string>();
  const [audience, setAudience] = useState<"all" | "shared">("all");
  const [basis, setBasis] = useState("");
  const [otherText, setOtherText] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [here, setHere] = useState(false);
  const add = useMutation({
    mutationFn: () => post("restrictions", {
      ...where, label, category, audience, basis, other_text: otherText, effective_to: effectiveTo || null,
      proceedings: here && proceeding ? [proceeding] : [],
    }),
    onSuccess: (saved) => {
      void resetChatAccess(queryClient, here && proceeding ? proceeding : undefined);
      said("Restriction added.", saved);
      setAdding(false);
      setCategory(undefined);
      setBasis("");
      setOtherText("");
      setEffectiveTo("");
      refresh();
    },
    onError,
  });
  const lift = useMutation({
    mutationFn: (id: number) => post(`restrictions/${id}/lift`, { reason: "Lifted from review panel" }),
    onSuccess: (saved) => {
      void resetChatAccess(queryClient);
      said("Restriction lifted.", saved);
      refresh();
    },
    onError,
  });
  return (
    <PanelSection title="Restrictions" count={d.restrictions.filter((r) => r.active).length} extra={
      <Button size="small" type="link" icon={<PlusOutlined />} aria-label="Add a restriction" aria-expanded={adding}
        onClick={() => setAdding(!adding)}>Add</Button>
    }>
      {!d.restrictions.length && !adding && <span className="muted">No restrictions.</span>}
      {d.restrictions.map((r) => (
        <div key={r.id} className="review-restriction">
          <StatusChip tone={!r.active ? "neutral" : r.category === "sealed" ? "bad" : "warn"}>{r.category_label}</StatusChip>
          <span className="review-restriction-words">
            {[
              r.active && (r.audience === "shared" ? "Only blocks sharing and cloud AI" : "Blocks AI and all exports"),
              r.proceedings.length > 0 && `In ${r.proceedings.join(", ")}`,
              r.acquisition && "One copy only",
              r.effective_to && `Until ${formatDate(r.effective_to)}`,
              !r.active && `Lifted ${r.lifted_at ? when(r.lifted_at) : ""}`,
              r.basis,
            ].filter(Boolean).join(" · ")}
          </span>
          {r.active && (
            <Popconfirm title="Lift this restriction?" okText="Lift" onConfirm={() => lift.mutate(r.id)}
              description="It is lifted on the server and every paired computer. To restrict again, add a new one.">
              <Button type="link" size="small" loading={lift.isPending && lift.variables === r.id}>Lift</Button>
            </Popconfirm>
          )}
        </div>
      ))}
      {adding && (
        <div className="form-rows review-form">
          <Select size="small" className="review-wide" aria-label="Restriction category" placeholder="Category" value={category}
            onChange={setCategory} options={RESTRICTION_CATEGORIES} />
          <Select size="small" className="review-wide" aria-label="Restriction applies to" value={audience} onChange={setAudience}
            options={[
              { value: "all", label: "Blocks AI and all exports" },
              { value: "shared", label: "Blocks only sharing and cloud AI" },
            ]} />
          {category === "other" && (
            <Input size="small" aria-label="Describe the restriction" placeholder="Describe the restriction" value={otherText}
              onChange={(e) => setOtherText(e.target.value)} />
          )}
          <Input.TextArea aria-label="Basis" autoSize={{ minRows: 1, maxRows: 4 }} value={basis}
            placeholder="Basis: order, undertaking or reason (private)" onChange={(e) => setBasis(e.target.value)} />
          <div className="review-until">
            <span>Until</span>
            <Input size="small" type="date" aria-label="Restriction ends" value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)} />
            {proceeding && <Checkbox checked={here} onChange={(e) => setHere(e.target.checked)}>Only in {proceeding}</Checkbox>}
          </div>
          {category === "sealed" && (
            <Alert type="warning" showIcon
              title="Sealed items disappear from case work. They stay visible only here, in your private review." />
          )}
          <div className="row-end">
            <Button size="small" type="primary" disabled={!category} loading={add.isPending} onClick={() => add.mutate()}>Add restriction</Button>
            <Button size="small" onClick={() => setAdding(false)}>Cancel</Button>
          </div>
        </div>
      )}
    </PanelSection>
  );
}
