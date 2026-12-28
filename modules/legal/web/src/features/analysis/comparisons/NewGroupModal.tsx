import { SearchOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal } from "antd";
import { useId, useState, type FormEvent } from "react";
import { api } from "@caseorg/api-client/api";
import { saidOn, SourceLink, speaker, type Account } from "./accounts";

const MOST = 20;

/** Name a group and pick the 2 to 20 recorded accounts to compare in it. */
export function NewGroupModal({ code, base, onClose, onCreated }: {
  code: string;
  base: string;
  onClose: () => void;
  onCreated: (id: number) => void;
}) {
  const formId = useId();
  const [term, setTerm] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Account[]>([]);
  const qc = useQueryClient();
  const choices = useQuery({
    queryKey: [base, "choices", search],
    queryFn: () => api<{ rows: Account[]; limited: boolean }>(`${base}/choices?${new URLSearchParams({ q: search })}`),
  });
  const save = useMutation({
    mutationFn: (data: object) => api<{ id: number }>(base, { method: "POST", body: JSON.stringify(data) }),
    onSuccess: ({ id }) => {
      void qc.invalidateQueries({ queryKey: [base] });
      onCreated(id);
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save.mutate({ title: data.get("title"), explanation: data.get("explanation"), accounts: selected.map((a) => a.id) });
  }
  // Chosen accounts stay listed while another search is shown.
  const options = [...new Map([...selected, ...(choices.data?.rows ?? [])].map((row) => [row.id, row])).values()];
  return (
    <Modal open title="New comparison group" width={720} onCancel={onClose}
      footer={
        <div className="cmp-foot">
          <span><strong>{selected.length} selected</strong> · choose 2 to {MOST}</span>
          <Button onClick={onClose}>Cancel</Button>
          <Button form={formId} htmlType="submit" type="primary" disabled={selected.length < 2} loading={save.isPending}>
            Save comparison group
          </Button>
        </div>
      }
    >
      <form id={formId} onSubmit={submit} className="cmp-form">
        <label>Group title<Input name="title" required maxLength={200} autoFocus /></label>
        <label>Explanation (optional)<Input.TextArea name="explanation" maxLength={5000} rows={3} /></label>
        <label>Find sourced chronology accounts
          <Input allowClear prefix={<SearchOutlined aria-hidden />} value={term}
            onChange={(e) => {
              setTerm(e.target.value);
              if (!e.target.value) setSearch("");
            }}
            onPressEnter={(e) => {
              e.preventDefault();
              setSearch(term.trim());
            }}
            onBlur={() => setSearch(term.trim())} />
        </label>
        <p className="an-note">
          Press Enter to search by event, speaker or evidence label. Only accounts with a quoted passage are listed
          {choices.data?.limited ? "; showing the first 50." : "."}
        </p>
        {choices.isError && <Alert type="error" showIcon title={choices.error.message} />}
        {!options.length && !choices.isPending && !choices.isError && <p className="an-none">No matching accounts with a quoted source passage.</p>}
        {options.length > 0 && (
          <ul className="cmp-choices">
            {options.map((row) => {
              const checked = selected.some((a) => a.id === row.id);
              return (
                <li key={row.id} className={checked ? "is-on" : undefined}>
                  <Checkbox checked={checked} disabled={!checked && selected.length >= MOST}
                    onChange={({ target }) => setSelected((was) => (target.checked ? [...was, row] : was.filter((a) => a.id !== row.id)))}>
                    {row.event}
                  </Checkbox>
                  <div className="cmp-choice-meta">
                    {[speaker(row), row.attribution, saidOn(row)].filter(Boolean).join(" · ")}
                    {row.source && <> · <SourceLink code={code} source={row.source} /></>}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {save.isError && <Alert type="error" showIcon title={save.error.message} />}
      </form>
    </Modal>
  );
}
