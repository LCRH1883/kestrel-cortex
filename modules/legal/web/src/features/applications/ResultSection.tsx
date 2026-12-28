import { CheckSquareOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Button, Select } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { applicationsUrl, documentsUrl, taskUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useMenuKit } from "../claims/menuKit";
import { createTaskFromTerm, updateOrderTerm } from "./api";
import { determinationMenu, termMenu } from "./applicationMenus";
import { partyLabel, SectionError, useRefresh } from "./applicationParts";
import { TermPinpoint } from "./TermPinpoint";
import {
  ORDER_TERM_KIND_OPTIONS, ORDER_TERM_STATUS_OPTIONS, SOURCE_QUALITY_OPTIONS, labelFor, type ApplicationDetail, type OrderTermItem,
} from "./types";

/** What the court decided: each result with its dates and source, and the order's terms with their tasks. */
export function ResultSection({ code, application, parties, openTerm, onRecord }: {
  code: string;
  application: ApplicationDetail;
  parties: ProceedingParty[];
  /** The term a link opened (?term=). */
  openTerm: number | null;
  onRecord: () => void;
}) {
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const refresh = useRefresh(code, application.id);
  const [error, setError] = useState<string | null>(null);
  const [termBusyId, setTermBusyId] = useState<number | null>(null);

  async function handleTermStatusChange(termId: number, status: string) {
    setError(null);
    setTermBusyId(termId);
    try {
      await updateOrderTerm(code, application.id, termId, { status });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update order term.");
    } finally {
      setTermBusyId(null);
    }
  }

  async function handleCreateTask(termId: number) {
    setError(null);
    setTermBusyId(termId);
    try {
      await createTaskFromTerm(code, application.id, termId);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create task from order term.");
    } finally {
      setTermBusyId(null);
    }
  }

  const termRow = (term: OrderTermItem, index: number) => {
    const bound = term.party_bound || term.party_bound_name || term.party_bound_id
      ? partyLabel(term.party_bound, term.party_bound_name, term.party_bound_id, parties) : null;
    const duty = term.kind === "operative_term" || term.kind === "direction";
    const url = `${applicationsUrl(code, application.id)}?term=${term.id}`;
    return (
      <li key={term.id} id={`order-term-${term.id}`} tabIndex={-1} aria-current={term.id === openTerm || undefined} className="apps-term"
        {...rowMenu.bind(() => termMenu(kit, code, navigate, term, {
          open: duty ? () => navigate(url) : undefined,
          setStatus: (status) => handleTermStatusChange(term.id, status),
          createTask: () => handleCreateTask(term.id),
          busy: termBusyId === term.id,
        }))}>
        <span className="cell2-sub">
          <strong>Term {term.term_number ?? index + 1}</strong>
          <span>{labelFor(ORDER_TERM_KIND_OPTIONS, term.kind, term.kind_label)}</span>
          {bound && <span>binds {bound}</span>}
          {term.due_date && <span>due {formatDate(term.due_date)}</span>}
          {term.trigger_event && <span>{term.trigger_event}</span>}
          {term.id === openTerm && <span>opened from a link</span>}
        </span>
        <div className="apps-term-text">{term.exact_text}</div>
        <div className="apps-term-tools">
          <Select aria-label="Term status" size="small" className="apps-term-status" disabled={termBusyId === term.id} value={term.status}
            onChange={(status) => handleTermStatusChange(term.id, status)} options={ORDER_TERM_STATUS_OPTIONS} />
          {term.linked_task_id ? (
            <RefLink to={taskUrl(code, term.linked_task_id)}>Task #{term.linked_task_id}</RefLink>
          ) : (
            <Button size="small" icon={<CheckSquareOutlined aria-hidden />} loading={termBusyId === term.id} onClick={() => handleCreateTask(term.id)}>
              Create task
            </Button>
          )}
          {duty && <RefLink to={url}>Open as a requirement</RefLink>}
        </div>
        <TermPinpoint code={code} appId={application.id} term={term} onSaved={refresh} />
        {term.notes && <div className="apps-block-text">{term.notes}</div>}
      </li>
    );
  };

  return (
    <PanelSection title="Result" count={application.determinations.length} extra={
      <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} aria-label="Add another result" onClick={onRecord}>Add</Button>
    }>
      <SectionError error={error} onClose={() => setError(null)} />
      {application.determinations.length === 0 && <p className="muted">No result is recorded yet.</p>}
      {application.determinations.map((det) => (
        <div key={det.id} className="apps-result" {...rowMenu.bind(() => determinationMenu(kit, code, navigate, det, onRecord))}>
          <PropertyList>
            {det.order_family_id && (
              <Prop label="Order">
                <RefLink to={documentsUrl(code, det.order_family_id)}>
                  {det.order_family?.display_label ?? det.order_family_title ?? `Order #${det.order_family_id}`}
                </RefLink>
              </Prop>
            )}
            <Prop label="Source">{labelFor(SOURCE_QUALITY_OPTIONS, det.source_quality, det.source_quality_label)}</Prop>
            {det.judicial_officer && <Prop label="Decided by">{det.judicial_officer}</Prop>}
            <Prop label="Pronounced">{formatDate(det.pronounced_on)}</Prop>
            <Prop label="Entered">{formatDate(det.entered_on, "Not entered yet")}</Prop>
            <Prop label="Reasons">{formatDate(det.reasons_released_on)}</Prop>
            {det.costs_treatment && <Prop label="Costs">{det.costs_treatment}</Prop>}
            {det.summary && <Prop label="Summary">{det.summary}</Prop>}
          </PropertyList>
          {!!det.terms?.length && <ul className="apps-list">{det.terms.map(termRow)}</ul>}
        </div>
      ))}
      {rowMenu.menu}
    </PanelSection>
  );
}
