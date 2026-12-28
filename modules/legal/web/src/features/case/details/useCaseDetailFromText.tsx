import { api, type Proceeding } from "@caseorg/api-client/api";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { refreshCase } from "../refresh";
import { CASE_DETAIL_FIELDS, detailProblem, detailValue, type CaseDetailField } from "./caseDetailFromText";

/**
 * "Use the selected text as the case title / court file number / …": saves text picked in a pleading
 * as one of the case's details, asking first when it would replace a different value.
 */
export function useCaseDetailFromText(code: string) {
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();

  return async function useAs(field: CaseDetailField, selected: string): Promise<void> {
    const spec = CASE_DETAIL_FIELDS.find((f) => f.field === field)!;
    const value = detailValue(field, selected);
    const problem = detailProblem(field, value);
    if (problem) {
      message.info(problem);
      return;
    }
    const path = `proceedings/${encodeURIComponent(code)}`;
    try {
      const now = await api<Proceeding>(path);
      const current = (now[field] ?? "").trim();
      if (current === value) {
        message.info(`${spec.label} is already “${value}”.`);
        return;
      }
      const built = field === "title" && !now.title_is_custom;
      if (current || built) {
        const ok = await new Promise<boolean>((resolve) =>
          modal.confirm({
            title: `Replace the ${spec.label.toLowerCase()}?`,
            content: (
              <div style={{ display: "grid", gap: 6 }}>
                {current && <span>Now: {current}</span>}
                <span>New: {value}</span>
                {built && <span>The title is built from the parties now. After this it stays as typed until you switch that back in the case details.</span>}
              </div>
            ),
            okText: "Replace",
            onOk: () => resolve(true),
            onCancel: () => resolve(false),
          }),
        );
        if (!ok) return;
      }
      await api<Proceeding>(path, { method: "PATCH", body: JSON.stringify({ [field]: value }) });
      await refreshCase(qc, code, "parties", "pleadings");
      message.success(`${spec.label} saved.`);
    } catch (e) {
      message.error((e as Error).message);
    }
  };
}

/** The reader's "Use as…" menu for a selection in a pleading. */
export function useAsMenu(useAs: (field: CaseDetailField, text: string) => Promise<void>) {
  return {
    label: "Use as…",
    items: CASE_DETAIL_FIELDS.map((f) => ({ key: f.field, label: f.label, onSelect: (text: string) => useAs(f.field, text) })),
  };
}
