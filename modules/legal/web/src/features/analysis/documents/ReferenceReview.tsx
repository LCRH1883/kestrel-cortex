import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Space, Spin } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl, readerUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { FoundHeader } from "./FoundHeader";

type Reference = {
  key: string; name: string; kind: string; task: number | null; more: boolean;
  matches: {
    label: string; version: number; basis: string;
    chat?: { generation: number; message: number; media: number };
  }[];
};
type Review = {
  source: { source: string; version: number; page: number | null; anchor: number; quote: string };
  references: Reference[]; limited: boolean; coverage: { first: string | null; last: string | null };
};

function ReferenceRow({ code, path, row, refresh }: {
  code: string; path: string; row: Reference; refresh: () => Promise<unknown>;
}) {
  const [search, setSearch] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const leads = useQuery({
    queryKey: ["reference-leads", path, row.key], enabled: search, retry: false, gcTime: 0,
    queryFn: ({ signal }) => api<{ leads: { title: string; url: string }[] }>(
      `${path}/leads?${new URLSearchParams({ key: row.key })}`, { signal, cache: "no-store" }),
  });
  const task = useMutation({
    mutationFn: () => api(path, { method: "POST", body: JSON.stringify({ key: row.key, confirmed: true }) }),
    onSuccess: async () => { setConfirm(false); await refresh(); },
  });
  return <li>
    <h3>{row.name} <small>· {row.kind}</small></h3>
    {row.matches.length ? <>
      <p>{row.task ? "A named match is now available. Check it before completing the search task." :
        "Named matches. Check whether they are the material referred to."}</p>
      <ul>{row.matches.map(({ label, version, basis, chat }) => <li
        key={chat ? `${label}:${version}:${chat.message}:${chat.media}` : `${label}:${version}`}>
        <RefLink to={chat
          ? chatUrl(code, label, { v: version, gen: chat.generation, msg: chat.message })
          : readerUrl(code, label, version)}>
          {label} · v{version}{chat ? ` · message ${chat.message}` : ""}
        </RefLink> · {basis}
      </li>)}</ul>
    </> : <p>No named match in the reviewed material.</p>}
    {row.more && <p>Named matches exceeded the review limit. Narrow the cited passage if needed.</p>}
    <Space wrap>
      <Button size="small" loading={leads.isFetching} onClick={() => {
        if (search) void leads.refetch();
        else setSearch(true);
      }}>Check scoped text search</Button>
      {row.task ? <RefLink to={`/c/${encodeURIComponent(code)}/tasks?id=${row.task}`}>Open search task</RefLink>
        : !row.matches.length && !row.more && <Button size="small" onClick={() => { task.reset(); setConfirm(true); }}>
          Create linked search task
        </Button>}
    </Space>
    {leads.error && <Alert type="warning" title={leads.error.message} />}
    {search && !leads.isFetching && !leads.isError && leads.data && <>
      <p>{leads.data.leads.length ? "Text leads only; they do not establish that the material was found." :
        "No text leads returned."}</p>
      <ul>{leads.data.leads.map((lead, index) =>
        <li key={`${lead.url}:${index}`}><RefLink to={lead.url}>{lead.title}</RefLink></li>)}</ul>
    </>}
    <Modal open={confirm} title="Create a task to check this reference?" okText="Create search task"
      confirmLoading={task.isPending} onCancel={() => { if (!task.isPending) setConfirm(false); }}
      onOk={() => task.mutate()}>
      <p>Confirm that you reviewed the visible material for “{row.name}”. The task does not assert the material is missing.</p>
      {task.error && <Alert type="error" title={task.error.message} />}
    </Modal>
  </li>;
}

export function ReferenceReview({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const anchor = params.get("anchor");
  const [input, setInput] = useState(anchor ?? "");
  const match = /(?:^\s*|[?&]anchor=)([1-9]\d*)(?:\s*$|[&#])/.exec(input);
  const path = `proceedings/${encodeURIComponent(code)}/intelligence/references/${anchor}`;
  const query = useQuery({
    queryKey: ["reference-review", path], enabled: !!anchor, retry: false, gcTime: 0,
    queryFn: ({ signal }) => api<Review>(path, { signal, cache: "no-store" }),
  });
  const review = !query.isError && !query.isFetching ? query.data : undefined;
  return <Workspace id="material-references">
    <FoundHeader code={code} tab="references" actions={anchor &&
      <Button loading={query.isFetching} onClick={() => void query.refetch()}>Recheck after import</Button>} />
    <div className="an-body di-references" id="found-content">
      <p className="muted">Check named attachments, reports, photos, or earlier messages from one cited passage. Use a Reader passage link.</p>
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!match || query.isFetching) return;
        if (match[1] === anchor) void query.refetch();
        else setParams({ view: "references", anchor: match[1] });
      }}>
        <Space.Compact block>
          <Input aria-label="Source passage link" placeholder="Reader passage link or anchor ID" value={input} allowClear
            onChange={(event) => setInput(event.target.value)} disabled={query.isFetching} />
          <Button htmlType="submit" disabled={query.isFetching}>Review references</Button>
        </Space.Compact>
      </form>
      {input && !match && <p>Use a passage link with an anchor, not a document-only link.</p>}
      {query.isFetching && <Spin />}
      {query.error && <Alert type="error" title={query.error.message} />}
      {review && <>
        <blockquote className="di-snippet"><RefLink to={readerUrl(code, review.source.source, review.source.version, review.source.page,
          { anchor: review.source.anchor })}>{review.source.source} · v{review.source.version}</RefLink>: {review.source.quote}</blockquote>
        <p>Selection: versions currently visible in this case.
          {review.coverage.first && review.coverage.last && ` Import dates: ${formatDate(review.coverage.first)} to ${formatDate(review.coverage.last)}.`}
          {" "}Only explicitly named references are checked. An unresolved result does not establish absence.</p>
        {review.limited && <Alert type="warning" title="This passage exceeded the reference review limits." />}
        {review.references.length ? <ol className="di-refs">{review.references.map((row) =>
          <ReferenceRow key={row.key} code={code} path={path} row={row} refresh={query.refetch} />)}</ol>
          : <p>No explicitly named reference found in this passage.</p>}
      </>}
    </div>
  </Workspace>;
}
