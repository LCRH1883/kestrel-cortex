import { CopyOutlined, DeleteOutlined, ExportOutlined, FileTextOutlined, PlusOutlined } from "@ant-design/icons";
import { App as AntApp, Button, Tag, Tooltip } from "antd";
import { useMemo, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { absoluteUrl, copyText, openInNewTab } from "@caseorg/ui/menus/copy";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { ArchiveAction } from "./ArchiveControls";
import type { BlockTargetKind, DraftDetail, DraftRow, NoteBlockLink, SourceLink } from "./draftsApi";
import { RestrictionDetails } from "./RestrictionBanner";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

export const ORIGIN: Record<DraftRow["origin"], string> = {
  blank: "Blank",
  from_source: "From source",
  copy: "Copy",
  converted: "Word copy",
  clean_copy: "Clean copy",
  imported: "Imported",
  built: "Built from the case",
};

/** Right panel "Details" tab, shared by the Markdown and Word editors. */
export function DetailsPanel({
  code,
  draft,
  revision,
  links,
  onChanged,
  actions,
  extra,
}: {
  code: string;
  draft: DraftDetail;
  /** The revision the editor text derives from (moves on with each save). */
  revision: number;
  links: SourceLink[];
  onChanged: () => void;
  actions: ReactNode;
  /** Format-specific property rows. */
  extra?: ReactNode;
}) {
  const word = draft.format === "docx";
  const uses = Object.values(draft.uses).filter((u) => u && u.destination !== "ui");
  return (
    <>
      <PanelSection title={word ? "Word draft" : "Note"}>
        <PropertyList>
          <Prop label="Format">{word ? "Word (.docx)" : "Markdown"}</Prop>
          <Prop label="Origin">{ORIGIN[draft.origin] ?? draft.origin}</Prop>
          <Prop label="Created">
            <span className="num">{formatDateTime(draft.created_at)}</span>
          </Prop>
          <Prop label="Revision">
            <span className="num">{revision}</span>
          </Prop>
          <Prop label="Privacy">
{draft.privacy === "private" ? "Private" : draft.privacy}
          </Prop>
          <Prop label="Sources">
            <span className="num">{links.length}</span>
          </Prop>
          {draft.derived_from && (
            <Prop label="Derived from">
              <Link to={draft.derived_from.url}>{draft.derived_from.title}</Link>{" "}
              <span className="muted num">rev {draft.derived_from.revision}</span>
            </Prop>
          )}
          {extra}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Actions">
        <div className="u4-actions">
          {actions}
          <ArchiveAction code={code} draft={draft} />
        </div>
      </PanelSection>
      <PanelSection title="Derived use">
        <RestrictionDetails code={code} draft={draft} onChanged={onChanged} />
        {uses.length > 0 && (
          <ul className="u4-uses" aria-label="Where this draft may go">
            {uses.map((u) => (
              <li key={u!.destination}>
                <span className={`dot ${u!.allowed ? "u4-dot-ok" : "u4-dot-bad"}`} aria-hidden />
                <span>
                  {u!.allowed ? "Allowed" : "Blocked"}: {u!.destination_label}
                </span>
                {u!.approval && <span className="muted"> · approved</span>}
                {!u!.allowed && u!.blocked_sources.length > 0 && (
                  <Tooltip title={u!.blocked_sources.map((b) => b.display).join(", ")}>
                    <span className="muted" tabIndex={0}>
                      {" "}
                      · {u!.blocked_sources.length} source{u!.blocked_sources.length === 1 ? "" : "s"}
                    </span>
                  </Tooltip>
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
    </>
  );
}

interface Heading {
  level: number;
  text: string;
  line: number;
}

function headings(text: string): Heading[] {
  const out: Heading[] = [];
  let fence = false;
  text.split("\n").forEach((l, i) => {
    if (/^\s*(```|~~~)/.test(l)) {
      fence = !fence;
      return;
    }
    if (fence) return;
    const m = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(l);
    if (m) out.push({ level: m[1].length, text: m[2], line: i + 1 });
  });
  return out;
}

/** Right panel "Outline" tab for Markdown notes: headings, each jumps the editor to its line. */
export function OutlinePanel({ text, onJump }: { text: string; onJump: (line: number) => void }) {
  const items = useMemo(() => headings(text), [text]);
  const { message } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  if (!items.length) return <p className="muted u4-pad">No headings yet. Lines starting with # appear here.</p>;
  const top = Math.min(...items.map((h) => h.level));
  return (
    <nav aria-label="Outline" className="u4-outline">
      {menu}
      {items.map((h) => (
        <ListRow
          key={`${h.line}-${h.text}`}
          {...bind(() => [
            { key: "jump", label: `Go to line ${h.line}`, icon: <FileTextOutlined />, onSelect: () => onJump(h.line) },
            { key: "copy", label: "Copy heading", icon: <CopyOutlined />, onSelect: () => copyText(message, h.text, "Heading") },
          ])}
          style={{ paddingLeft: 10 + (h.level - top) * 14 }}
          title={h.text}
          meta={<span className="num">{h.line}</span>}
          onClick={() => onJump(h.line)}
          aria-label={`${h.text}, line ${h.line}`}
        />
      ))}
    </nav>
  );
}

const BLOCK_KIND_COLOR: Record<BlockTargetKind, string> = {
  claim: "blue",
  evidence: "geekblue",
  correspondence: "purple",
  authority: "gold",
  chronology: "cyan",
};

/** Right panel section showing NoteBlockLink items linked from blocks in this note to case items. */
export function BlockLinksPanel({
  links,
  readOnly,
  onAdd,
  onDelete,
}: {
  links: NoteBlockLink[];
  readOnly: boolean;
  onAdd: () => void;
  onDelete: (linkId: number) => void;
}) {
  const navigate = useNavigate();
  const { message, modal } = AntApp.useApp();
  const { bind, menu } = useContextMenuAt();
  const linkMenu = (bl: NoteBlockLink) =>
    bind(() => [
      { key: "open", label: `Open ${bl.target_label}`, icon: <FileTextOutlined />, onSelect: () => navigate(bl.target_url) },
      { key: "tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => openInNewTab(bl.target_url) },
      { type: "divider" },
      { key: "copy-link", label: "Copy link", icon: <CopyOutlined />, onSelect: () => copyText(message, absoluteUrl(bl.target_url), "Link") },
      ...(bl.block_excerpt
        ? [{ key: "copy-text", label: "Copy linked text", icon: <CopyOutlined />, onSelect: () => copyText(message, bl.block_excerpt) }]
        : []),
      ...(!readOnly
        ? [
            { type: "divider" as const },
            {
              key: "remove",
              label: "Remove block link…",
              icon: <DeleteOutlined />,
              danger: true,
              onSelect: () =>
                modal.confirm({
                  title: "Remove this block link?",
                  content: `The paragraph stays; only its link to ${bl.target_label} is removed.`,
                  okText: "Remove",
                  okButtonProps: { danger: true },
                  onOk: () => onDelete(bl.id),
                }),
            },
          ]
        : []),
    ]);
  return (
    <PanelSection
      title="Block links"
      count={links.length}
      extra={
        !readOnly ? (
          <Button size="small" type="link" icon={<PlusOutlined />} onClick={onAdd} aria-label="Link current block">
            Link block
          </Button>
        ) : undefined
      }
    >
      {links.length === 0 ? (
        <p className="muted u4-pad">
          No block links yet. Use <code>/</code> or &ldquo;Link block&rdquo; to connect a paragraph to a claim, evidence item, correspondence, or authority.
        </p>
      ) : (
        <>
        {menu}
        <ul className="rn-block-links" aria-label="Block links">
          {links.map((bl) => (
            <li key={bl.id} className="rn-block-link-row" {...linkMenu(bl)}>
              <div className="rn-block-link-head">
                <Tag color={BLOCK_KIND_COLOR[bl.target_kind]} style={{ marginInlineEnd: 0 }}>
                  {bl.target_kind}
                </Tag>
                <Link to={bl.target_url} className="rn-block-link-target">
                  {bl.target_label}
                </Link>
                {!readOnly && (
                  <Tooltip title="Remove block link">
                    <Button
                      size="small"
                      type="text"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={() => onDelete(bl.id)}
                      aria-label={`Remove link to ${bl.target_ref}`}
                    />
                  </Tooltip>
                )}
              </div>
              {bl.block_excerpt && <div className="rn-block-link-excerpt muted">“{bl.block_excerpt}”</div>}
            </li>
          ))}
        </ul>
        </>
      )}
    </PanelSection>
  );
}

