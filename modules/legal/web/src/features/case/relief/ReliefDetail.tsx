import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined } from "@caseorg/ui/icons";
import { BoxProp, PickProp, TextProp } from "@caseorg/core-web/features/things/editProps";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Select } from "antd";
import { ApiError, api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { groupsQueryKey } from "@caseorg/ui/parties/api";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { PartySidesSection } from "../parties/PartySides";
import { amountText, RELIEF_KINDS, RELIEF_SIDES, RELIEF_STATUSES, reliefApi, reliefKey, type ReliefBody, type ReliefItem } from "./api";

export function ReliefStatus({ item: r }: { item: Pick<ReliefItem, "status" | "status_label"> }) {
  const tone = r.status === "granted" || r.status === "granted_part" ? "ok" : r.status === "refused" ? "bad" : "neutral";
  return <StatusChip tone={tone}>{r.status_label}</StatusChip>;
}

/** The details panel of one relief item, edited in place: wording, details, claims, who asks and against whom, and its place. */
export function useReliefPanel({ code, item: r, all, onGone }: {
  code: string;
  item: ReliefItem | undefined;
  /** Every item in pleading order, for moving this one up or down. */
  all: ReliefItem[];
  onGone: () => void;
}): SidePanel | null {
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const refresh = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: reliefKey(code) }),
      qc.invalidateQueries({ queryKey: groupsQueryKey(code) }),
    ]);
  const remove = useMutation({
    mutationFn: (id: string) => reliefApi.remove(code, id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Could not delete."),
  });
  if (!r) return null;
  return {
    title: "Relief",
    label: "Relief details",
    menu: [{
      key: "delete", label: "Delete relief…", icon: <DeleteOutlined />, danger: true, disabled: r.answered > 0,
      reason: "Another party has answered this item. Set its status to Abandoned instead.",
      onSelect: () => modal.confirm({
        title: `Delete ${r.local_id}?`, content: "Removes the item from this list. Other items keep their R-numbers.",
        okText: "Delete", okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(r.local_id),
      }),
    }],
    content: <Relief key={r.id} code={code} item={r} all={all} refresh={refresh} />,
  };
}

function Relief({ code, item: r, all, refresh }: { code: string; item: ReliefItem; all: ReliefItem[]; refresh: () => Promise<unknown> }) {
  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const save = useMutation({ mutationFn: (body: ReliefBody) => reliefApi.update(code, r.local_id, body), onSuccess: refresh });
  const move = useMutation({
    mutationFn: (step: -1 | 1) => {
      const ids = all.map((x) => x.local_id);
      const i = ids.indexOf(r.local_id);
      [ids[i], ids[i + step]] = [ids[i + step], ids[i]];
      return reliefApi.reorder(code, ids);
    },
    onSuccess: refresh,
  });
  const pos = all.findIndex((x) => x.local_id === r.local_id);
  const error = save.error ?? move.error;
  return (
    <>
      <ItemHead label={<span className="id">{r.local_id}</span>} title={r.kind_label} status={<ReliefStatus item={r} />}>
        {error && <Alert type="error" showIcon title={error instanceof ApiError ? error.message : "Could not save."} />}
      </ItemHead>
      <PanelSection title="Details">
        <PropertyList>
          <TextProp label="Wording" area required value={r.wording} show={<span className="case-wording">{r.wording}</span>} maxLength={5000}
            empty="Write the relief as it should read" onSave={(wording) => save.mutateAsync({ wording })} />
          <PickProp<string> label="Kind" value={r.kind} shown={r.kind_label} options={RELIEF_KINDS} onSave={(kind) => save.mutate({ kind })} />
          <PickProp<string> label="Status" value={r.status} shown={r.status_label} options={RELIEF_STATUSES} onSave={(status) => save.mutate({ status })} />
          <TextProp label="Amount" value={r.amount ?? ""} show={amountText(r)} empty="Add an amount" placeholder="25000 or 1250.50"
            onSave={(v) => save.mutateAsync({ amount: v || null })} />
          <TextProp label="Currency" value={r.currency} empty="Add, e.g. CAD" maxLength={3} onSave={(v) => save.mutateAsync({ currency: v.toUpperCase() })} />
          <TextProp label="Worked out as" name="How the amount is worked out" area value={r.calculation ?? ""} empty="Say how the amount is worked out"
            maxLength={10000} onSave={(calculation) => save.mutateAsync({ calculation })} />
          <BoxProp<string[]> label="Rests on" name="Rests on claims" initial={r.claims.map((c) => c.local_id)} empty="General relief"
            value={r.claims.length ? r.claims.map((c) => c.local_id).join(", ") : undefined}
            note={r.claims.length ? r.claims.map((c) => (
              <div key={c.local_id}><RefLink to={claimUrl(code, c.local_id)}>{c.local_id} {c.title}</RefLink></div>
            )) : "Such as costs or interest."}
            edit={(ids, set) => (
              <Select mode="multiple" allowClear aria-label="Rests on claims" className="edit-wide" placeholder="General relief" loading={claims.isPending}
                value={ids} onChange={set} optionFilterProp="label"
                options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))} />
            )}
            onSave={(ids) => save.mutateAsync({ claims: ids })} />
          <TextProp label="Notes" area value={r.notes} empty="Add a note" onSave={(notes) => save.mutateAsync({ notes })} />
        </PropertyList>
      </PanelSection>
      <PartySidesSection
        code={code}
        title={`Parties to ${r.local_id}`}
        defs={RELIEF_SIDES}
        sides={r.sides}
        onSave={(relation, body) => reliefApi.setSide(code, r.local_id, relation, body)}
        onSaved={refresh}
      />
      <PanelSection title="Place in the pleading">
        <div className="case-order">
          <span className="muted" title={`Its ID stays ${r.local_id}`}>{pos + 1} of {all.length}</span>
          <Button size="small" icon={<ArrowUpOutlined aria-hidden />} disabled={pos <= 0} loading={move.isPending} onClick={() => move.mutate(-1)}>
            Move up
          </Button>
          <Button size="small" icon={<ArrowDownOutlined aria-hidden />} disabled={pos < 0 || pos >= all.length - 1} loading={move.isPending}
            onClick={() => move.mutate(1)}>
            Move down
          </Button>
        </div>
      </PanelSection>
    </>
  );
}
