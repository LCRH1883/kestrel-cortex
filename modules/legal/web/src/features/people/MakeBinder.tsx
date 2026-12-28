import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Radio } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { documentDate } from "@caseorg/core-web/features/evidence/filesTable";
import { ArrowDownOutlined, ArrowUpOutlined, LockOutlined, StopOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { canGoIn, chosenRows, keepOrder, moveRow, pageTotal, sections, startOrder, type BinderRow, type OrderBy, type Section } from "./binderRows";
import { ProfileWait } from "./SpeaksTo";
import { plural } from "./words";
import "./make-binder.css";

interface Offered {
  groups: Record<string, string>;
  rows: BinderRow[];
  fingerprint: string;
  max_pages: number;
}
type Audience = "private" | "shareable";

/**
 * Every file tied to a person with the reason it is there, to tick and put in order before a draft binder is made of them.
 * Files that are not for court start unticked, and can't be ticked in a binder for the court or the other side.
 */
export function MakeBinder({ code, partyId, name, onClose }: { code: string; partyId: number; name: string; onClose: () => void }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const path = `proceedings/${encodeURIComponent(code)}/people/${partyId}/binder`;
  const found = useQuery({ queryKey: ["person-binder", code, partyId], queryFn: () => api<Offered>(path), gcTime: 0 });
  const [title, setTitle] = useState(name);
  const [audience, setAudience] = useState<Audience>("private");
  const [by, setBy] = useState<OrderBy>("group");
  const [moved, setMoved] = useState<string[] | null>(null);
  // Only what differs from how the list starts, so ticks survive a list that is read again.
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const [added, setAdded] = useState<ReadonlySet<string>>(new Set());

  const data = found.data;
  const court = audience === "shareable";
  const order = useMemo(() => {
    const start = startOrder(data?.rows ?? [], by);
    return moved ? keepOrder(moved, start) : start;
  }, [data, by, moved]);
  const shown = useMemo(() => sections(data?.rows ?? [], order, by, data?.groups ?? {}), [data, order, by]);
  const ticked = (r: BinderRow) => (canGoIn(r) ? !unticked.has(r.key) : !court && added.has(r.key));
  const chosen = chosenRows(shown, ticked);
  const pages = pageTotal(chosen);
  const tooMany = !!data && pages > data.max_pages;
  const uncleared = court ? chosen.filter((r) => !r.cleared).length : 0;

  const make = useMutation({
    mutationFn: () => api<{ edition: number }>(path, {
      method: "POST",
      body: JSON.stringify({ title: title.trim(), audience, files: chosen.map((r) => r.key), fingerprint: data!.fingerprint }),
    }),
    onSuccess: ({ edition }) => {
      void client.invalidateQueries({ queryKey: ["binders", code] });
      onClose();
      navigate(`/c/${encodeURIComponent(code)}/binders?edition=${edition}`);
    },
  });
  const changed = make.error instanceof ApiError && make.error.status === 409;
  const again = async () => {
    const next = await found.refetch();
    if (next.data) make.reset();
  };

  const tick = (r: BinderRow, on: boolean) => {
    const [set, has] = canGoIn(r) ? [setUnticked, !on] as const : [setAdded, on] as const;
    set((old) => {
      const next = new Set(old);
      if (has) next.add(r.key);
      else next.delete(r.key);
      return next;
    });
  };
  const offered = data?.rows.filter(canGoIn) ?? [];
  const on = offered.filter(ticked).length;

  // Moving a row takes the focus off it: give it back to the button (or tick box) it was on.
  const table = useRef<HTMLTableElement>(null);
  const back = useRef<string | null>(null);
  const [said, setSaid] = useState("");
  const move = (section: Section, r: BinderRow, step: -1 | 1, focus: string) => {
    const next = moveRow(order, section.rows, r.key, step);
    if (next === order) return;
    back.current = `${r.key}:${focus}`;
    setMoved(next);
    const at = section.rows.findIndex((x) => x.key === r.key) + 1 + step;
    setSaid(`${r.label} is now ${at} of ${section.rows.length}`);
  };
  useEffect(() => {
    if (!back.current) return;
    const [key, focus] = back.current.split(":");
    back.current = null;
    const row = table.current?.querySelector(`[data-key="${key}"]`);
    const wanted = row?.querySelector<HTMLButtonElement>(`[data-move="${focus}"]`);
    (wanted && !wanted.disabled ? wanted : row?.querySelector<HTMLElement>("input"))?.focus();
  }, [order]);
  const rowKeys = (section: Section, r: BinderRow) => (e: KeyboardEvent) => {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown") || !canGoIn(r)) return;
    e.preventDefault();
    move(section, r, e.key === "ArrowUp" ? -1 : 1, "tick");
  };

  return (
    <Modal open width={880} title={`Make a binder for ${name}`} onCancel={onClose} closable={!make.isPending} keyboard={!make.isPending}
      mask={{ closable: false }} className="mb" footer={(
        <div className="mb-foot">
          <p aria-live="polite" className={tooMany ? "mb-over" : undefined}>
            {!data ? "" : tooMany ? `${pages.toLocaleString("en-CA")} pages: at most ${data.max_pages.toLocaleString("en-CA")} at once. Untick some files.`
              : chosen.length === 0 ? "No file is ticked."
                : `${plural(chosen.length, "file")}, ${plural(pages, "page")}, each file behind its own tab sheet. You can still change the draft.`}
            {uncleared > 0 && ` ${plural(uncleared, "file")} not cleared for sharing: the binder can't be frozen until they are.`}
          </p>
          <Button onClick={onClose} disabled={make.isPending}>Cancel</Button>
          <Button type="primary" loading={make.isPending} disabled={!data || changed || chosen.length === 0 || tooMany || !title.trim()}
            onClick={() => make.mutate()}>Make draft binder</Button>
        </div>
      )}>
      <div className="mb-top">
        <Input aria-label="Binder title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        <Radio.Group aria-label="Who it is for" value={audience} onChange={(e) => setAudience(e.target.value as Audience)}
          options={[{ value: "private", label: "Only for me" }, { value: "shareable", label: "For the court or the other side" }]} />
        <PickMenu label="Order" outlined value={by} onChange={(v) => { setBy(v); setMoved(null); }}
          options={[{ value: "group", label: "By group" }, { value: "date", label: "By date" }]} />
      </div>
      {make.isError && (
        <Alert type="error" showIcon className="mb-alert" title={make.error.message}
          action={changed && <Button size="small" loading={found.isFetching} onClick={() => void again()}>Load the list again</Button>} />
      )}
      <span className="sr-only" aria-live="polite">{said}</span>
      {!data ? <div className="mb-wait"><ProfileWait found={found} /></div> : data.rows.length === 0 ? (
        <EmptyState title={`No files are tied to ${name} yet.`}
          actions={<RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents?view=names`}>Find their name in files</RefLink>} />
      ) : (
        <div className="mb-scroll">
          <table className="mb-table" ref={table}>
            <thead>
              <tr>
                <th scope="col"><Checkbox aria-label="All files" checked={on > 0 && on === offered.length} disabled={!offered.length}
                  indeterminate={on > 0 && on < offered.length} onChange={(e) => setUnticked(new Set(e.target.checked ? [] : offered.map((r) => r.key)))} /></th>
                <th scope="col">File</th>
                <th scope="col">Title and why it is here</th>
                <th scope="col">Date</th>
                <th scope="col" className="mb-num">Pages</th>
                <th scope="col"><span className="sr-only">Move</span></th>
              </tr>
            </thead>
            {shown.map((section) => (
              <tbody key={section.key}>
                <tr className="mb-group"><th scope="rowgroup" colSpan={6}>{section.title} <span className="muted num">{section.rows.length}</span></th></tr>
                {section.rows.map((r, i) => (
                  <tr key={r.key} data-key={r.key} onKeyDown={rowKeys(section, r)}>
                    <td>{r.problem ? <StopOutlined className="mb-stop" />
                      : <Checkbox aria-label={`${r.label} ${r.title}`} checked={ticked(r)} disabled={court && !!r.not_for_court}
                          aria-keyshortcuts={canGoIn(r) ? "Alt+ArrowUp Alt+ArrowDown" : undefined} onChange={(e) => tick(r, e.target.checked)} />}</td>
                    <td>{r.label ? <RefLink to={r.url}><span className="id">{r.label}</span></RefLink> : <span className="muted">Letter</span>}</td>
                    <td><Why row={r} court={court} /></td>
                    <td>{documentDate(r.date, r.precision) || <span className="muted">No date yet</span>}</td>
                    <td className="mb-num num">{r.pages?.toLocaleString("en-CA") ?? <span className="muted">None</span>}</td>
                    <td className="mb-end">{r.problem ? <RefLink to={r.url}>{r.fix}</RefLink> : canGoIn(r) && (
                      <>
                        <Button type="text" size="small" data-move="up" aria-label={`Move ${r.label} up`} icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(section, r, -1, "up")} />
                        <Button type="text" size="small" data-move="down" aria-label={`Move ${r.label} down`} icon={<ArrowDownOutlined />} disabled={i === section.rows.length - 1} onClick={() => move(section, r, 1, "down")} />
                      </>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}
    </Modal>
  );
}

/** The title, then why the file is there, or what keeps it out. */
function Why({ row, court }: { row: BinderRow; court: boolean }) {
  const reasons = row.reasons.join(" · ");
  return (
    <>
      <span className="mb-title" title={row.title}>{row.title}</span>
      <span className={`mb-why${canGoIn(row) ? "" : " is-kept"}`} title={reasons}>
        {court && canGoIn(row) && !row.cleared && "Not cleared for sharing yet · "}
        {row.problem || (row.not_for_court ? (
          <><LockOutlined /> {row.not_for_court} {court ? "It can't go in this binder." : "Tick it to add it to your own copy, at the end."}</>
        ) : reasons)}
      </span>
    </>
  );
}
