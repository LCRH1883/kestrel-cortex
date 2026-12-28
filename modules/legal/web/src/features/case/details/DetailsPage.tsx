import { PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { Proceeding } from "@caseorg/api-client/api";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { reliefApi, reliefKey } from "../relief/api";
import { NewReliefModal } from "../relief/NewReliefModal";
import { useReliefPanel } from "../relief/ReliefDetail";
import { ReliefTable } from "../relief/ReliefTable";
import { CourtDetails } from "./CourtDetails";

/** Court case → Details, in two tabs: Court and title (/case/details), and What is being asked for (/case/relief, ?relief=). */
export function DetailsPage({ proceeding: p, relief: onRelief }: { proceeding: Proceeding; relief: boolean }) {
  const code = p.code;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const relief = useQuery({ queryKey: [...reliefKey(code), "all"], queryFn: () => reliefApi.list(code) });
  const all = relief.data ?? [];
  const selected = onRelief ? all.find((r) => r.local_id === params.get("relief")) : undefined;
  const select = (id?: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("relief", id);
      else next.delete("relief");
      return next;
    });
  const panel = useReliefPanel({ code, item: selected, all, onGone: () => select() });
  const tabs = (
    <PageTabs>
      <ViewTabs label="Court case details" active={onRelief ? "relief" : "details"} onSelect={(key) => navigate(`/c/${code}/case/${key}`)}
        tabs={[{ key: "details", label: "Court and title", count: null }, { key: "relief", label: "What is being asked for", count: relief.data?.length }]} />
    </PageTabs>
  );
  if (!onRelief) {
    return (
      <Workspace key="details" id="case-details">
        {tabs}
        <CourtDetails proceeding={p} />
      </Workspace>
    );
  }
  const add = <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding(true)}>Add relief</Button>;
  return (
    <Workspace key="relief" id="case-relief" limits={{ right: { def: 348, min: 300, max: 560 } }} reveal={{ right: selected?.id }}
      right={panel ?? { title: "Relief", label: "Relief details", content: <p className="panel-hint">Choose an item to see and change it.</p> }}>
      <PageHeader title="Details" sub="What the court is asked to order, as the pleading says it" actions={all.length ? add : undefined} />
      {tabs}
      <ReliefTable code={code} items={relief.data} loading={relief.isPending} selectedId={selected?.local_id} onSelect={select} add={add} />
      <NewReliefModal code={code} open={adding} onClose={() => setAdding(false)}
        onAdded={(id) => {
          void queryClient.invalidateQueries({ queryKey: reliefKey(code) });
          select(id);
        }} />
    </Workspace>
  );
}
