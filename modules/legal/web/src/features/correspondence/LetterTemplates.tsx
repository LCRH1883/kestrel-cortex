import { DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Modal, Popconfirm, Skeleton } from "antd";
import { useState } from "react";
import { EmptyState, ListRow } from "@caseorg/ui/shell/parts";
import { deleteLetterTemplate, listLetterTemplates, templateDownloadUrl, type LetterTemplate, type RecipientDirectory } from "./api";
import { LetterTemplateForm } from "./LetterTemplateForm";
import { templateParts, templateWhere } from "./templateWords";

/** Letter templates: the list, how the chosen one reads, and starting a letter from it. */
export function LetterTemplates({ code, open, onClose, directory, onUseTemplate }: {
  code: string;
  open: boolean;
  onClose: () => void;
  directory?: RecipientDirectory;
  onUseTemplate: (tpl: LetterTemplate) => void;
}) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [find, setFind] = useState("");
  const [chosen, setChosen] = useState<number>();
  const [editing, setEditing] = useState<LetterTemplate | "new">();
  const query = useQuery({ queryKey: ["letter-templates", code], queryFn: () => listLetterTemplates(code), enabled: !!code && open });
  const all = query.data ?? [];
  const term = find.trim().toLowerCase();
  const shown = all.filter((t) => [t.name, t.notes, templateWhere(t)].some((x) => x.toLowerCase().includes(term)));
  const tpl = shown.find((t) => t.id === chosen) ?? shown[0];
  const remove = useMutation({
    mutationFn: (id: number) => deleteLetterTemplate(code, id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["letter-templates", code] });
      message.success("Template deleted");
    },
    onError: (err: Error) => message.error(err.message),
  });

  return (
    <Modal open={open} onCancel={onClose} width={760} destroyOnHidden
      title={
        <div className="letter-line">
          Letter templates <span className="letter-note num">{query.isSuccess && all.length}</span>
          <Button icon={<PlusOutlined />} onClick={() => setEditing("new")}>New template</Button>
        </div>
      }
      footer={
        <div className="templates-foot">
          {tpl && !tpl.is_system && <Button type="text" icon={<EditOutlined />} onClick={() => setEditing(tpl)}>Edit</Button>}
          {tpl && <Button type="text" icon={<DownloadOutlined />} href={templateDownloadUrl(code, tpl.id)} download>Download as Word</Button>}
          {tpl && !tpl.is_system && (
            <Popconfirm title="Delete this template?" okText="Delete" onConfirm={() => remove.mutate(tpl.id)}>
              <Button type="text" danger icon={<DeleteOutlined />} aria-label="Delete template" loading={remove.isPending} />
            </Popconfirm>
          )}
          <span className="letter-fill" />
          <Button onClick={onClose}>Close</Button>
          <Button type="primary" disabled={!tpl} onClick={() => tpl && onUseTemplate(tpl)}>New letter from this</Button>
        </div>
      }>
      {query.isError ? <Alert type="error" showIcon title={query.error.message} />
        : query.isPending ? <Skeleton active />
        : !all.length ? <EmptyState title="No letter templates yet">Write a letter once and start from it again.</EmptyState>
        : (
          <div className="templates">
            <div className="templates-list">
              <Input allowClear prefix={<SearchOutlined />} aria-label="Find a template" placeholder="Find a template" value={find}
                onChange={(e) => setFind(e.target.value)} />
              {shown.map((t) => (
                <ListRow key={t.id} selected={t === tpl} title={t.name} secondary={templateWhere(t)} onClick={() => setChosen(t.id)} />
              ))}
              {!shown.length && <p className="letter-note" role="status">No matching template.</p>}
            </div>
            {tpl && (
              <div className="templates-body">
                <h2>{tpl.name}</h2>
                <p className="letter-note">
                  {[tpl.audience_label, tpl.target_group?.name ?? tpl.target_party?.name, tpl.default_delivery_method_label,
                    tpl.default_classification !== "none" && tpl.default_classification_label].filter(Boolean).join(" · ")}
                </p>
                {tpl.notes && <p className="letter-note">{tpl.notes}</p>}
                <p className="templates-subject"><span className="letter-note">Subject</span> <Filled text={tpl.subject_template} /></p>
                <div className="templates-text"><Filled text={tpl.body_template} /></div>
                <p className="letter-note">Blue words are filled in for you when the letter is made.</p>
              </div>
            )}
          </div>
        )}
      <LetterTemplateForm code={code} template={editing} directory={directory} onClose={() => setEditing(undefined)}
        onSaved={(saved) => setChosen(saved.id)} />
    </Modal>
  );
}

/** The template's words, with each part the app fills in shown as a tag. */
function Filled({ text }: { text: string }) {
  return <>{templateParts(text).map((p, i) => (p.fills ? <span key={i} className="chip chip--person">{p.text}</span> : p.text))}</>;
}
