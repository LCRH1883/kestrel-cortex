import { DeleteOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../../claims/menuKit";
import { TextAction } from "../../../claims/ui";
import { WriteError } from "../forms/common";
import { ReviewControl } from "../forms/StepForms";
import { CHALLENGE_KINDS, challengeKey, challengeKindLabel, proofApi } from "../mutations";
import type { ProofNode } from "../types";
import type { Ctx } from "./context";
import { RecordHead, SourceList } from "./parts";

/** A challenge: what it says, what it disputes, and its review. */
export function ChallengeView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const { code } = ctx;
  const kit = useMenuKit();
  const [gone, setGone] = useState(false);
  const q = useQuery({
    queryKey: challengeKey(code, node.record.id),
    queryFn: () => proofApi.challenge(code, node.record.id),
    retry: false,
    enabled: !gone,
  });
  const c = q.data;
  const review = useMutation({
    mutationFn: (s: string) => proofApi.updateChallenge(code, c!.id, { revision: c!.revision, review_status: s }),
    onSuccess: () => ctx.afterWrite(),
  });
  const remove = useMutation({
    mutationFn: () => proofApi.deleteChallenge(code, c!.id),
    onSuccess: () => {
      setGone(true);
      ctx.onSelect(null);
      ctx.afterWrite(challengeKey(code, c!.id));
    },
  });
  const removeSource = useMutation({ mutationFn: (id: number) => proofApi.deleteSource(code, id), onSuccess: () => ctx.afterWrite() });
  if (!c)
    return (
      <>
        <RecordHead node={node} />
        <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : "Loading the challenge…"}</div>
      </>
    );
  const targetLocal = typeof c.target === "string" ? c.target : c.target.local_id;
  const targetNode = [...ctx.nodes.values()].find((n) => n.kind === "inference" && n.record.local_id === targetLocal);
  const premiseLabel = typeof c.target_premise === "object" && c.target_premise ? c.target_premise.label : undefined;
  const kind = CHALLENGE_KINDS.find((k) => k.value === c.kind);
  return (
    <>
      <ItemHead
        label={node.href ? <Link className="ref-link" to={node.href}>Open the record</Link> : undefined}
        meta={`Challenge · ${c.proponent ? `put forward by ${c.proponent.name}` : "working note (no party)"}`}
        title={c.reasoning}
        actions={
          <MoreMenu label="More actions for this challenge" items={[{
            key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true,
            onSelect: () => kit.confirm({
              title: "Delete this challenge?", content: "The step it challenges and every source stay as they are.",
              okText: "Delete", onOk: () => remove.mutate(),
            }),
          }]} />
        }
      >
        <PropertyList labelWidth={104}>
          <Prop label="Kind"><span title={kind?.help}>{c.kind_label || challengeKindLabel(c.kind)}</span></Prop>
          <Prop label="Challenges">
            {targetNode ? (
              <button type="button" className="ref-link pfi-ref" onClick={() => ctx.onSelect(targetNode.id)}>{targetLocal}</button>
            ) : (
              targetLocal
            )}
          </Prop>
          {c.target_premise && <Prop label="Premise">{premiseLabel ?? `Premise ${typeof c.target_premise === "object" ? c.target_premise.id : c.target_premise}`}</Prop>}
          <Prop label="Raised by">{c.by ? (c.by.label ?? `${c.by.kind} ${c.by.id}`) : null}</Prop>
        </PropertyList>
        {kind && <p className="an-note">{kind.help}</p>}
        <WriteError error={remove.error} />
      </ItemHead>
      <PanelSection title="Review">
        <div className="an-pad">
          <ReviewControl status={c.review_status} what="challenge" pending={review.isPending} error={review.error}
            onReload={() => {
              review.reset();
              q.refetch();
            }}
            onSet={(s) => review.mutate(s)} />
        </div>
      </PanelSection>
      <PanelSection title="Cited sources" count={c.sources?.length || undefined}
        extra={<TextAction className="cl-link" onClick={() => ctx.setMode({ kind: "cite", owner: { challenge: c.id } })}>Cite source</TextAction>}>
        <SourceList ctx={ctx} sources={c.sources ?? []} onRemove={(id) => removeSource.mutate(id)} />
        <div className="an-pad"><WriteError error={removeSource.error} /></div>
      </PanelSection>
    </>
  );
}
