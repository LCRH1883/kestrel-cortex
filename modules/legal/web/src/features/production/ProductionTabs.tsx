import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageTabs } from "@caseorg/ui/shell/PageHeader";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { productionApi, productionKeys, scheduleApi, scheduleKeys } from "./api";

export type ProductionView = "productions" | "privilege";

export function useProductionView(): ProductionView {
  const [params] = useSearchParams();
  return params.get("view") === "privilege" ? "privilege" : "productions";
}

/** The page's tabs: the productions, and the privilege list (counted by the documents in its newest version). */
export function ProductionTabs({ code }: { code: string }) {
  const [, setParams] = useSearchParams();
  const view = useProductionView();
  const productions = useQuery({ queryKey: productionKeys.list(code), queryFn: () => productionApi.list(code) });
  const versions = useQuery({ queryKey: scheduleKeys.list(code), queryFn: () => scheduleApi.list(code) });
  return (
    <PageTabs>
      {/* Each view keeps its own selection in the URL; switching starts the other one fresh. */}
      <ViewTabs label="Show" active={view} onSelect={(next) => setParams(next === "privilege" ? { view: "privilege" } : {})}
        tabs={[
          { key: "productions", label: "Productions", count: productions.data?.length },
          { key: "privilege", label: "Privilege list", count: versions.data && (versions.data.at(-1)?.row_count ?? 0) },
        ]} />
    </PageTabs>
  );
}
