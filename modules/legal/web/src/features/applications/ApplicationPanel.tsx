import { Button } from "antd";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { updateApplication } from "./api";
import { partyLabel, SectionError, useRefresh } from "./applicationParts";
import { HearingSection } from "./HearingSection";
import { MaterialsSection } from "./MaterialsSection";
import { RecordResultModal } from "./RecordResultModal";
import { RequestsSection } from "./RequestsSection";
import { Respondents } from "./Respondents";
import { ResultSection } from "./ResultSection";
import { stepOf } from "./steps";
import { APPLICATION_STATUS_OPTIONS, ROUTE_OPTIONS, labelFor, type ApplicationDetail } from "./types";

/** The Application tab: who asks for what, the hearings, the papers and the result. */
export function ApplicationPanel({ code, application, parties, onPosition, onRecorded }: {
  code: string;
  application: ApplicationDetail;
  parties: ProceedingParty[];
  onPosition: (requestId: number) => void;
  onRecorded: () => void;
}) {
  const refresh = useRefresh(code, application.id);
  const [error, setError] = useState<string | null>(null);
  const [resultOpen, setResultOpen] = useState(false);
  // ?term=<id> (from the proof map) goes to that term of the result.
  const [params] = useSearchParams();
  const wanted = Number(params.get("term")) || null;
  const openTerm = wanted && application.determinations.some((d) => d.terms?.some((t) => t.id === wanted)) ? wanted : null;
  useEffect(() => {
    if (!openTerm) return;
    const timer = window.setTimeout(() => document.getElementById(`order-term-${openTerm}`)?.focus(), 60);
    return () => window.clearTimeout(timer);
  }, [openTerm]);

  async function setStatus(status: string) {
    setError(null);
    try {
      await updateApplication(code, application.id, { status });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update status.");
    }
  }

  const applicant = application.applicant || application.applicant_name || application.applicant_id
    ? partyLabel(application.applicant, application.applicant_name, application.applicant_id, parties) : null;
  return (
    <div className="court-panel">
      <ItemHead
        meta={labelFor(ROUTE_OPTIONS, application.route, application.route_label)}
        title={<>{application.title} <RecordLinks code={code} source={`application:${application.id}`} /></>}
        status={<>
          <StatusChip tone={stepOf(application.status).tone}>
            {labelFor(APPLICATION_STATUS_OPTIONS, application.status, application.status_label)}
          </StatusChip>
          {application.brought_by_other_side && <span className="chip chip--tag">Brought by the other side</span>}
        </>}
        actions={<>
          <Button type="primary" onClick={() => setResultOpen(true)}>Record result</Button>
          <PickMenu label="Step" outlined value={String(application.status)} onChange={(status) => void setStatus(status)}
            options={APPLICATION_STATUS_OPTIONS} />
        </>}
      >
        <SectionError error={error} onClose={() => setError(null)} />
      </ItemHead>
      <PanelSection title="Details">
        <PropertyList>
          {applicant && <Prop label="Asked by"><span className="chip chip--person">{applicant}</span></Prop>}
          <Prop label="Against"><Respondents code={code} application={application} parties={parties} /></Prop>
          {application.rule_profile_date && <Prop label="Rules as of">{formatDate(application.rule_profile_date)}</Prop>}
          {application.notes && <Prop label="Notes">{application.notes}</Prop>}
        </PropertyList>
      </PanelSection>
      <RequestsSection code={code} application={application} onPosition={onPosition} />
      <HearingSection code={code} appId={application.id} hearings={application.hearings} onChanged={refresh} />
      <MaterialsSection code={code} application={application} />
      <ResultSection code={code} application={application} parties={parties} openTerm={openTerm} onRecord={() => setResultOpen(true)} />
      <RecordResultModal code={code} application={application} open={resultOpen} onClose={() => setResultOpen(false)} parties={parties}
        onRecorded={onRecorded} />
    </div>
  );
}
