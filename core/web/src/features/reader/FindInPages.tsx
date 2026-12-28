import { SearchOutlined } from "@caseorg/ui/icons";
import { useQueries } from "@tanstack/react-query";
import { Input, type InputRef } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { ListRow } from "@caseorg/ui/shell/parts";
import { pageTextQuery } from "@caseorg/viewers/pdf/types";
import { arrowNav } from "./ReaderLists";

const MAX_FIND_PAGES = 400;

/** Find text in a paged source, using its stored page text (what citations quote). */
export function FindInPages({
  code,
  label,
  version,
  anchor,
  reading,
  count,
  page,
  onPage,
  focusOn,
}: {
  code: string;
  label: string;
  version: number;
  anchor?: number;
  reading?: number;
  count: number;
  page: number;
  onPage: (p: number) => void;
  /** A new number puts the cursor in the box (Find was pressed). */
  focusOn: number;
}) {
  const box = useRef<InputRef>(null);
  useEffect(() => box.current?.focus(), [focusOn]);
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const pages = Math.min(count, MAX_FIND_PAGES);
  const texts = useQueries({
    queries: Array.from({ length: pages }, (_, i) => ({
      ...pageTextQuery(code, label, version, i + 1, anchor, reading),
      enabled: needle.length >= 2,
      staleTime: 5 * 60_000,
    })),
  });
  const loading = needle.length >= 2 && texts.some((t) => t.isPending);
  const hits = useMemo(() => {
    if (needle.length < 2) return [];
    const out: { page: number; at: number; text: string }[] = [];
    texts.forEach((t, i) => {
      const text = t.data?.blocks.map((b) => b.text).join("\n") ?? "";
      const lower = text.toLowerCase();
      let at = lower.indexOf(needle);
      while (at >= 0 && out.length < 500) {
        out.push({ page: i + 1, at, text });
        at = lower.indexOf(needle, at + needle.length);
      }
    });
    return out;
  }, [texts, needle]);
  const pagesHit = new Set(hits.map((h) => h.page)).size;

  return (
    <div>
      <div className="rd-find">
        <Input.Search
          ref={box}
          aria-label={`Find in ${label}`}
          placeholder="Find in this document"
          allowClear
          enterButton={<SearchOutlined aria-label="Find" />}
          onSearch={setQ}
        />
        <span className="note" aria-live="polite">
          {needle.length < 2
            ? "Searches the text of every page."
            : loading
              ? "Reading page text…"
              : `${hits.length} match${hits.length === 1 ? "" : "es"} on ${pagesHit} page${pagesHit === 1 ? "" : "s"}`}
          {count > MAX_FIND_PAGES ? ` Only the first ${MAX_FIND_PAGES} pages are searched.` : ""}
        </span>
      </div>
      {hits.length > 0 && (
        <div role="list" aria-label="Matches" onKeyDown={arrowNav} className="rd-list">
          {hits.map((h, i) => {
            const from = Math.max(0, h.at - 40);
            const to = Math.min(h.text.length, h.at + needle.length + 60);
            return (
              <ListRow
                key={`${h.page}-${h.at}-${i}`}
                role="listitem"
                selected={h.page === page && hits.findIndex((x) => x.page === page) === i}
                title={
                  <span>
                    {from > 0 ? "…" : ""}
                    {h.text.slice(from, h.at).replace(/\s+/g, " ")}
                    <mark className="find-hit">
                      {h.text.slice(h.at, h.at + needle.length)}
                    </mark>
                    {h.text.slice(h.at + needle.length, to).replace(/\s+/g, " ")}
                    {to < h.text.length ? "…" : ""}
                  </span>
                }
                meta={<span className="mono">p. {h.page}</span>}
                onClick={() => onPage(h.page)}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
