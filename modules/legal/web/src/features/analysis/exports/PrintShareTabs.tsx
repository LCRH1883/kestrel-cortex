import { useQuery } from "@tanstack/react-query";
import { Button, Popover } from "antd";
import { useSearchParams } from "react-router-dom";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { exApi, exKeys } from "./api";
import { isReportKind } from "./reportsApi";
import type { ReactNode } from "react";

/** The header and tabs of Print & share: presentations (frozen analysis views) and reports (Word, Excel, PDF). */
export function PrintShareHeader({ code, current, actions }: { code: string; current: "presentations" | "reports"; actions?: ReactNode }) {
  const [, setParams] = useSearchParams();
  const list = useQuery({ queryKey: exKeys.list(code), meta: { dependsOnEvidenceAccess: true }, queryFn: ({ signal }) => exApi.list(code, signal), enabled: !!code, gcTime: 0 });
  const reports = list.data?.filter((r) => isReportKind(r.kind)).length;
  const open = (key: string) =>
    setParams((prev) => {
      const q = new URLSearchParams(prev);
      q.delete("sel");
      if (key === "reports") q.set("section", key);
      else q.delete("section");
      return q;
    });
  return (
    <>
      <PageHeader
        title="Print & share"
        sub="Frozen copies for paper, the court or an offline pack"
        actions={<>
          <Popover
            trigger="click"
            placement="bottomRight"
            title="How this works"
            content={
              <p className="ex-how">
                Exports are frozen copies prepared from the private working analysis, for printing, the court or the
                offline pack. Nothing in an export is evidence, an exhibit designation or a finding. A shareable edition
                contains only what is cleared for sharing. Later changes to the case do not change a copy already made.
              </p>
            }
          >
            <Button type="link">How this works</Button>
          </Popover>
          {actions}
        </>}
      />
      <PageTabs>
        <ViewTabs
          label="Print & share"
          active={current}
          onSelect={open}
          tabs={[
            { key: "presentations", label: "Presentations", count: list.data ? list.data.length - (reports ?? 0) : null },
            { key: "reports", label: "Reports", count: reports ?? null },
          ]}
        />
      </PageTabs>
    </>
  );
}
