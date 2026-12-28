import { CheckOutlined, DisconnectOutlined, EditOutlined, FolderOpenOutlined, LinkOutlined, MinusOutlined } from "@caseorg/ui/icons";
import { ItemTable, NameMark, type ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Skeleton } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { linkedCasesApi, linkedCasesKey, type CaseLink, type SharedEvidenceRow } from "@caseorg/api-client/linkedCases";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { LinkModal } from "./LinkModal";
import { SharedEvidence } from "./SharedEvidence";
import { SharedEvidencePanel } from "./SharedEvidencePanel";
import { useSharedEvidence } from "./useSharedEvidence";

const nameOf = (link: CaseLink) => link.case.label || link.case.title || link.case.code;
const urlOf = (link: CaseLink) => `/c/${encodeURIComponent(link.case.code)}/case`;

/**
 * Overview → Linked cases. Linked cases stay separate; the link lets the same evidence be used in each and
 * shows, read-only, how the other cases use an item: the table under the cases lists what the chosen one also has, and
 * the panel shows the chosen item, else the link. Unlinking ends that view; evidence already used stays.
 */
export function LinkedCasesSection({ proceeding: p }: { proceeding: Proceeding }) {
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const links = useQuery({ queryKey: linkedCasesKey(p.code), queryFn: () => linkedCasesApi.list(p.code) });
  const [editing, setEditing] = useState<CaseLink | "new" | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const rows = links.data ?? [];
  const link = rows.find((l) => l.id === chosen) ?? rows[0];
  const shared = useSharedEvidence(p.code, link?.id);
  const item = shared.row;
  const refresh = async (other?: string) => {
    await qc.invalidateQueries({ queryKey: linkedCasesKey(p.code) });
    if (other) await qc.invalidateQueries({ queryKey: linkedCasesKey(other) });
    await qc.invalidateQueries({ queryKey: ["evidence-linked-cases"] });
    await qc.invalidateQueries({ queryKey: ["shared-evidence"] });
  };
  const remove = useMutation({
    mutationFn: (l: CaseLink) => linkedCasesApi.remove(p.code, l.id),
    onSuccess: async (_, l) => {
      await refresh(l.case.code);
      message.success(`Unlinked from ${l.case.label || l.case.code}.`);
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't unlink."),
  });
  const unlink = (l: CaseLink) => modal.confirm({
    title: `Unlink ${l.case.label || l.case.code}?`,
    content: "The read-only view ends. Evidence already used in either case stays there.",
    okText: "Unlink", onOk: () => remove.mutateAsync(l).catch(() => undefined),
  });
  const menu = (l: CaseLink): ContextMenuItem[] => [
    { key: "open", label: "Open this case", icon: <FolderOpenOutlined />, onSelect: () => navigate(urlOf(l)) },
    { key: "edit", label: "Edit link…", icon: <EditOutlined />, onSelect: () => setEditing(l) },
    { type: "divider" },
    { key: "unlink", label: "Unlink…", icon: <DisconnectOutlined />, onSelect: () => unlink(l) },
  ];
  const itemMenu = (row: SharedEvidenceRow): ContextMenuItem[] => [
    { key: "open", label: `Open ${row.label}`, icon: <FolderOpenOutlined />, onSelect: () => navigate(evidenceUrl(p.code, row.label)) },
    { key: "link", label: "Show link details", icon: <LinkOutlined />, onSelect: () => shared.choose(null) },
  ];
  const columns: ItemColumn<CaseLink>[] = [
    { key: "how", title: "How related", width: 180, from: 480, render: (l) => l.kind_label || <span className="muted">Not stated</span> },
    { key: "when", title: "Linked", width: 130, from: 600, render: (l) => l.created_at && formatDate(l.created_at) },
  ];
  const add = <Button type="primary" icon={<LinkOutlined aria-hidden />} onClick={() => setEditing("new")}>Link a case</Button>;

  return (
    <Workspace id="linked-cases" limits={{ right: { def: 348, min: 300, max: 560 } }} reveal={{ right: item?.label ?? chosen ?? undefined }}
      right={{
        title: item ? "In both cases" : "Link details", label: item ? "In both cases" : "Link details",
        menu: item ? itemMenu(item) : link && menu(link),
        content: link && item ? (
          <SharedEvidencePanel key={`${link.id} ${item.label}`} code={p.code} other={link.case.code} linkId={link.id} row={item}
            onLinkDetails={() => shared.choose(null)} />
        ) : link ? (
          <>
            <ItemHead label={<RefLink to={urlOf(link)}><span className="id">{link.case.code}</span></RefLink>}
              meta={link.created_at && `Linked ${formatDate(link.created_at)}`} title={nameOf(link)}
              actions={<>
                <Button icon={<FolderOpenOutlined aria-hidden />} onClick={() => navigate(urlOf(link))}>Open this case</Button>
                <Button onClick={() => setEditing(link)}>Edit link</Button>
              </>} />
            <div className="case-link-props">
              <PropertyList>
                <Prop label="How related">{link.kind_label || <span className="muted">Not stated</span>}</Prop>
                <Prop label="Court file">{link.case.court_file_number ? <span className="mono">{link.case.court_file_number}</span> : <span className="muted">Not filed</span>}</Prop>
                <Prop label="Note">{link.note ? <span className="case-note">{link.note}</span> : <span className="muted">None</span>}</Prop>
              </PropertyList>
            </div>
            <PanelSection title="What is shared">
              <ul className="case-shared">
                <li><CheckOutlined aria-hidden /> Evidence, once you choose to use it in both</li>
                <li><CheckOutlined aria-hidden /> A read-only view of how the other case uses it</li>
              </ul>
            </PanelSection>
            <PanelSection title="What stays separate">
              <ul className="case-shared">
                <li><MinusOutlined aria-hidden /> Claims, arguments and chronology</li>
                <li><MinusOutlined aria-hidden /> Tags and notes</li>
              </ul>
            </PanelSection>
          </>
        ) : <p className="panel-hint">Link a case to see its details here.</p>,
      }}>
      <PageHeader title="Linked cases" sub={links.data && `${rows.length} linked ${rows.length === 1 ? "case" : "cases"}`} actions={rows.length ? add : undefined} />
      <div className="it-scroll">
        {links.isPending ? <div className="panel-pad"><Skeleton active /></div> : links.isError ? (
          <p className="panel-hint">Couldn't load linked cases.</p>
        ) : !rows.length ? (
          <EmptyState icon={<LinkOutlined />} title="Not linked to any other case yet" actions={add}>
            Each case stays separate. A link lets both use the same evidence.
          </EmptyState>
        ) : (
          <>
            <p className="case-line">Each case stays separate. A link lets both use the same evidence.</p>
            <ItemTable label="Linked cases" nameTitle="Case" rows={rows} rowKey={(l) => String(l.id)} selected={link && !item ? String(link.id) : null}
              icon={(l) => <NameMark name={nameOf(l)} square />} name={nameOf} menuName={nameOf} columns={columns} menu={menu}
              sub={(l) => `${l.case.code} · ${l.case.court_file_number ? `Court file ${l.case.court_file_number}` : "Not filed"}`} onOpen={(l) => {
                shared.choose(null);
                setChosen(l.id);
              }} />
            {link && <SharedEvidence code={p.code} other={link.case.code} view={shared} />}
          </>
        )}
      </div>
      <LinkModal
        proceeding={p}
        link={editing}
        linked={new Set(rows.map((l) => l.case.code))}
        onClose={() => setEditing(null)}
        onSaved={async (saved) => {
          setEditing(null);
          await refresh(saved.case.code);
          setChosen(saved.id);
        }}
      />
    </Workspace>
  );
}
