import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Checkbox, Radio, Skeleton } from "antd";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { ApiError } from "@caseorg/api-client/api";
import { listTemplates, templatesKey, updateTemplate, type ClaimTemplate, type TemplateNode } from "./templatesApi";

function Tree({ nodes, prefix = "" }: { nodes: TemplateNode[]; prefix?: string }) {
  return (
    <ol className="ct-tree">
      {nodes.map((n, i) => {
        const number = `${prefix}${i + 1}`;
        return (
          <li key={number}>
            <span className="ct-num">{number}</span> {n.text}
            {n.children.length > 0 && <Tree nodes={n.children} prefix={`${number}.`} />}
          </li>
        );
      })}
    </ol>
  );
}

/** Add claim › From a template: the library (built-in checklists and the user's own) and a preview of what is added. */
export function TemplatePicker({ value, onChange }: { value?: number; onChange: (id: number) => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const templates = useQuery({ queryKey: templatesKey, queryFn: listTemplates });
  const chosen = templates.data?.find((t) => t.id === value);
  const toggle = useMutation({
    mutationFn: (t: ClaimTemplate) => updateTemplate(t.id, { add_to_new_cases: !t.add_to_new_cases }),
    onSuccess: () => qc.invalidateQueries({ queryKey: templatesKey }),
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't change the template."),
  });

  if (templates.isPending) return <Skeleton active />;
  if (templates.isError) return <p className="ct-hint">The templates could not be loaded.</p>;
  return (
    <div className="ct-pick">
      <table className="ct-table" aria-label="Claim templates">
        <thead>
          <tr>
            <th>Template <span className="ct-count">{templates.data.length}</span></th>
            <th>Where</th>
            <th className="num">To prove</th>
          </tr>
        </thead>
        <tbody>
          {templates.data.map((t) => (
            <tr
              key={t.id}
              className={t.id === value ? "ct-row ct-row--on" : "ct-row"}
              aria-selected={t.id === value}
              tabIndex={0}
              onClick={() => onChange(t.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onChange(t.id))}
            >
              <td>
                <Radio checked={t.id === value} tabIndex={-1}>{t.name}</Radio>
                {!t.built_in && <span className="chip chip--tag">Mine</span>}
              </td>
              <td>{t.jurisdiction || "—"}</td>
              <td className="num">{t.element_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="ct-preview" aria-live="polite">
        {chosen ? (
          <>
            <div className="cl-meta">What will be added</div>
            <h3>{chosen.name}</h3>
            <Tree nodes={chosen.elements} />
            <p className="ct-hint">
              {chosen.source_note}
              {chosen.reviewed_on ? ` Reviewed ${formatDate(chosen.reviewed_on)}.` : ""} Elements arrive marked “to review” and can
              be edited.
            </p>
            <Checkbox checked={chosen.add_to_new_cases} disabled={toggle.isPending} onChange={() => toggle.mutate(chosen)}>
              Also add to every new case
            </Checkbox>
          </>
        ) : (
          <p className="ct-hint">Choose a template to see its elements.</p>
        )}
      </div>
    </div>
  );
}
