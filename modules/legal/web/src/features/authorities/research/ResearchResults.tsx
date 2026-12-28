import { InfoCircleOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Select } from "antd";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { EmptyState, ListRow } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useMenuKit } from "../../claims/menuKit";
import { hitItems } from "./researchMenus";
import { canliiSearchUrl } from "../canlii";
import "./research.css";
import { getCoverage, researchError, type SearchParams, type SearchType, type SortOrder } from "./types";
import { type Update, ONCE, PRIVACY, GAP, useSearch, Snippet, SavedLink, focusNav } from "./researchParts";

export function SearchForm({ initial, update }: { initial: SearchParams; update: Update }) {
  const [q, setQ] = useState(initial.q);
  const [st, setSt] = useState<SearchType>(initial.search_type);
  const [ds, setDs] = useState<string[]>(initial.datasets);
  const [from, setFrom] = useState(initial.start_date);
  const [to, setTo] = useState(initial.end_date);
  const [sort, setSort] = useState<SortOrder>(initial.sort);
  const coverage = useQuery({ queryKey: ["research-coverage"], queryFn: getCoverage, ...ONCE });

  function submit(e: FormEvent) {
    e.preventDefault();
    const t = q.trim();
    if (!t) return;
    update({
      rq: t,
      st: st === "full_text" ? undefined : st,
      ds: ds.length ? ds.join(",") : undefined,
      from: from || undefined,
      to: to || undefined,
      sort: sort === "default" ? undefined : sort,
      sel: undefined,
      doc: undefined,
    });
  }

  return (
    <form className="rs-form" onSubmit={submit} role="search" aria-label="Find case law">
      <div className="rs-form-row">
        <Input
          aria-label="Search words"
          placeholder={st === "name" ? "Party names" : "Words in the decision"}
          value={q}
          maxLength={500}
          onChange={(e) => setQ(e.target.value)}
          prefix={<SearchOutlined aria-hidden />}
          autoFocus={!initial.q}
        />
        <Button type="primary" htmlType="submit" disabled={!q.trim()}>
          Search
        </Button>
      </div>
      <div className="rs-gap">
        {GAP} —{" "}
        <a href={canliiSearchUrl(q.trim())} target="_blank" rel="noopener noreferrer">
          Search on CanLII
        </a>{" "}
        <span className="muted">(opens your browser)</span>
      </div>
      <div className="rs-filters">
        <PickMenu<SearchType>
          outlined
          label="Search in"
          value={st}
          onChange={setSt}
          options={[
            { value: "full_text", label: "Full text" },
            { value: "name", label: "Name" },
          ]}
        />
        <Select
          mode="multiple"
          size="small"
          allowClear
          aria-label="Courts"
          placeholder={coverage.isError ? "Courts unavailable" : "All courts"}
          loading={coverage.isPending}
          value={ds}
          onChange={setDs}
          optionFilterProp="search"
          maxTagCount="responsive"
          className="rs-courts"
          popupMatchSelectWidth={360}
          options={(coverage.data?.results ?? []).map((c) => ({
            value: c.dataset,
            search: `${c.name} ${c.dataset}`,
            label: (
              <span>
                {c.name} <span className="mono muted">{c.dataset}</span>
              </span>
            ),
          }))}
        />
        <label className="rs-date">
          <span>From</span>
          <Input size="small" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Decided from" />
        </label>
        <label className="rs-date">
          <span>To</span>
          <Input size="small" type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="Decided to" />
        </label>
        <PickMenu<SortOrder>
          outlined
          label="Sort"
          value={sort}
          onChange={setSort}
          options={[
            { value: "default", label: "Best match" },
            { value: "newest_first", label: "Newest first" },
            { value: "oldest_first", label: "Oldest first" },
          ]}
        />
      </div>
      <div className="rs-privacy muted">
        <InfoCircleOutlined aria-hidden /> {PRIVACY}
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- results

export function Results({
  code,
  p,
  search,
  sel,
  update,
}: {
  code: string;
  p: SearchParams;
  search: ReturnType<typeof useSearch>;
  sel: string;
  update: Update;
}) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  if (!p.q) return <EmptyState icon={<SearchOutlined />} title="Search Canadian decisions">Type words or party names and press Enter.</EmptyState>;
  if (search.isPending) return <p className="u5-hint rs-pad">Searching A2AJ…</p>;
  if (search.isError)
    return (
      <div className="rs-pad">
        <Alert
          type="error"
          showIcon
          title="Search failed"
          description={researchError(search.error)}
          action={
            <Button size="small" onClick={() => search.refetch()}>
              Try again
            </Button>
          }
        />
      </div>
    );
  const rows = search.data.results;
  return (
    <>
      <div className="au-head">
        Results <span className="num">{rows.length}</span>
        <span className="muted">
          for “{search.data.query}”
        </span>
      </div>
      {rows.length === 0 && (
        <p className="u5-hint rs-pad">
          No decisions found. Try other words, fewer filters, or{" "}
          <a href={canliiSearchUrl(p.q)} target="_blank" rel="noopener noreferrer">
            search on CanLII
          </a>
          .
        </p>
      )}
      {menu}
      <div onKeyDown={focusNav} className="rs-list">
        {rows.map((h) => (
          <ListRow
            key={h.citation}
            {...bind(() => hitItems(kit, code, h, { onRead: () => update({ sel: h.citation, doc: h.citation }), go: navigate }))}
            className="rs-row"
            selected={h.citation === sel}
            withLinks
            onClick={() => update({ sel: h.citation, doc: h.citation })}
            title={<i title={h.name}>{h.name}</i>}
            meta={<span className="mono">{h.citation}</span>}
            trailing={h.existing ? <SavedLink code={code} existing={h.existing} /> : undefined}
            secondary={
              <>
                <span className="rs-line">
                  {h.court}
                  {h.date && (
                    <>
                      {" · "}
                      {formatDate(h.date)}
                    </>
                  )}
                  {h.citing_cases_count != null && (
                    <>
                      {" · "}Cited by <span className="num">{h.citing_cases_count}</span>
                    </>
                  )}
                  {h.citation2 && (
                    <>
                      {" · "}
                      <span className="mono">{h.citation2}</span>
                    </>
                  )}
                </span>
                {h.snippet.length > 0 && (
                  <span className="rs-snippet">
                    <Snippet segments={h.snippet} />
                  </span>
                )}
              </>
            }
          />
        ))}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- reader
