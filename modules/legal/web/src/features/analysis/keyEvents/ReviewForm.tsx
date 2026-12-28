import { DeleteOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Popconfirm, Select } from "antd";
import { useState } from "react";
import { api, ApiError, type ClaimRow } from "@caseorg/api-client/api";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { matrixQuery } from "../api";
import type { KeyEventReviewPayload, Priority } from "../insights/types";
import { NEEDS_RATIONALE, PRIORITIES, PRIORITY_TEXT, reviewApi } from "./api";
import { PriorityMark } from "./ui";

/** The user's own priority for one event, stored apart from every indicator. */
export function ReviewForm({
  code,
  eventId,
  review,
  directClaims,
}: {
  code: string;
  eventId: number;
  review: KeyEventReviewPayload | null;
  directClaims: string[];
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [priority, setPriority] = useState<Priority | undefined>(review?.priority);
  const [explanation, setExplanation] = useState(review?.explanation ?? "");
  const [claim, setClaim] = useState<string | undefined>(review?.claim ?? directClaims[0]);
  const [elementIds, setElementIds] = useState<number[]>(review?.elements.map((e) => e.id) ?? []);
  const [tried, setTried] = useState(false);

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const matrix = useQuery({ ...matrixQuery(code, claim), enabled: !!claim });
  const elements = matrix.data?.claims.find((c) => c.local_id === claim)?.elements ?? [];
  // Keep elements already on the review selectable even when the matrix has not loaded.
  const elementOptions = [
    ...elements.map((e) => ({ value: e.id, label: e.label })),
    ...(review?.elements ?? [])
      .filter((e) => !elements.some((x) => x.id === e.id))
      .map((e) => ({ value: e.id, label: `${e.claim} ${e.label}` })),
  ];

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["key-events", code] });
    qc.invalidateQueries({ queryKey: ["key-event", code] });
    qc.invalidateQueries({ queryKey: ["analysis-overview", code] });
  };
  const save = useMutation({
    mutationFn: () => {
      const body = { priority, explanation: explanation.trim(), claim: claim ?? null, element_ids: elementIds };
      return review
        ? reviewApi.update(code, review.id, { ...body, revision: review.revision })
        : reviewApi.create(code, { ...body, event_id: eventId });
    },
    onSuccess: () => {
      message.success("Priority saved. No indicator changed.");
      refresh();
    },
    onError: (e: Error) => {
      if (e instanceof ApiError && e.status === 409) {
        message.error(
          review
            ? "This priority changed elsewhere. The latest version is now shown; make your change again."
            : "This event already has a priority. The existing one is now shown.",
        );
        refresh();
      } else message.error(e.message);
    },
  });
  const remove = useMutation({
    mutationFn: () => reviewApi.remove(code, review!.id),
    onSuccess: () => {
      message.success("Priority cleared.");
      refresh();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const needsRationale = !!priority && NEEDS_RATIONALE.has(priority);
  const missingRationale = needsRationale && !explanation.trim();
  const submit = () => {
    setTried(true);
    if (!priority || missingRationale) return;
    save.mutate();
  };
  const claimOptions = (claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }));

  return (
    <form
      className="ke-form"
      aria-label="Your priority for this event"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="an-note">
        Your own judgement. It changes no indicator, event, date or evidence.
      </p>
      <label htmlFor="ke-priority">Priority</label>
      <Select
        id="ke-priority"
        placeholder="Choose a priority"
        value={priority}
        onChange={(v: Priority) => setPriority(v)}
        options={PRIORITIES.map((p) => ({ value: p, label: PRIORITY_TEXT[p].label }))}
        optionRender={(o) => <PriorityMark priority={o.value as Priority} />}
      />
      {tried && !priority && <span className="ke-form-err">Choose a priority.</span>}
      <label htmlFor="ke-explanation" className={needsRationale ? "ke-req" : undefined}>
        {needsRationale ? "Rationale (required for deferred or not material)" : "Explanation"}
      </label>
      <Input.TextArea
        id="ke-explanation"
        autoSize={{ minRows: 2, maxRows: 6 }}
        value={explanation}
        aria-invalid={tried && missingRationale}
        aria-required={needsRationale}
        placeholder={needsRationale ? "Why this event is deferred or not material" : "Why it matters to you (optional)"}
        onChange={(e) => setExplanation(e.target.value)}
      />
      {tried && missingRationale && <span className="ke-form-err">Write a rationale before saving.</span>}
      <label htmlFor="ke-claim">Claim</label>
      <Select
        id="ke-claim"
        allowClear
        showSearch
        optionFilterProp="label"
        placeholder="None"
        value={claim}
        onChange={(v: string | undefined) => {
          setClaim(v);
          setElementIds([]);
        }}
        options={claimOptions}
      />
      <label htmlFor="ke-elements">Elements</label>
      <Select
        id="ke-elements"
        mode="multiple"
        disabled={!claim}
        loading={matrix.isFetching}
        placeholder={claim ? "Choose elements of this claim" : "Choose a claim first"}
        optionFilterProp="label"
        value={elementIds}
        onChange={(v: number[]) => setElementIds(v)}
        options={elementOptions}
      />
      <div className="an-actions">
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          {review ? "Save priority" : "Set priority"}
        </Button>
        {review && (
          <Popconfirm
            title="Clear your priority for this event?"
            description="Indicators are not changed."
            okText="Clear"
            onConfirm={() => remove.mutate()}
          >
            <Button type="text" icon={<DeleteOutlined />} loading={remove.isPending}>
              Clear priority
            </Button>
          </Popconfirm>
        )}
      </div>
      {review && (
        <p className="an-note">
          Set by {review.reviewed_by || "you"}
          {review.updated_at ? ` · ${formatDateTime(review.updated_at)}` : ""}
        </p>
      )}
    </form>
  );
}
