import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Spin } from "antd";
import { CloseOutlined, FileAddOutlined } from "@caseorg/ui/icons";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { plural } from "./format";

type Pick = { key: string; reading: number; seqs: number[] };
type Section = {
  name: string;
  source: string;
  total: number;
  messages: { seq: number; sender: string; time: string; body: string }[];
};
type Preview = { preview: string; sections: Section[] };
type Props = { code: string; groups: Pick[]; change: (next: Pick[]) => void };

export function useCombinedSelection(code: string) {
  const [pending, setPending] = useState<{ code: string; groups: Pick[] }>({ code, groups: [] });
  const groups = pending.code === code ? pending.groups : [];
  useEffect(() => {
    if (pending.code !== code) setPending({ code, groups: [] });
  }, [code, pending.code]);
  function change(next: Pick[]) { setPending({ code, groups: next }); }
  function toggle(key: string, reading: number, seqs: number[], checked: boolean) {
    const matching = groups.find(g => g.key === key && g.reading === reading);
    const selected = new Set(matching?.seqs);
    for (const seq of seqs) {
      if (checked) selected.add(seq);
      else selected.delete(seq);
    }
    const next = groups.filter(g => g !== matching);
    if (selected.size) next.push({ key, reading, seqs: [...selected].sort((a, b) => a - b) });
    change(next.sort((a, b) => a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  }
  return { groups, change, toggle };
}

export function CombinedEvidence({ code, groups, change }: Props) {
  const [open, show] = useState(false);
  const [made, setMade] = useState<{ label: string; title: string }>();
  const [title, rename] = useState("");
  const client = useQueryClient();
  const count = groups.reduce((sum, g) => sum + g.seqs.length, 0);
  const path = `proceedings/${code}/chat-exhibits/collection`;
  const preview = useQuery({
    queryKey: [path, groups], enabled: open && !!count, retry: false, gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => api<Preview>(path, { method: "POST", body: JSON.stringify({ groups }), signal }),
  });
  const file = useMutation({
    mutationFn: () => api<{ label: string }>(path, {
      method: "POST", body: JSON.stringify({ groups, title: title.trim(), preview: preview.data?.preview }),
    }),
    onSuccess: ({ label }) => {
      setMade({ label, title: title.trim() });
      show(false);
      change([]);
      client.invalidateQueries({ predicate: query => query.queryKey[0] !== path });
    },
  });
  function remove(index: number, seq?: number) {
    const next = groups.map((g, i) => i !== index ? g : {
      ...g, seqs: g.seqs.filter(n => seq !== undefined && n !== seq),
    }).filter(g => g.seqs.length);
    change(next);
    if (!next.length) show(false);
  }
  const summary = `${plural(count, "message")} from ${plural(groups.length, "chat")}`;
  const stale = new Set(groups.map(g => g.key)).size !== groups.length;
  return <>
    {made && <Alert banner type="success" closable onClose={() => setMade(undefined)} title={<>
      Added to evidence · <RefLink to={evidenceUrl(code, made.label)}>{made.title} ({made.label})</RefLink>
    </>} />}
    {!!count && <div className="bulk-bar chat-rangebar" role="group" aria-label="Selected messages">
      <b>{summary} selected</b>
      <Button type="text" size="small" icon={<FileAddOutlined />} disabled={count > 2000 || stale} onClick={() => {
        rename(`Chat excerpts · ${groups.length} ${groups.length === 1 ? "chat" : "chats"}`);
        file.reset();
        show(true);
      }}>Add to evidence</Button>
      {count > 2000 && <span>Choose up to 2,000 messages per PDF.</span>}
      {stale && <span>A chat changed. Clear the selection and choose its messages again.</span>}
      <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Clear selection" title="Clear selection" onClick={() => change([])} />
    </div>}
    <Modal title="Combine messages into one PDF" width={760} open={open}
      okText="Create evidence" confirmLoading={file.isPending}
      okButtonProps={{ disabled: !title.trim() || !preview.data || preview.isFetching || preview.isError }}
      onOk={() => file.mutate()} onCancel={() => !file.isPending && show(false)}>
      <label>Evidence name
        <Input maxLength={200} value={title} disabled={file.isPending} onChange={e => rename(e.target.value)} />
      </label>
      <p><strong>{summary}</strong> across all result pages and filters. The PDF includes the source names and file hashes,
        original sender names, timestamps and selected text. Attachments stay out.</p>
      {preview.isFetching && <Spin />}
      {preview.error && <Alert type="error" title={preview.error.message} />}
      {file.error && <Alert type="error" title={file.error.message} />}
      <div className="collection-preview">
        {preview.data?.sections.map((section, i) => <section key={groups[i]?.key ?? i}>
          <header>
            <strong>Chat {i + 1} · {section.name}</strong>
            <span>{section.source} · {section.messages.length} of {section.total} messages</span>
            <Button type="link" size="small" disabled={file.isPending} onClick={() => remove(i)}>Remove chat</Button>
          </header>
          {section.messages.map(m => <article key={m.seq}>
            <Button size="small" type="text" disabled={file.isPending} onClick={() => remove(i, m.seq)}
              aria-label={`Remove message ${m.seq} from ${section.name}`}>Remove</Button>
            <strong>{m.sender}</strong> · {m.time} · #{m.seq}
            <div className="chat-text" dir="auto">{m.body}</div>
          </article>)}
        </section>)}
      </div>
      <p>Each chat starts on a new page. Gaps are marked. The filed copy cannot be edited.</p>
    </Modal>
  </>;
}
