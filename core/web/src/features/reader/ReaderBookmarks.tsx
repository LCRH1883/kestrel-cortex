import { PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input } from "antd";
import { useMemo, useState } from "react";
import { fileUrl } from "@caseorg/api-client/api";
import {
  addBookmark, changeBookmark, deleteBookmark, listBookmarks, readingKeys, type ReaderBookmark,
} from "@caseorg/api-client/reading";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ListRow } from "@caseorg/ui/shell/parts";
import { loadPdfOutline } from "@caseorg/viewers/pdf/pdfOutline";
import { arrowNav } from "./ReaderLists";
import { bookmarkRows, canNestUnder, outlineRows } from "./readingProgress";
import "./readingProgress.css";

const indent = (depth: number) => ({ paddingLeft: 10 + (depth - 1) * 14 });

/** A name for a bookmark: a new one (parent given), or a rename (bookmark given). */
interface Editing {
  id?: number;
  parent?: number | null;
  title: string;
}

/**
 * The reader's Outline tab for a paged source: the PDF's own outline (read with pdf.js) and this person's own
 * bookmarks for the version (add on the current page, rename, nest up to three levels, delete).
 */
export function ReaderBookmarks({ code, label, version, page, onPage, readOnly }: {
  code: string;
  label: string;
  version: number;
  page: number;
  onPage: (p: number) => void;
  readOnly?: boolean;
}) {
  const { message } = AntApp.useApp();
  const cache = useQueryClient();
  const key = readingKeys.bookmarks(code, label, version);
  const outline = useQuery({
    queryKey: ["pdf-outline", code, label, version],
    queryFn: ({ signal }) => loadPdfOutline(fileUrl(code, label, version, "reading"), signal),
    staleTime: Infinity,
    retry: false,
  });
  const marks = useQuery({ queryKey: key, queryFn: () => listBookmarks(code, label, version), enabled: !readOnly });
  const rows = useMemo(() => bookmarkRows(marks.data?.bookmarks ?? []), [marks.data]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [current, setCurrent] = useState<string>();

  const done = () => cache.invalidateQueries({ queryKey: key });
  const fail = (e: Error) => message.error(e.message);
  const save = useMutation({
    mutationFn: (e: Editing) => e.id
      ? changeBookmark(code, label, version, e.id, { title: e.title })
      : addBookmark(code, label, version, { title: e.title, page, parent: e.parent ?? null }),
    onSuccess: () => { setEditing(null); return done(); },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: (b: ReaderBookmark) => deleteBookmark(code, label, version, b.id),
    onSuccess: (r) => { message.success(r.deleted > 1 ? `${r.deleted} bookmarks deleted` : "Bookmark deleted"); return done(); },
    onError: fail,
  });

  const go = (id: string, p: number | null) => {
    setCurrent(id);
    if (p) onPage(p);
  };

  const editor = (e: Editing, depth: number) => (
    <div className="rb-edit" style={indent(depth)}>
      <Input
        size="small"
        autoFocus
        aria-label={e.id ? "Bookmark name" : `Name for a bookmark on page ${page}`}
        placeholder={`Bookmark on page ${page}`}
        value={e.title}
        maxLength={200}
        onChange={(ev) => setEditing({ ...e, title: ev.target.value })}
        onPressEnter={() => e.title.trim() && save.mutate(e)}
        onKeyDown={(ev) => ev.key === "Escape" && setEditing(null)}
      />
      <Button size="small" type="primary" loading={save.isPending} disabled={!e.title.trim()} onClick={() => save.mutate(e)}>
        Save
      </Button>
      <Button size="small" onClick={() => setEditing(null)}>Cancel</Button>
    </div>
  );

  const pdfRows = outlineRows(outline.data ?? []);
  return (
    <div className="rb">
      {!readOnly && (
        <section aria-label="Your bookmarks">
          <div className="rb-head">
            <span>Your bookmarks</span>
            <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} onClick={() => setEditing({ parent: null, title: "" })}>Bookmark page {page}</Button>
          </div>
          {editing && !editing.id && editing.parent == null && editor(editing, 1)}
          <div role="list" aria-label="Your bookmarks" onKeyDown={arrowNav}>
            {rows.map(({ item: b, depth }) => (
              <div key={b.id} role="listitem">
                {editing?.id === b.id ? editor(editing, depth) : (
                  <ListRow
                    withLinks
                    selected={current === `b${b.id}`}
                    style={indent(depth)}
                    title={b.title}
                    meta={<span className="num">p. {b.page}</span>}
                    trailing={
                      <MoreMenu label={`Actions for bookmark ${b.title}`} items={[
                        { key: "rename", label: "Rename", onSelect: () => setEditing({ id: b.id, title: b.title }) },
                        {
                          key: "inside", label: `Add page ${page} inside`, disabled: !canNestUnder(rows, b.id),
                          reason: "Bookmarks nest up to 3 levels",
                          onSelect: () => setEditing({ parent: b.id, title: "" }),
                        },
                        { type: "divider" },
                        { key: "delete", label: "Delete", danger: true, onSelect: () => remove.mutate(b) },
                      ]} />
                    }
                    onClick={() => go(`b${b.id}`, b.page)}
                  />
                )}
                {editing && !editing.id && editing.parent === b.id && editor(editing, depth + 1)}
              </div>
            ))}
          </div>
          {marks.isSuccess && !rows.length && !editing && (
            <div className="empty-line">No bookmarks yet. Bookmark the page you are on to come back to it.</div>
          )}
        </section>
      )}
      <section aria-label="Outline in this file">
        <div className="rb-head"><span>In this file</span></div>
        {outline.isPending && <div className="empty-line">Reading the file's outline…</div>}
        {outline.isError && <div className="empty-line">Could not read this file's outline.</div>}
        {outline.isSuccess && !pdfRows.length && <div className="empty-line">This file has no outline of its own.</div>}
        <div role="list" aria-label="Outline in this file" onKeyDown={arrowNav}>
          {pdfRows.map(({ item, depth }, i) => (
            <ListRow
              key={i}
              role="listitem"
              selected={current === `o${i}`}
              style={indent(depth)}
              title={item.title}
              meta={item.page ? <span className="num">p. {item.page}</span> : "no page"}
              disabled={!item.page}
              onClick={() => go(`o${i}`, item.page)}
            />
          ))}
        </div>
      </section>
    </div>
  );
}
