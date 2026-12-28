import { BookOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Tooltip } from "antd";
import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl, readerUrl } from "@caseorg/ui/links/urls";
import "./pdf.css";
import "./sourceHeader.css";
import { binderSummary, type BinderSummary } from "./types";

interface Props {
  code: string;
  label: string;
  version: number;
  page: number;
  title?: string;
  extra?: ReactNode;
  /** Replaces "PDF page N" for sources that are not paged (HTML, Markdown, images). */
  where?: string;
  /** Embedded outside the reader (e.g. the claim workbench): the label opens the full reader. */
  linkLabel?: boolean;
}

type Loc = BinderSummary["locations"][number];

function locText(l: Loc, short: boolean) {
  const parts = short
    ? [
        l.edition != null && `Ed ${l.edition}`,
        l.volume != null && `V${l.volume}`,
        l.tab != null && l.tab !== "" && `T${l.tab}`,
        l.leaf != null && `leaf ${l.leaf}`,
      ]
    : [
        l.edition != null && `Edition ${l.edition}`,
        l.volume != null && `vol. ${l.volume}`,
        l.tab != null && l.tab !== "" && `tab ${l.tab}`,
        l.leaf != null && `binder leaf ${l.leaf}`,
      ];
  return parts.filter(Boolean).join(" · ");
}

/**
 * One header row for an open source: evidence label, this case's alias, version and page,
 * title, and binder location (first placement shown; all of them in the tooltip), then `extra`.
 */
export function SourceHeader({ code, label, version, page, title, extra, where, linkLabel }: Props) {
  const binder = useQuery({
    queryKey: ["binderLocations", code, label, version, page],
    queryFn: () => binderSummary(code, label, version, page),
    retry: false,
  });
  const b = binder.data;
  const all = b?.locations.map((l) => locText(l, false)).join("; ");
  const inReader = (children: ReactNode) =>
    linkLabel ? (
      <RefLink to={readerUrl(code, label, version, page)} title={`Open ${label} in the reader`}>
        {children}
      </RefLink>
    ) : (
      children
    );
  return (
    <div className="src-head">
      {inReader(<span className="mono src-head__label">{label}</span>)}
      {b?.alias &&
        inReader(
          <span className="mono src-head__alias" title={`Label in ${code}`}>
            {b.alias}
          </span>,
        )}
      <span className="mono src-head__where">
        v{version} · {where ?? `PDF p. ${page}`}
      </span>
      <span className="src-head__title" title={title}>
        {title}
      </span>
      {b &&
        (b.locations.length === 0 ? (
          <span className="src-head__binder" title={`No binder placement for this page in ${code}`}>
            <BookOutlined aria-hidden /> none
            <span className="sr-only"> No binder placement for this page in {code}</span>
          </span>
        ) : (
          <Tooltip title={all}>
            <span className="mono src-head__binder" aria-label={`Binder location: ${all}`}>
              <BookOutlined aria-hidden />{" "}
              <RefLink to={binderLocationUrl(code, b.locations[0])} title="Open this binder location">
                {locText(b.locations[0], true)}
              </RefLink>
              {b.locations.length > 1 && <span className="muted"> +{b.locations.length - 1}</span>}
            </span>
          </Tooltip>
        ))}
      {extra && <span className="src-head__extra">{extra}</span>}
    </div>
  );
}
