import { DeleteOutlined, FilePdfOutlined } from "@ant-design/icons";
import { Popconfirm } from "antd";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, authorityUrl } from "@caseorg/ui/links/urls";
import type { AuthorityUse } from "../authorities/types";
import { Dot, TextAction } from "./ui";

interface Props {
  code: string;
  use: AuthorityUse;
  showVia?: boolean;
  onOpenSource?: (label: string, version: number, page: number, anchor: number) => void;
  onRemove?: (id: number) => void;
  /** Inside another row (an argument's law): no row divider of its own. */
  nested?: boolean;
}

/** One pinned paragraph: authority, pinpoint, role, the user's proposition and any permitted quote. */
export function AuthorityUseRow({ code, use, showVia, onOpenSource, onRemove, nested }: Props) {
  const p = use.pinpoint;
  return (
    <div className={nested ? "cl-sub" : "cl-row"} style={nested ? { paddingLeft: 0 } : undefined}>
      <div className="cl-line">
        <Dot kind={use.role} />
        <span className="cl-meta">{use.role_label}</span>
        <Link to={`/c/${code}/authorities?id=${use.authority.id}`}>
          <i>{use.authority.style_of_cause}</i>
          {use.authority.neutral_citation && `, ${use.authority.neutral_citation}`}
        </Link>
        <RefLink to={authorityUrl(code, use.authority.id)} title="Open this authority">
          <span className="mono">{p.label}</span>
        </RefLink>
        {showVia && (
          <span className="cl-meta">
            {use.argument ? (
              <>
                via argument{" "}
                <RefLink to={argumentUrl(code, use.argument.id)} title="Open this argument in Authorities">
                  “{use.argument.title}”
                </RefLink>
              </>
            ) : use.element ? (
              `on element “${use.element.label}”`
            ) : (
              "on the allegation"
            )}
          </span>
        )}
        {p.source_hidden && <span className="cl-meta">Imported copy not available in {code}</span>}
        <span className="cl-acts">
          {p.source && onOpenSource && (
            <TextAction
              icon={<FilePdfOutlined />}
              onClick={() =>
                onOpenSource(p.source!.label, p.source!.version, p.source!.page_start ?? 1, p.source!.anchor_id)
              }
            >
              <span className="mono">
                {p.source.label} p. {p.source.page_start}
              </span>
            </TextAction>
          )}
          {onRemove && (
            <Popconfirm title="Remove this citation here?" okText="Remove" onConfirm={() => onRemove(use.id)}>
              <TextAction icon={<DeleteOutlined />} aria-label="Remove citation" />
            </Popconfirm>
          )}
        </span>
      </div>
      <div>{p.proposition}</div>
      {p.quote && <div className="quote cl-q">“{p.quote}”</div>}
      {use.note && <div className="cl-note">{use.note}</div>}
    </div>
  );
}
