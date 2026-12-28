import { ExportOutlined, FilePdfOutlined } from "@caseorg/ui/icons";
import { Button, Typography } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { CheckNewer } from "./decision/GetText";
import { CaseNotes } from "./CaseNotes";
import { TreatmentSection } from "./research/Treatment";
import type { AuthorityDetail } from "./types";

const LANGUAGE: Record<string, string> = { fr: "French", en: "English" };

/** Details of the open authority: why it matters here, whether it is still good law, then its facts. */
export function AuthorityDetails({ code, a, params, onEdit, focusNote, onNoteFocused }: {
  code: string;
  a: AuthorityDetail;
  params: URLSearchParams;
  onEdit: () => void;
  focusNote: boolean;
  onNoteFocused: () => void;
}) {
  const edit = <Button size="small" type="text" onClick={onEdit}>Edit</Button>;
  const external = (href: string, label: string) => (
    <Button size="small" icon={<ExportOutlined />} href={href} target="_blank" rel="noopener noreferrer" title={href}>{label}</Button>
  );
  return (
    <>
      <CaseNotes code={code} authority={a} focusNew={focusNote} onFocused={onNoteFocused} />
      <TreatmentSection code={code} authority={a} params={params} />
      <PanelSection title="About this case" extra={edit}>
        <PropertyList>
          <Prop label="Court">{a.court || null}</Prop>
          <Prop label="Year">{a.year ? <span className="num">{a.year}</span> : null}</Prop>
          {a.decision_date && <Prop label="Decided">{formatDate(a.decision_date)}</Prop>}
          {a.docket_number && <Prop label="Docket"><span className="mono">{a.docket_number}</span></Prop>}
          {a.language && <Prop label="Language">{LANGUAGE[a.language] ?? a.language}</Prop>}
          <Prop label="Jurisdiction">{a.jurisdiction || null}</Prop>
          <Prop label="Address">
            {a.url ? <Typography.Text copyable>{a.url}</Typography.Text> : <span className="muted">None saved</span>}
          </Prop>
          <Prop label="Your copy">
            {a.copy ? (
              <RefLink to={readerUrl(code, a.copy.label)} title={`Open ${a.copy.label} in the reader`}>
                <FilePdfOutlined aria-hidden /> <span className="id">{a.copy.label}</span> · {a.copy.title}
              </RefLink>
            ) : a.copy_hidden ? <span className="muted">Not available in {code}</span> : (
              <Button type="link" size="small" className="au-inline-btn" onClick={onEdit}>Add an imported copy</Button>
            )}
            {a.copy_fetched && <CheckNewer key={a.id} code={code} a={a} />}
          </Prop>
          <Prop label={`Used in ${code}`}>{a.use_count} {a.use_count === 1 ? "place" : "places"}</Prop>
        </PropertyList>
        <div className="au-ext">
          {a.canlii_url && external(a.canlii_url, "Open on CanLII")}
          {a.canlii_search_url && external(a.canlii_search_url, "Search on CanLII")}
        </div>
        {a.canlii_url && a.canlii_url_derived && <p className="au-sub">CanLII link built from the citation. Check it opens.</p>}
        <p className="au-sub">CanLII links open in your own browser. The app never fetches the page.</p>
      </PanelSection>
      <PanelSection title="General notes" extra={edit}>
        <p className="au-sub">Shared across all cases</p>
        {a.notes ? <div className="au-text">{a.notes}</div> : <span className="muted">None. Add them with Edit.</span>}
      </PanelSection>
    </>
  );
}
