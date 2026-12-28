import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Input } from "antd";
import { useNavigate } from "react-router-dom";
import { createTask } from "@caseorg/core-web/features/tasks/tasksApi";
import { taskUrl } from "@caseorg/ui/links/urls";

export function useAnalysisRecordActions(code: string) {
  const { modal, message } = AntApp.useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const base = `/c/${encodeURIComponent(code)}/analysis`;

  function task(label: string, sourceUrl: string) {
    let title = `Review ${label}`.slice(0, 300);
    modal.confirm({
      title: "Create analysis task",
      content: <label>Task title <Input defaultValue={title} maxLength={300} onChange={(e) => { title = e.target.value; }} /></label>,
      okText: "Create task",
      onOk: async () => {
        if (!title.trim()) {
          message.warning("Enter a task title.");
          throw new Error("Missing task title");
        }
        try {
          const created = await createTask(code, {
            title: title.trim(), source_kind: "analysis", source_label: label.slice(0, 200), source_url: sourceUrl,
          });
          await qc.invalidateQueries({ queryKey: ["tasks", code] });
          message.success("Analysis task created.");
          navigate(taskUrl(code, created.id));
        } catch (error) {
          message.error((error as Error).message);
          throw error;
        }
      },
    });
  }

  function claimItems(claim: string, element?: number, proposition?: number, steps: { local_id: string }[] = []) {
    const query = new URLSearchParams({ claim });
    if (element) query.set("element", String(element));
    if (proposition) query.set("sel", `prop:${proposition}`);
    return [
      { key: "proof-map", label: "Open in proof map", onSelect: () => navigate(`${base}/proof?${query}`) },
      ...(proposition ? [{ key: "proof-premise", label: "Add to proof map…", onSelect: () =>
        navigate(`${base}/proof?${query}&form=premise`) }] : []),
      ...(steps.length ? [{ key: "counterargument", label: "Create counterargument…",
        children: steps.map((step) => ({ key: step.local_id, label: step.local_id, onSelect: () =>
          navigate(`${base}/proof?${new URLSearchParams({ claim, inference: step.local_id, form: "rebuttal" })}`) })),
      }] : []),
      { key: "issue-brief", label: "Export issue brief…", onSelect: () =>
        navigate(`${base}/exports?${new URLSearchParams({ kind: "matrix", claim })}`) },
    ];
  }

  return { task, claimItems };
}
