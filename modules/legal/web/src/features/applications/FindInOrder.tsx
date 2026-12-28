import { useQuery } from "@tanstack/react-query";
import { Alert, Modal, Select, Skeleton } from "antd";
import { useId, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { ProposalJob } from "../analysis/suggestions/ProposalJob";
import { findInOrder, listOrderDocuments } from "./api";

/** Choose one order for AI to read. What it finds waits under the list; nothing is added by itself. */
export function FindInOrder({ code, model, onClose }: { code: string; model: { name: string; built_in: boolean }; onClose: () => void }) {
  const id = useId();
  const docs = useQuery({ queryKey: ["order-documents", code], queryFn: () => listOrderDocuments(code) });
  const orders = (docs.data ?? []).filter((d) => d.reader);
  const [chosen, setChosen] = useState<number>();
  const version = chosen ?? (orders.length === 1 ? orders[0].version_id : undefined);
  return (
    <Modal open width={560} title="Find in the order" footer={null} onCancel={onClose}>
      <div className="req-form">
        {docs.isPending ? <Skeleton active title={false} paragraph={{ rows: 2 }} />
          : docs.isError ? <Alert type="error" showIcon title="The case's orders could not be listed." />
            : !orders.length ? (
              <p className="req-hint">There is no made order with a file in this case yet. Add it in <RefLink to={documentsUrl(code)}>court documents</RefLink> first.</p>
            ) : <>
              <div className="due-field">
                <label htmlFor={`${id}-order`}>Order</label>
                <Select id={`${id}-order`} showSearch optionFilterProp="label" placeholder="Choose the court's document…" value={version}
                  onChange={setChosen} options={orders.map((d) => ({ value: d.version_id, label: d.label }))} />
              </div>
              {version && (
                <ProposalJob key={version} code={code} kind="order_terms" id={String(version)} open model={model}
                  start={() => findInOrder(code, version)}
                  button="Look again…"
                  explain={<>AI reads this order and suggests what it tells someone to do, each with its exact words, page and paragraph. It copies a
                    date only when the order writes it, and never works one out.</>}
                  noun={["requirement", "requirements"]} inboxKind="Something a document requires" needs="Finding what an order requires"
                  busy="Reading the order… You can close this window." />
              )}
            </>}
      </div>
    </Modal>
  );
}
