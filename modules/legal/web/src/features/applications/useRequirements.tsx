import { CheckOutlined, CheckSquareOutlined, DeleteOutlined, EditOutlined, HistoryOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { applicationsUrl, taskUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyItem, copyLinkItem, tidy, useMenuKit } from "../claims/menuKit";
import { createTaskFromTerm, deleteOrderTerm, listOrderRequirements, updateOrderTerm } from "./api";
import { statusSubmenu } from "./applicationMenus";
import { ChangedBy } from "./ChangedBy";
import { FindInOrder } from "./FindInOrder";
import { MarkDone } from "./MarkDone";
import { RequirementForm } from "./RequirementForm";
import type { RequirementActions } from "./RequirementPanel";
import type { Requirement } from "./requirementTypes";
import { requirementPath, titleOf } from "./requirementWords";
import type { OrderSuggestion } from "./orderSuggestion";
import { OrderSuggestions } from "./OrderSuggestions";
import { useOrderSuggestions } from "./useOrderSuggestions";
import { ORDER_TERM_STATUS_OPTIONS } from "./types";

type Dialog = { kind: "add" | "find" } | { kind: "suggestion"; s: OrderSuggestion } | { kind: "edit" | "done" | "changed"; r: Requirement };

export const requirementUrl = (code: string, r: Pick<Requirement, "id" | "application">) =>
  requirementPath((id) => applicationsUrl(code, id), r);

/** The case's order requirements with their actions, menu and windows, for the Applications page. */
export function useRequirements(code: string, { parties, applicationId }: { parties: ProceedingParty[]; applicationId: number | null }) {
  const query = useQuery({ queryKey: ["order-requirements", code], queryFn: () => listOrderRequirements(code), enabled: !!code });
  const qc = useQueryClient();
  const navigate = useNavigate();
  const kit = useMenuKit();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = async () => {
    await Promise.all(["order-requirements", "applications", "application", "tasks", "court-ahead", "proof", "court-records", "calendar-preview"]
      .map((key) => qc.invalidateQueries({ queryKey: [key, code] })));
  };
  const found = useOrderSuggestions(code, refresh);
  async function run(what: () => Promise<unknown>, failed: string) {
    setBusy(true);
    try {
      await what();
      await refresh();
    } catch (err) {
      kit.message.error(err instanceof Error ? err.message : failed);
    } finally {
      setBusy(false);
    }
  }
  const act: RequirementActions = {
    edit: (r) => setDialog({ kind: "edit", r }),
    markDone: (r) => setDialog({ kind: "done", r }),
    changedBy: (r) => setDialog({ kind: "changed", r }),
    createTask: (r) => void run(() => createTaskFromTerm(code, r.application?.id ?? null, r.id), "Could not create the task."),
  };

  const menuFor = (r: Requirement): ContextMenuItem[] => tidy([
    r.state !== "changed" && { key: "done", label: r.state === "done" ? "Change when it was done…" : "Mark as done…", icon: <CheckOutlined />,
      onSelect: () => act.markDone(r) },
    { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: () => act.edit(r) },
    { key: "changed", label: "Changed by a later order…", icon: <HistoryOutlined />, onSelect: () => act.changedBy(r) },
    // While a later order is recorded, the state follows from it.
    !r.changed_by && statusSubmenu(ORDER_TERM_STATUS_OPTIONS, r.status, (status) =>
      void run(() => updateOrderTerm(code, r.application?.id ?? null, r.id, { status }), "Could not change the status."), "Status"),
    r.task
      ? { key: "task", label: "Open its task", icon: <CheckSquareOutlined />, onSelect: () => navigate(taskUrl(code, r.task!.id)) }
      : { key: "task", label: "Create task", icon: <CheckSquareOutlined />, disabled: busy, reason: busy ? "Saving…" : undefined,
        onSelect: () => act.createTask(r) },
    { type: "divider", key: "d-copy" },
    copyItem(kit, "copy-text", "Copy the order's words", r.text),
    copyLinkItem(kit, requirementUrl(code, r)),
    { type: "divider", key: "d-delete" },
    { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: () => kit.confirm({
      title: "Delete this requirement?",
      content: `“${titleOf(r)}” is removed from the list${r.application ? " and from its application's result" : ""}. The order itself${r.task ? " and the task stay" : " stays"}.`,
      okText: "Delete",
      onOk: () => run(async () => {
        await deleteOrderTerm(code, r.application?.id ?? null, r.id);
        navigate(applicationsUrl(code, r.application?.id), { replace: true });
      }, "Could not delete it."),
    }) },
  ]);

  const data = query.data;
  const close = () => setDialog(null);
  const every = data ? [...data.requirements, ...data.unassigned] : [];
  const windows = data && dialog && (
    dialog.kind === "find" ? data.find_with && <FindInOrder code={code} model={data.find_with} onClose={close} />
      : dialog.kind === "done" ? <MarkDone code={code} requirement={dialog.r} today={data.today} onClose={close} onSaved={refresh} />
      : dialog.kind === "changed" ? <ChangedBy code={code} requirement={dialog.r} all={data.requirements} onClose={close} onSaved={refresh} />
        : <RequirementForm code={code} data={data} parties={parties} requirement={dialog.kind === "edit" ? dialog.r : null}
            suggestion={dialog.kind === "suggestion" ? dialog.s : undefined}
            applicationId={applicationId} onClose={close}
            onSaved={async (id, application) => {
              await Promise.all([refresh(), found.refresh()]);
              navigate(requirementUrl(code, { id, application }));
            }} />
  );
  return { query, data, every, act, busy, menuFor, add: () => setDialog({ kind: "add" }), windows, find: () => setDialog({ kind: "find" }), reading: found.reading,
    suggestions: <OrderSuggestions code={code} rows={found.rows} busy={found.busy} onAccept={found.accept} onDismiss={found.dismiss}
      onEdit={(s) => setDialog({ kind: "suggestion", s })} /> };
}
