import { LeftOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { FormatCheck } from "@caseorg/core-web/features/formatCheck/FormatCheck";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import "./documents.css";

export type FoundTab = "accepted" | "names" | "references" | "runs";

const TABS: { key: FoundTab; label: string; title: string }[] = [
  { key: "accepted", label: "Transactions", title: "Accepted transactions from your statements" },
  { key: "names", label: "Names and dates", title: "Approved case names and dates found in documents" },
  { key: "references", label: "Referenced material", title: "Attachments, reports and messages a passage names" },
  { key: "runs", label: "Recent runs", title: "Statements and documents that were read, and rows waiting for review" },
];

/** The header and the one row of tabs of Evidence › Found in files. */
export function FoundHeader({ code, tab, back, actions, more }: {
  code: string;
  tab: FoundTab;
  /** Back to the list the open run or scan came from. */
  back?: { label: string; onClick: () => void };
  /** Buttons before "Check a file". */
  actions?: ReactNode;
  more?: ContextMenuItem[];
}) {
  const navigate = useNavigate();
  return <>
    <PageHeader title="Found in files" sub={!back && "Read from your statements and documents"}
      lead={back && <Button size="small" type="text" icon={<LeftOutlined aria-hidden />} onClick={back.onClick}>{back.label}</Button>} actions={<>
      {actions}
      <span className="di-main-action">
        <FormatCheck size="middle" path="analysis/check-statement" accept=".csv,.xlsx,.pdf" what="a bank statement (CSV, Excel or PDF)" />
      </span>
      {!!more?.length && <MoreMenu label="More actions for found items" items={more} />}
    </>} />
    <PageTabs>
      <ViewTabs label="Found in files" controls="found-content" active={tab} tabs={TABS.map((t) => ({ ...t, count: null }))}
        onSelect={(key) => navigate(`/c/${encodeURIComponent(code)}/analysis/documents?view=${key}`)} />
    </PageTabs>
  </>;
}
