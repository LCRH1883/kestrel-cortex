import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@caseorg/api-client/http";
import { Dialog, Failure, FormActions } from "./controls";
import { submit, type Investigation } from "./data";
import "./investigationEditor.css";

interface Template {
  name: string;
  question: string;
  scope: string;
  tasks: Record<string, { title: string; next_step: string }>;
}

function ResearchFields({ defaults }: { defaults?: Pick<Investigation, "question" | "scope"> }) {
  return <>
    <label>Research question<textarea name="question" defaultValue={defaults?.question} rows={2} /></label>
    <label>Scope<textarea name="scope" defaultValue={defaults?.scope} rows={3} /></label>
  </>;
}

function TemplateLibrary({ selected, choose }: { selected: string; choose: (id: string) => void }) {
  const cache = useQueryClient();
  const [remove, setRemove] = useState("");
  const [name, setName] = useState("");
  const [tasks, setTasks] = useState("");
  const save = useMutation({
    mutationFn: (request: { remove: boolean; form: HTMLFormElement }) => {
      const values = new FormData(request.form);
      const path = "investigation-templates";
      type Catalogue = { templates: Record<string, Template> };
      return request.remove ? api<Catalogue>(path + "?id=" + selected.slice(7), { method: "DELETE" }) :
        submit<Catalogue>(path, "POST", { name, tasks: tasks.split("\n").map(s => s.trim()).filter(Boolean),
          question: values.get("question"), scope: values.get("scope") });
    },
    onSuccess: (data, action) => {
      cache.setQueryData(["investigations", "templates"], data);
      choose(action.remove ? "" : Object.keys(data.templates).find(k =>
        k.startsWith("custom-") && data.templates[k].name === name.trim()) || "");
      setName(""); setTasks(""); setRemove("");
    },
  });
  return <details className="provenance">
    <summary>Manage reusable checklists</summary>
    <p>Save the current question and scope with your own starting tasks. Leave out private case details.</p>
    <label>Checklist name<input value={name} maxLength={80} onChange={e => setName(e.target.value)} /></label>
    <label>Tasks, one per line (up to 30)<textarea rows={4} value={tasks} onChange={e => setTasks(e.target.value)} /></label>
    <div className="compact-actions">
      <button type="button" className="secondary" disabled={!name.trim() || !tasks.trim() || save.isPending}
        onClick={e => save.mutate({ remove: false, form: e.currentTarget.form! })}>Save as template</button>
      {selected.startsWith("custom-") && <button type="button" className="quiet" disabled={save.isPending}
        onClick={e => { if (remove !== selected) setRemove(selected);
          else save.mutate({ remove: true, form: e.currentTarget.form! }); }}>
          {remove === selected ? "Confirm removal · existing tasks stay" : "Remove selected template"}</button>}
    </div>
    {save.isError && <Failure error={save.error} />}
  </details>;
}

function NewInvestigationFields() {
  const catalogue = useQuery({
    queryKey: ["investigations", "templates"], gcTime: 0, refetchOnWindowFocus: false,
    queryFn: ({ signal }) => api<{ templates: Record<string, Template> }>("investigation-templates", { signal }),
  });
  const [selected, setSelected] = useState("");
  const templates = catalogue.data?.templates ?? {};
  const options = [["", "Blank"], ...Object.entries(templates).map(([key, item]) => [key, item.name])];
  return <>
    <fieldset className="plain-fields template-picker">
      <legend>Template</legend>
      <div className="template-options">
        {options.map(([key, name]) => <label key={key}>
          <input type="radio" name="template" value={key} checked={selected === key}
            onChange={() => setSelected(key)} />{name}
        </label>)}
      </div>
      {catalogue.isPending && <p className="muted" role="status">Loading templates…</p>}
      {catalogue.isError && <Failure error={catalogue.error} retry={() => void catalogue.refetch()} />}
    </fieldset>
    {/* Keep each draft while switching. Only controls in the active fieldset enter FormData. */}
    {options.map(([key]) => {
      const template = templates[key];
      const active = selected === key;
      return <fieldset key={key} className="plain-fields" hidden={!active} disabled={!active}>
        <ResearchFields defaults={template} />
        {template && <fieldset className="plain-fields starter-tasks">
          <legend>Starting tasks</legend>
          {Object.entries(template.tasks).map(([id, task]) => <label key={id} className="check-line">
            <input type="checkbox" name="task_keys" value={id} defaultChecked />
            <span>{task.title}<span className="muted">{task.next_step}</span></span>
          </label>)}
        </fieldset>}
      </fieldset>;
    })}
    <TemplateLibrary selected={selected} choose={setSelected} />
  </>;
}

export function InvestigationEditor({ original, close, onSaved }: {
  original?: Investigation; close: () => void; onSaved: (record: Investigation) => void;
}) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (values: object) => original
      ? submit<Investigation>(`investigations/${original.id}`, "PATCH", values)
      : submit<Investigation>("investigations", "POST", values),
    onSuccess: (record) => {
      client.setQueryData(["investigations", record.id], record);
      void client.invalidateQueries({ queryKey: ["investigations"], exact: true });
      onSaved(record);
    },
  });
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (save.isPending) return;
    const form = new FormData(event.currentTarget);
    const { template, ...fields } = Object.fromEntries(form);
    save.mutate(template ? { ...fields, template, task_keys: form.getAll("task_keys") } : fields);
  }
  return <Dialog title={original ? "Edit investigation" : "New investigation"} close={close} busy={save.isPending}>
    <form className={original ? undefined : "new-investigation"} onSubmit={onSubmit} onChange={() => save.reset()}>
      <fieldset className="plain-fields" disabled={save.isPending}>
        <label>Title<input name="title" maxLength={200} defaultValue={original?.title} required autoFocus /></label>
        {original ? <ResearchFields defaults={original} /> : <NewInvestigationFields />}
        {original && <label>Status<select name="status" defaultValue={original.status}>
          <option value="open">Open</option><option value="closed">Closed</option>
        </select></label>}
      </fieldset>
      {save.isError && <Failure error={save.error} />}
      <FormActions busy={save.isPending} close={close} action={original ? "Save changes" : "Create investigation"} />
    </form>
  </Dialog>;
}
