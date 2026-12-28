import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Space } from "antd";
import { api } from "@caseorg/api-client/api";
import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";

type Links = {
  payments: { id: number; date: string; currency: string; amount: string }[];
  tasks: { id: number }[];
  mentions: { id: number; party: string; label: string; version: number; page: number | null; anchor: number }[];
  references: number[];
  origins: { key: string; group: string | null }[];
  limited: boolean;
};

export function TimelineReviewLinks({ code, eventId }: { code: string; eventId: number }) {
  const encoded = encodeURIComponent(code);
  const query = useQuery({
    queryKey: ["timeline-review-links", code, eventId], retry: false, gcTime: 0,
    meta: { dependsOnEvidenceAccess: true },
    queryFn: ({ signal }) => api<Links>(`proceedings/${encoded}/intelligence/event-links/${eventId}`,
      { signal, cache: "no-store" }),
  });
  const qc = useQueryClient();
  useEvidenceAccessRefresh(useCallback(() => {
    void qc.resetQueries({ queryKey: ["timeline-review-links", code, eventId], exact: true });
  }, [qc, code, eventId]));
  if (query.error) return <Alert type="warning" title={`Could not check reviewed links: ${query.error.message}`} />;
  const links = query.isFetching ? undefined : query.data;
  if (!links || !(links.references.length || links.tasks.length || links.payments.length || links.mentions.length
      || links.origins.length || links.limited)) return null;
  const documents = `/c/${encoded}/analysis/documents`;
  return <PanelSection title="Reviewed source links">
    <Space orientation="vertical" className="an-pad">
      {links.payments.map((row) => <RefLink key={`payment:${row.id}`} to={`${documents}?view=accepted&decision=${row.id}`}>
        Accepted transaction · {row.date} · {row.currency} {row.amount}
      </RefLink>)}
      {links.tasks.map((row) => <RefLink key={`task:${row.id}`} to={`/c/${encoded}/tasks?id=${row.id}`}>
        Open comparison task #{row.id}
      </RefLink>)}
      {links.mentions.map((row) => <RefLink key={`mention:${row.id}`} to={readerUrl(code, row.label, row.version, row.page, { anchor: row.anchor })}>
        Reviewed mention · {row.party} · {row.label}
      </RefLink>)}
      {links.references.map((anchor, i) => <RefLink key={`reference:${anchor}`} to={`${documents}?view=references&anchor=${anchor}`}>
        Check referenced material in passage {i + 1}
      </RefLink>)}
      {links.origins.map((row, i) => <RefLink key={`origin:${row.key}`}
        to={`/c/${encoded}/analysis/gaps?${new URLSearchParams(row.group ? { origin: row.group } : { candidate: row.key })}`}>
        {row.group ? `Review source origin ${row.group}` : `Review possible common origin ${i + 1}`}
      </RefLink>)}
      {links.limited && <small>Coverage is limited: up to 40 links of each kind from the reviewed material.</small>}
    </Space>
  </PanelSection>;
}
