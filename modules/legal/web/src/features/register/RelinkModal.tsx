import { useQuery } from "@tanstack/react-query";
import { Alert, Modal, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { relinkOptions } from "./api";
import { LinkTicks } from "./AmendmentLinkChoice";
import type { LinkKind } from "./amendmentRows";
import type { LinksLeftBehind, RelinkChoice, ReviewQueueItem } from "./types";

const NONE: Record<LinkKind, number[]> = { claims: [], facts: [], responses: [] };

const asChoices = (l: LinksLeftBehind) => ({
  claims: l.claims.map((c) => ({ id: c.id, name: `${c.local_id} ${c.title}`, hint: c.title })),
  facts: l.facts.map((f) => ({ id: f.id, name: `${f.local_id} ${f.title}`, hint: f.title })),
  responses: l.responses.map((r) => ({ id: r.id, name: `${r.title}: ${r.stance_label}`, hint: "" })),
});

/** Moves links left on an earlier paragraph to a paragraph of the new version. */
export function RelinkModal({
  code,
  item,
  busy,
  error,
  onClose,
  onRelink,
}: {
  code: string;
  item: ReviewQueueItem | null;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onRelink: (choice: RelinkChoice) => void;
}) {
  const [target, setTarget] = useState<number | null>(null);
  const [picked, setPicked] = useState(NONE);
  const query = useQuery({
    queryKey: ["review-queue-relink", code, item?.id],
    queryFn: () => relinkOptions(code, item!.id),
    enabled: !!item,
    staleTime: 0,
    gcTime: 0,
  });

  useEffect(() => {
    if (!query.data) return;
    const { left, targets } = query.data;
    setPicked({
      claims: left.claims.map((c) => c.id),
      facts: left.facts.map((f) => f.id),
      responses: left.responses.map((r) => r.id),
    });
    const likely = targets.filter((t) => t.likely);
    setTarget(likely.length === 1 ? likely[0].id : null);
  }, [query.data]);

  const data = query.data;
  const nothing = data && !data.left.claims.length && !data.left.facts.length && !data.left.responses.length;
  const some = picked.claims.length + picked.facts.length + picked.responses.length > 0;
  const options = data && [
    { label: "Likely", options: data.targets.filter((t) => t.likely) },
    { label: "Other paragraphs", options: data.targets.filter((t) => !t.likely) },
  ];

  return (
    <Modal
      open={!!item}
      title="Relink to the new version"
      okText="Relink"
      okButtonProps={{ disabled: !target || !some || query.isFetching, loading: busy }}
      onCancel={onClose}
      onOk={() =>
        target &&
        onRelink({
          to_paragraph_id: target,
          claim_ids: picked.claims,
          fact_ids: picked.facts,
          response_ids: picked.responses,
        })
      }
      destroyOnHidden
    >
      <p>{item?.title}</p>
      {error && <Alert type="error" showIcon title={error} />}
      {query.isPending ? (
        <Skeleton active />
      ) : query.isError ? (
        <Alert type="error" showIcon title={query.error.message} />
      ) : nothing ? (
        <Alert type="info" showIcon title="Nothing is left to move for this check. Choose Confirm when you are done with it." />
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <LinkTicks
            choices={asChoices(data!.left)}
            picked={picked}
            onTick={(kind, id, on) =>
              setPicked((p) => ({ ...p, [kind]: on ? [...p[kind], id] : p[kind].filter((x) => x !== id) }))
            }
          />
          <Select
            aria-label="Paragraph of the new version"
            showSearch
            optionFilterProp="label"
            style={{ width: "100%" }}
            placeholder="Paragraph of the new version…"
            value={target ?? undefined}
            onChange={setTarget}
            options={options!
              .filter((g) => g.options.length > 0)
              .map((g) => ({
                label: g.label,
                options: g.options.map((t) => ({ value: t.id, label: `${t.label} — ${t.text.slice(0, 110)}` })),
              }))}
          />
          <span className="muted">The earlier version keeps its own links. Anything you leave unticked stays in this check.</span>
        </div>
      )}
    </Modal>
  );
}
